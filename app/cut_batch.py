"""C3: exportar vários cortes em fila.

Analogia: revelar um rolo de fotos de uma vez, em vez de uma por uma com o usuário parado na
frente da máquina. Um corte por vez (para não disputar disco), em ordem cronológica, e a fila
continua se um item falhar. Cada item passa pela verificação do C4 (feita dentro de
``export_lossless_highlight``).

O estado fica só em memória (uma fila por vez); se o servidor reiniciar, a fila recomeça do zero.
"""

import threading
import time
import uuid
from pathlib import Path
from typing import Any

from app import friendly_errors
from app import config as _app_config
from app import lossless_media as _lossless_media
from app.clip_verify import verify_clip
from app.config import CLIPS_DIR
from app.disk_space import free_bytes
from app.lossless_media import (
    _VERTICAL_TARGET_SIZE,
    _unique_path,
    build_clip_output_path,
    concat_lossless_clips,
    export_lossless_highlight,
    inspect_mkv_audio_norm,
)
from app.win_fs import safe_replace_windows, safe_rmtree_windows, safe_unlink_windows

# Margem de segurança de espaço livre na pasta de cortes.
MIN_FREE_BYTES = 1 * 1024**3
SIZE_SAFETY = 1.3

_JOBS: dict[str, dict[str, Any]] = {}
_LOCK = threading.Lock()
_MAX_JOBS_KEPT = 10


def _resolve_clips_dir() -> Path:
    """Resolve a pasta de cortes respeitando monkeypatches em cut_batch ou lossless_media."""
    if CLIPS_DIR != _app_config.CLIPS_DIR:
        return Path(CLIPS_DIR)
    return Path(_lossless_media.CLIPS_DIR)


def estimate_batch_bytes(
    items: list[dict[str, Any]],
    source_bytes: int,
    source_duration: float,
    *,
    merge: bool = False,
) -> int:
    """Estimativa grosseira: bitrate médio do vídeo original vezes a duração de cada corte.

    Quando ``merge=True``, reserva o dobro para cobrir os segmentos temporários e o arquivo final
    antes da limpeza.
    """
    if source_bytes <= 0 or source_duration <= 0:
        return 0
    rate = source_bytes / source_duration
    base = int(sum(max(1.0, i["end_sec"] - i["start_sec"]) * rate for i in items) * SIZE_SAFETY)
    return base * 2 if merge else base


def check_free_space(needed_bytes: int, directory: Path = CLIPS_DIR) -> str | None:
    """Devolve uma mensagem de erro se não houver espaço, ou None se estiver tudo bem."""
    free = free_bytes(directory)
    if free is None:
        return None  # não conseguiu medir: não bloqueia
    if free < needed_bytes + MIN_FREE_BYTES:
        return (
            f"Espaço insuficiente na pasta de cortes: livres {free / 1024**3:.1f} GB, "
            f"necessários cerca de {(needed_bytes + MIN_FREE_BYTES) / 1024**3:.1f} GB."
        )
    return None


def _normalize_items(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for i, r in enumerate(raw):
        start, end = float(r["start_sec"]), float(r["end_sec"])
        if end <= start or start < 0:
            raise ValueError(f"Item {i + 1}: o fim precisa ser maior que o início.")
        items.append({"start_sec": start, "end_sec": end, "title": (str(r.get("title") or "").strip() or "Corte")})
    items.sort(key=lambda x: x["start_sec"])  # ordem cronológica
    return items


def public_view(job: dict[str, Any]) -> dict[str, Any]:
    items = job["items"]
    finished = sum(1 for i in items if i["status"] in ("done", "error", "skipped"))
    merged = job.get("merged_result")
    return {
        "job_id": job["job_id"],
        "video_id": job["video_id"],
        "state": job["state"],  # running | done | cancelled
        "total": len(items),
        "finished": finished,
        "ok": sum(1 for i in items if i["status"] == "done"),
        "failed": sum(1 for i in items if i["status"] == "error"),
        "items": [dict(i) for i in items],
        "error": job.get("error"),
        "merge": bool(job.get("merge", False)),
        "merge_status": job.get("merge_status"),
        "merged_result": dict(merged) if isinstance(merged, dict) else None,
    }


def get_job(job_id: str) -> dict[str, Any] | None:
    with _LOCK:
        job = _JOBS.get(job_id)
        return public_view(job) if job else None


def running_job_id() -> str | None:
    """Retorna o job_id da fila em execução no momento, ou None se não houver."""
    with _LOCK:
        for job_id, job in _JOBS.items():
            if job["state"] == "running":
                return job_id
        return None


def cancel_job(job_id: str) -> bool:
    with _LOCK:
        job = _JOBS.get(job_id)
        if not job or job["state"] != "running":
            return False
        job["cancel"] = True
        return True


def start_batch(
    video_id: int,
    mkv_path: Path,
    raw_items: list[dict[str, Any]],
    options: dict[str, Any],
    busy_check=None,
    source_bytes: int = 0,
    source_duration: float = 0.0,
) -> str:
    """Valida, confere o espaço e começa a fila em uma thread. Levanta ValueError/RuntimeError."""
    if not raw_items:
        raise ValueError("Selecione ao menos um corte.")
    items = _normalize_items(raw_items)
    merge = bool(options.get("merge", False))
    msg = check_free_space(estimate_batch_bytes(items, source_bytes, source_duration, merge=merge))
    if msg:
        raise RuntimeError(msg)

    with _LOCK:
        if any(j["state"] == "running" for j in _JOBS.values()):
            raise RuntimeError("Já existe uma fila de cortes em andamento. Aguarde terminar ou cancele.")
        job_id = uuid.uuid4().hex[:12]
        job = {
            "job_id": job_id,
            "video_id": video_id,
            "state": "running",
            "cancel": False,
            "created": time.time(),
            "items": [dict(i, status="pending", result=None, error=None) for i in items],
            "merge": merge,
            "merge_status": "pending" if merge else None,
            "merged_result": None,
            "error": None,
        }
        _JOBS[job_id] = job
        for old in sorted(_JOBS, key=lambda k: _JOBS[k]["created"])[:-_MAX_JOBS_KEPT]:
            if _JOBS[old]["state"] != "running":
                del _JOBS[old]

    threading.Thread(
        target=_run, args=(job, Path(mkv_path), options, busy_check), daemon=True, name=f"cut-batch-{job_id}"
    ).start()
    return job_id


def _finalize_merged_compilation(
    job: dict[str, Any],
    mkv_path: Path,
    options: dict[str, Any],
    source_info: dict[str, Any] | None,
    clips_dir: Path,
    temp_dir: Path,
    segment_paths: list[Path],
) -> None:
    if job["cancel"]:
        job["merge_status"] = "cancelled"
        return
    if not segment_paths:
        job["merge_status"] = "error"
        if not job.get("error"):
            job["error"] = "Nenhum segmento disponível para unir na compilação."
        return

    msg = check_free_space(0)
    if msg:
        job["merge_status"] = "error"
        job["error"] = msg
        return

    container = str(options.get("container") or "mkv")
    orientation = str(options.get("orientation") or "16_9")
    name_pattern = str(options.get("name_pattern") or "padrao")
    group_by_source = bool(options.get("group_by_source", False))
    keep_all_tracks = bool(options.get("keep_all_tracks", False))
    raw_comp_title = str(options.get("compilation_title") or "").strip()
    compilation_title = raw_comp_title or f"Compilacao ({len(segment_paths)} cortes)"

    first_start = float(job["items"][0]["start_sec"]) if job["items"] else 0.0
    final_path = build_clip_output_path(
        mkv_path,
        compilation_title,
        start_sec=first_start,
        container=container,
        name_pattern=name_pattern,
        group_by_source=group_by_source,
        clips_dir=clips_dir,
    )
    temp_merged = temp_dir / f"merged_tmp{final_path.suffix}"

    job["merge_status"] = "merging"
    concat_res = concat_lossless_clips(segment_paths, temp_merged, container=container)
    if not concat_res.get("success"):
        safe_unlink_windows(temp_merged, missing_ok=True)
        job["merge_status"] = "error"
        detail, info = friendly_errors.format_friendly_error(
            str(concat_res.get("error") or "Erro ao unir os cortes na compilação."), fallback_code="falha_ffmpeg"
        )
        print(f"[CUT_BATCH] Erro ao unir os cortes: {info['technical']}", flush=True)
        job["error"] = detail
        return

    if not temp_merged.exists() or temp_merged.stat().st_size <= 0:
        safe_unlink_windows(temp_merged, missing_ok=True)
        job["merge_status"] = "error"
        job["error"] = "A compilação gerada está vazia ou ausente."
        return

    source_duration = float((source_info or {}).get("duration") or 0.0)
    stream_count = int((source_info or {}).get("audio_streams") or 1)
    expected_total_dur = 0.0
    for item in job["items"]:
        seg_start = max(0.0, float(item["start_sec"]))
        seg_dur = max(1.0, float(item["end_sec"]) - seg_start)
        if source_duration > 0:
            seg_dur = max(1.0, min(seg_start + seg_dur, source_duration) - seg_start)
        expected_total_dur += seg_dur

    effective_keep_all = keep_all_tracks and container == "mkv"
    expected_tracks = max(1, stream_count) if effective_keep_all else 1
    expected_dims = _VERTICAL_TARGET_SIZE if orientation == "9_16" else None
    verification = verify_clip(
        temp_merged,
        expected_total_dur,
        expected_tracks,
        expected_dimensions=expected_dims,
        segment_count=len(segment_paths),
    )
    if verification.get("status") == "bad":
        safe_unlink_windows(temp_merged, missing_ok=True)
        job["merge_status"] = "error"
        job["error"] = str(verification.get("message") or "A compilação gerada falhou na validação.")
        return

    dest_path = _unique_path(final_path)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    safe_replace_windows(temp_merged, dest_path)

    job["merge_status"] = "done"
    job["merged_result"] = {
        "filename": dest_path.name,
        "clip_path": str(dest_path),
        "duration": verification.get("duration") or round(expected_total_dur, 2),
        "verification": verification,
    }


def _run(job: dict[str, Any], mkv_path: Path, options: dict[str, Any], busy_check) -> None:
    merge = bool(options.get("merge", False))
    clips_dir = _resolve_clips_dir()
    temp_dir: Path | None = None
    segment_paths: list[Path] = []
    segment_failed = False

    try:
        if merge:
            clips_dir.mkdir(parents=True, exist_ok=True)
            temp_dir = clips_dir / f".merge_tmp_{job['job_id']}"
            temp_dir.mkdir(parents=True, exist_ok=True)

        source_info: dict[str, Any] | None = None
        try:
            source_info = inspect_mkv_audio_norm(mkv_path)
        except Exception:
            source_info = None

        for item in job["items"]:
            if job["cancel"]:
                item["status"] = "skipped"
                item["error"] = "Cancelado pelo usuário."
                continue
            if merge and segment_failed:
                item["status"] = "skipped"
                item["error"] = "Interrompido por falha em segmento anterior."
                continue
            if busy_check:
                try:
                    busy_check()
                except Exception as e:  # vídeo entrou em processamento no meio da fila
                    item["status"], item["error"] = "error", str(getattr(e, "detail", e))
                    if merge:
                        segment_failed = True
                        job["error"] = item["error"]
                    continue
            msg = check_free_space(0)
            if msg:
                item["status"], item["error"] = "error", msg
                if merge:
                    segment_failed = True
                    job["error"] = msg
                continue
            item["status"] = "running"
            export_kwargs: dict[str, Any] = {
                "boost_discord": bool(options.get("boost_discord", True)),
                "keep_all_tracks": bool(options.get("keep_all_tracks", False)),
                "exact_cut": bool(options.get("exact_cut", False)),
                "orientation": str(options.get("orientation") or "16_9"),
                "container": str(options.get("container") or "mkv"),
                "vertical_layout": str(options.get("vertical_layout") or "center_crop"),
                "cam_corner": str(options.get("cam_corner") or "top_left"),
                "name_pattern": str(options.get("name_pattern") or "padrao"),
                "group_by_source": False if merge else bool(options.get("group_by_source", False)),
                "source_info": source_info,
                "remove_silence": bool(options.get("remove_silence", False)),
                "silence_noise_db": float(options.get("silence_noise_db", -35.0)),
                "silence_min_duration": float(options.get("silence_min_duration", 1.0)),
                "silence_margin_sec": float(options.get("silence_margin_sec", 0.2)),
            }
            if merge and temp_dir is not None:
                export_kwargs["clips_dir"] = temp_dir
            try:
                res = export_lossless_highlight(
                    mkv_path,
                    item["start_sec"],
                    item["end_sec"],
                    item["title"],
                    **export_kwargs,
                )
            except Exception as e:
                detail, info = friendly_errors.format_friendly_error(e, fallback_code="falha_ffmpeg")
                print(f"[CUT_BATCH] Erro ao exportar corte: {info['technical']}", flush=True)
                res = {"success": False, "error": detail, "error_info": info}
            if res.get("success"):
                item["status"] = "done"
                item_result = {k: res.get(k) for k in ("filename", "clip_path", "duration", "verification")}
                for extra_key in (
                    "remove_silence",
                    "silence_removed_sec",
                    "silence_pauses_removed",
                    "silence_fallback",
                    "silence_notice",
                ):
                    if extra_key in res:
                        item_result[extra_key] = res.get(extra_key)
                item["result"] = item_result
                if merge and res.get("clip_path"):
                    segment_paths.append(Path(str(res["clip_path"])))
            else:
                raw_err = str(res.get("error") or "Erro ao exportar corte")
                res_info = res.get("error_info")
                if isinstance(res_info, dict):
                    item["status"] = "error"
                    item["error"] = raw_err
                    item["error_info"] = res_info
                else:
                    explained = friendly_errors.explain(raw_err)
                    if explained["known"] or friendly_errors.RAW_EXCEPTION_DETAIL_RE.search(raw_err):
                        item["status"] = "error"
                        item["error"] = f"{explained['what']} {explained['todo']}".strip()
                        item["error_info"] = explained
                        print(f"[CUT_BATCH] Erro ao exportar corte: {explained['technical']}", flush=True)
                    else:
                        item["status"] = "error"
                        item["error"] = raw_err
                        item["error_info"] = {
                            **explained,
                            "what": raw_err,
                            "todo": "Tente novamente.",
                            "report": False,
                        }
                if merge:
                    segment_failed = True
                    job["merge_status"] = "error"
                    job["error"] = f"Falha ao exportar segmento '{item['title']}': {item['error']}"

        if merge and temp_dir is not None and not segment_failed and not job["cancel"]:
            _finalize_merged_compilation(job, mkv_path, options, source_info, clips_dir, temp_dir, segment_paths)
        elif merge and job["cancel"]:
            job["merge_status"] = "cancelled"
    finally:
        if temp_dir is not None:
            try:
                safe_rmtree_windows(temp_dir, missing_ok=True)
            except OSError:
                pass
        with _LOCK:
            job["state"] = "cancelled" if job["cancel"] else "done"
