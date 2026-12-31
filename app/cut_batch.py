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
from app.config import CLIPS_DIR
from app.disk_space import free_bytes
from app.lossless_media import export_lossless_highlight, inspect_mkv_audio_norm

# Margem de segurança de espaço livre na pasta de cortes.
MIN_FREE_BYTES = 1 * 1024**3
SIZE_SAFETY = 1.3

_JOBS: dict[str, dict[str, Any]] = {}
_LOCK = threading.Lock()
_MAX_JOBS_KEPT = 10


def estimate_batch_bytes(items: list[dict[str, Any]], source_bytes: int, source_duration: float) -> int:
    """Estimativa grosseira: bitrate médio do vídeo original vezes a duração de cada corte."""
    if source_bytes <= 0 or source_duration <= 0:
        return 0
    rate = source_bytes / source_duration
    return int(sum(max(1.0, i["end_sec"] - i["start_sec"]) * rate for i in items) * SIZE_SAFETY)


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
    msg = check_free_space(estimate_batch_bytes(items, source_bytes, source_duration))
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
        }
        _JOBS[job_id] = job
        for old in sorted(_JOBS, key=lambda k: _JOBS[k]["created"])[:-_MAX_JOBS_KEPT]:
            if _JOBS[old]["state"] != "running":
                del _JOBS[old]

    threading.Thread(
        target=_run, args=(job, Path(mkv_path), options, busy_check), daemon=True, name=f"cut-batch-{job_id}"
    ).start()
    return job_id


def _run(job: dict[str, Any], mkv_path: Path, options: dict[str, Any], busy_check) -> None:
    try:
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
            if busy_check:
                try:
                    busy_check()
                except Exception as e:  # vídeo entrou em processamento no meio da fila
                    item["status"], item["error"] = "error", str(getattr(e, "detail", e))
                    continue
            msg = check_free_space(0)
            if msg:
                item["status"], item["error"] = "error", msg
                continue
            item["status"] = "running"
            try:
                res = export_lossless_highlight(
                    mkv_path,
                    item["start_sec"],
                    item["end_sec"],
                    item["title"],
                    boost_discord=bool(options.get("boost_discord", True)),
                    keep_all_tracks=bool(options.get("keep_all_tracks", False)),
                    exact_cut=bool(options.get("exact_cut", False)),
                    orientation=str(options.get("orientation") or "16_9"),
                    container=str(options.get("container") or "mkv"),
                    vertical_layout=str(options.get("vertical_layout") or "center_crop"),
                    cam_corner=str(options.get("cam_corner") or "top_left"),
                    name_pattern=str(options.get("name_pattern") or "padrao"),
                    group_by_source=bool(options.get("group_by_source", False)),
                    source_info=source_info,
                    remove_silence=bool(options.get("remove_silence", False)),
                    silence_noise_db=float(options.get("silence_noise_db", -35.0)),
                    silence_min_duration=float(options.get("silence_min_duration", 1.0)),
                    silence_margin_sec=float(options.get("silence_margin_sec", 0.2)),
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
    finally:
        with _LOCK:
            job["state"] = "cancelled" if job["cancel"] else "done"
