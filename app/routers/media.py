"""Rotas de mídia: renomear, prévia de áudio, cortes e capítulos."""

import json
import math
import re
from typing import Literal
from urllib.parse import quote
from fastapi import APIRouter
from pathlib import Path
from fastapi import HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from app import api_errors, config, cut_batch, security

from app.config import TEMP_DIR
from app.database import get_video_by_id, get_video_data_fields, update_video_paths_after_rename
from app.ai.validator import probe_video_format
from app.ai.youtube import build_chapters_text
from app.lossless_media import (
    embed_chapters_into_mkv,
    export_lossless_highlight,
    probe_media_for_nle,
    rename_mkv_and_srt,
)
from app.nle_export import generate_nle_export, normalize_chapters, normalize_highlights
from app.clip_preview import (
    WAVEFORM_DEFAULT_BINS,
    build_preview_proxy,
    build_preview_waveform,
    clamp_waveform_bins,
    clamp_window,
)
from app.voice_bank import extract_highlight_preview_wav
from app.win_fs import WINDOWS_MAX_PATH_LEN, safe_write_text_windows
from app.worker_control import (
    _ensure_not_busy,
)

router = APIRouter()


def _tempo_finito(valor: float, nome: str) -> float:
    """Recusa 'inf' e 'nan' (que o FastAPI aceita como número) com erro 400 em vez de 500."""
    if not math.isfinite(valor):
        raise HTTPException(status_code=400, detail=f"Tempo inválido em '{nome}'.")
    return valor


class RenameRequest(BaseModel):
    title: str
    game_name: str | None = ""


@router.post("/api/rename/{video_id}")
def rename_video(video_id: int, req: RenameRequest):
    _ensure_not_busy(video_id, "renomear este vídeo")
    video = get_video_by_id(video_id, include_data=False)
    if not video:
        raise HTTPException(status_code=404, detail="Vídeo não encontrado")

    mkv_path = security.resolve_contained_path(video.get("file_path"), config.OBS_RECORDINGS_DIR)
    if mkv_path is None:
        raise HTTPException(status_code=400, detail="Caminho do vídeo fora da pasta de gravações permitida.")
    effective_game = (req.game_name or "").strip() or video.get("game_name", "")
    res = rename_mkv_and_srt(mkv_path, req.title, effective_game)
    if not res["success"]:
        raise api_errors.api_error(
            500,
            res.get("error") or "Erro ao renomear MKV",
            fallback_code="falha_gravacao_arquivo",
            error_info=res.get("error_info"),
            log_label="rename_video",
        )

    new_path_obj = Path(res["new_path"])
    try:
        new_rel_filename = new_path_obj.resolve().relative_to(config.OBS_RECORDINGS_DIR.resolve()).as_posix()
    except ValueError:
        new_rel_filename = res["new_name"]

    update_video_paths_after_rename(
        video_id=video_id,
        new_filename=new_rel_filename,
        new_file_path=res["new_path"],
        new_srt_path=res.get("srt_path"),
        chosen_title=req.title,
        game_name=effective_game,
    )
    return res


@router.get("/api/audio/preview/{video_id}")
def preview_highlight_audio(video_id: int, start: float = 0.0, end: float = 15.0):
    """
    Extrai (ou reaproveita em cache) uma prévia de áudio de até 30s de um trecho do vídeo
    para o usuário conferir um Melhor Momento antes de exportar o corte 4K Lossless.
    """
    video = get_video_by_id(video_id, include_data=False)
    if not video:
        raise HTTPException(status_code=404, detail="Vídeo não encontrado")
    mkv_path = Path(video["file_path"])
    if not mkv_path.exists():
        raise HTTPException(status_code=404, detail="Arquivo MKV não encontrado no disco")

    s = max(0.0, _tempo_finito(float(start), "start"))
    e = max(s + 2.0, min(s + 30.0, _tempo_finito(float(end), "end")))
    preview_dir = TEMP_DIR / "previews"
    preview_wav = preview_dir / f"hl_v{video_id}_{int(video.get('mtime') or 0)}_{int(s)}_{int(e)}.wav"

    if not preview_wav.exists() or preview_wav.stat().st_size <= 1000:
        ok = extract_highlight_preview_wav(mkv_path, s, e, preview_wav, max_duration=30.0)
        if not ok:
            raise HTTPException(status_code=500, detail="Não foi possível extrair a prévia de áudio do MKV.")
        security.prune_directory(preview_dir)

    return FileResponse(str(preview_wav), media_type="audio/wav", filename=preview_wav.name)


def _preview_fps_header(mkv_path: Path) -> str:
    """Lê o FPS de origem via ffprobe (com cache) e recorre a 30 quando indisponível."""
    info = probe_video_format(mkv_path) or {}
    raw_fps = info.get("fps")
    try:
        fps = float(raw_fps) if raw_fps is not None else 0.0
    except (TypeError, ValueError):
        fps = 0.0
    if not math.isfinite(fps) or fps <= 0.0:
        fps = 30.0
    return f"{round(fps, 2):g}"


@router.get("/api/video/preview/{video_id}")
def preview_clip_video(
    video_id: int,
    start: float = 0.0,
    end: float = 15.0,
    orientation: Literal["16_9", "9_16"] = "16_9",
    vertical_layout: Literal["center_crop", "blur_pad", "split_screen"] = "center_crop",
    cam_corner: Literal["top_left", "top_right", "bottom_left", "bottom_right"] = "top_left",
):
    """C1: prévia leve (360p, até 2 min) do trecho para conferir início e fim antes de exportar."""
    video = get_video_by_id(video_id, include_data=False)
    if not video:
        raise HTTPException(status_code=404, detail="Vídeo não encontrado")
    mkv_path = Path(video["file_path"])
    if not mkv_path.exists():
        raise HTTPException(status_code=404, detail="Arquivo MKV não encontrado no disco")

    s, e = clamp_window(
        _tempo_finito(start, "start"), _tempo_finito(end, "end"), float(video.get("duration_sec") or 0.0)
    )
    preview_dir = TEMP_DIR / "previews"
    layout_suffix = f"_{orientation}_{vertical_layout}_{cam_corner}" if orientation == "9_16" else ""
    preview_mp4 = (
        preview_dir / f"clip_v{video_id}_{int(video.get('mtime') or 0)}_{int(s * 10)}_{int(e * 10)}{layout_suffix}.mp4"
    )
    if not preview_mp4.exists() or preview_mp4.stat().st_size <= 1000:
        if not build_preview_proxy(
            mkv_path,
            s,
            e,
            preview_mp4,
            orientation=orientation,
            vertical_layout=vertical_layout,
            cam_corner=cam_corner,
        ):
            raise HTTPException(status_code=500, detail="Não foi possível gerar a prévia do trecho.")
        security.prune_directory(preview_dir)
    return FileResponse(
        str(preview_mp4),
        media_type="video/mp4",
        filename=preview_mp4.name,
        headers={"X-Video-Fps": _preview_fps_header(mkv_path)},
    )


@router.get("/api/video/waveform/{video_id}")
def preview_clip_waveform(
    video_id: int,
    start: float = 0.0,
    end: float = 15.0,
    bins: int = WAVEFORM_DEFAULT_BINS,
):
    """Retorna picos normalizados de áudio em cache para a linha do tempo de pré-visualização."""
    video = get_video_by_id(video_id, include_data=False)
    if not video:
        raise HTTPException(status_code=404, detail="Vídeo não encontrado")
    mkv_path = Path(video["file_path"])
    if not mkv_path.exists():
        raise HTTPException(status_code=404, detail="Arquivo MKV não encontrado no disco")

    s, e = clamp_window(
        _tempo_finito(start, "start"), _tempo_finito(end, "end"), float(video.get("duration_sec") or 0.0)
    )
    safe_bins = clamp_waveform_bins(bins)
    preview_dir = TEMP_DIR / "previews"
    cache_json = (
        preview_dir / f"wave_v{video_id}_{int(video.get('mtime') or 0)}_{int(s * 10)}_{int(e * 10)}_b{safe_bins}.json"
    )
    if cache_json.exists() and cache_json.stat().st_size > 2:
        try:
            cached = json.loads(cache_json.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and isinstance(cached.get("peaks"), list):
                return cached
        except (OSError, ValueError):
            pass

    payload = build_preview_waveform(mkv_path, s, e, cache_json, bins=safe_bins)
    if payload is None:
        raise HTTPException(status_code=500, detail="Não foi possível extrair a forma de onda do trecho.")
    security.prune_directory(preview_dir)
    return payload


class CutRequest(BaseModel):
    video_id: int
    start_sec: float = Field(allow_inf_nan=False)
    end_sec: float = Field(allow_inf_nan=False)
    title: str
    boost_discord: bool = True
    keep_all_tracks: bool = False
    exact_cut: bool = False
    orientation: Literal["16_9", "9_16"] = "16_9"
    container: Literal["mkv", "mp4"] = "mkv"
    vertical_layout: Literal["center_crop", "blur_pad", "split_screen"] = "center_crop"
    cam_corner: Literal["top_left", "top_right", "bottom_left", "bottom_right"] = "top_left"
    name_pattern: Literal["padrao", "titulo_primeiro", "titulo_tempo"] = "padrao"
    group_by_source: bool = False
    remove_silence: bool = False
    silence_noise_db: float = Field(default=-35.0, ge=-80.0, le=-5.0, allow_inf_nan=False)
    silence_min_duration: float = Field(default=1.0, ge=0.2, le=30.0, allow_inf_nan=False)
    silence_margin_sec: float = Field(default=0.2, ge=0.0, le=2.0, allow_inf_nan=False)


@router.post("/api/cut")
def cut_highlight(req: CutRequest):
    _ensure_not_busy(req.video_id, "exportar cortes deste vídeo")
    video = get_video_by_id(req.video_id, include_data=False)
    if not video:
        raise HTTPException(status_code=404, detail="Vídeo não encontrado")

    if req.start_sec < 0 or req.end_sec <= req.start_sec:
        raise HTTPException(status_code=400, detail="O fim do corte precisa ser maior que o início.")
    mkv_path = Path(video["file_path"])
    if not mkv_path.exists():
        raise HTTPException(status_code=404, detail="Arquivo MKV não encontrado no disco")
    # Mesma conferência de espaço do corte em lote (C3): um corte longo sem recodificar enche o disco.
    needed = cut_batch.estimate_batch_bytes(
        [{"start_sec": req.start_sec, "end_sec": req.end_sec}],
        int(video.get("file_size_bytes") or 0),
        float(video.get("duration_sec") or 0.0),
    )
    space_error = cut_batch.check_free_space(needed)
    if space_error:
        raise HTTPException(status_code=409, detail=space_error)
    res = export_lossless_highlight(
        mkv_path,
        req.start_sec,
        req.end_sec,
        req.title,
        boost_discord=req.boost_discord,
        keep_all_tracks=req.keep_all_tracks,
        exact_cut=req.exact_cut,
        orientation=req.orientation,
        container=req.container,
        vertical_layout=req.vertical_layout,
        cam_corner=req.cam_corner,
        name_pattern=req.name_pattern,
        group_by_source=req.group_by_source,
        remove_silence=req.remove_silence,
        silence_noise_db=req.silence_noise_db,
        silence_min_duration=req.silence_min_duration,
        silence_margin_sec=req.silence_margin_sec,
    )
    if not res["success"]:
        raise api_errors.api_error(
            500,
            res.get("error") or "Erro ao exportar corte",
            fallback_code="falha_ffmpeg",
            error_info=res.get("error_info"),
            log_label="cut_highlight",
        )
    return res


class CutItem(BaseModel):
    start_sec: float = Field(allow_inf_nan=False)
    end_sec: float = Field(allow_inf_nan=False)
    title: str = "Corte"


class CutBatchRequest(BaseModel):
    video_id: int
    items: list[CutItem]
    boost_discord: bool = True
    keep_all_tracks: bool = False
    exact_cut: bool = False
    orientation: Literal["16_9", "9_16"] = "16_9"
    container: Literal["mkv", "mp4"] = "mkv"
    vertical_layout: Literal["center_crop", "blur_pad", "split_screen"] = "center_crop"
    cam_corner: Literal["top_left", "top_right", "bottom_left", "bottom_right"] = "top_left"
    name_pattern: Literal["padrao", "titulo_primeiro", "titulo_tempo"] = "padrao"
    group_by_source: bool = False
    remove_silence: bool = False
    silence_noise_db: float = Field(default=-35.0, ge=-80.0, le=-5.0, allow_inf_nan=False)
    silence_min_duration: float = Field(default=1.0, ge=0.2, le=30.0, allow_inf_nan=False)
    silence_margin_sec: float = Field(default=0.2, ge=0.0, le=2.0, allow_inf_nan=False)
    merge: bool = False
    compilation_title: str | None = None


@router.post("/api/cut/batch")
def start_cut_batch(req: CutBatchRequest):
    """C3: exporta vários cortes em fila (um por vez, em ordem cronológica)."""
    if req.merge and req.remove_silence:
        # Trechos sem pausas são recodificados e os demais copiados: juntar os dois sem recodificar corrompe o vídeo.
        raise HTTPException(
            status_code=400,
            detail="Unir em um vídeo só ainda não funciona junto com Remover pausas de silêncio. Desligue uma das duas opções.",
        )
    _ensure_not_busy(req.video_id, "exportar cortes deste vídeo")
    video = get_video_by_id(req.video_id, include_data=False)
    if not video:
        raise HTTPException(status_code=404, detail="Vídeo não encontrado")
    mkv_path = Path(video["file_path"])
    if not mkv_path.exists():
        raise HTTPException(status_code=404, detail="Arquivo MKV não encontrado no disco")
    try:
        job_id = cut_batch.start_batch(
            req.video_id,
            mkv_path,
            [i.model_dump() for i in req.items],
            options={
                "boost_discord": req.boost_discord,
                "keep_all_tracks": req.keep_all_tracks,
                "exact_cut": req.exact_cut,
                "orientation": req.orientation,
                "container": req.container,
                "vertical_layout": req.vertical_layout,
                "cam_corner": req.cam_corner,
                "name_pattern": req.name_pattern,
                "group_by_source": req.group_by_source,
                "remove_silence": req.remove_silence,
                "silence_noise_db": req.silence_noise_db,
                "silence_min_duration": req.silence_min_duration,
                "silence_margin_sec": req.silence_margin_sec,
                "merge": req.merge,
                "compilation_title": req.compilation_title,
            },
            busy_check=lambda: _ensure_not_busy(req.video_id, "exportar cortes deste vídeo"),
            source_bytes=int(video.get("file_size_bytes") or 0),
            source_duration=float(video.get("duration_sec") or 0.0),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return cut_batch.get_job(job_id)


@router.get("/api/cut/batch/active")
def get_active_cut_batch():
    """Retorna o payload completo da fila de cortes ativa, ou {'active': None}."""
    job_id = cut_batch.running_job_id()
    if not job_id:
        return {"active": None}
    job = cut_batch.get_job(job_id)
    if not job or job.get("state") != "running":
        return {"active": None}
    video = get_video_by_id(job["video_id"], include_data=False)
    if video:
        job["video_filename"] = video.get("filename") or ""
        job["video_game_name"] = video.get("game_name") or ""
    return job


@router.get("/api/cut/batch/{job_id}")
def get_cut_batch(job_id: str):
    job = cut_batch.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Fila de cortes não encontrada")
    return job


@router.post("/api/cut/batch/{job_id}/cancel")
def cancel_cut_batch(job_id: str):
    """Cancela os itens que ainda não começaram (o corte em andamento termina)."""
    if not cut_batch.cancel_job(job_id):
        raise HTTPException(status_code=404, detail="Nenhuma fila em andamento com este código")
    return {"success": True}


class EmbedChaptersRequest(BaseModel):
    mode: str | None = "both"  # "both" | "highlights" | "chapters"


def _resolve_chapters_for_media(data: dict) -> tuple[list[dict], bool]:
    overrides = data.get("youtube_overrides")
    if isinstance(overrides, dict) and isinstance(overrides.get("chapters"), list):
        return list(overrides["chapters"]), True
    return list(data.get("chapters") or []), False


@router.post("/api/embed-chapters/{video_id}")
def embed_chapters(video_id: int, req: EmbedChaptersRequest):
    _ensure_not_busy(video_id, "embutir capítulos neste MKV")
    video = get_video_data_fields(video_id, ("chapters", "highlights", "youtube_overrides"))
    if not video or not video.get("has_data"):
        raise HTTPException(status_code=404, detail="Vídeo ou dados de capítulos não encontrados")

    mode = (req.mode or "both").strip().lower()
    if mode not in ("both", "highlights", "chapters"):
        mode = "both"

    mkv_path = Path(video["file_path"])
    data = video["data"]
    chapters, _ = _resolve_chapters_for_media(data)
    res = embed_chapters_into_mkv(
        mkv_path=mkv_path, chapters=chapters, highlights=data.get("highlights") or [], mode=mode
    )
    if not res.get("success"):
        raise api_errors.api_error(
            500,
            res.get("error") or "Erro ao embutir capítulos no MKV",
            fallback_code="falha_ffmpeg",
            error_info=res.get("error_info"),
            log_label="embed_chapters",
        )
    return res


def _chapters_text_for_video(video_id: int):
    video = get_video_data_fields(video_id, ("chapters", "youtube_overrides"))
    if not video or not video.get("has_data"):
        raise HTTPException(
            status_code=404, detail="Esta gravação ainda não tem capítulos. Analise o vídeo com a IA primeiro."
        )
    chapters, is_overridden = _resolve_chapters_for_media(video["data"])
    if not chapters:
        raise HTTPException(
            status_code=404, detail="Esta gravação ainda não tem capítulos. Analise o vídeo com a IA primeiro."
        )
    if is_overridden:
        text = "\n".join(
            f"{str(c.get('timestamp') or c.get('time') or '00:00:00').strip()} - {str(c.get('title') or c.get('name') or 'Capítulo').strip()}"
            for c in chapters
            if isinstance(c, dict)
        )
    else:
        text = build_chapters_text(chapters, duration_sec=video.get("duration_sec"))
    count = len(text.splitlines())
    warning = None
    if count < 3:
        warning = "O YouTube só cria capítulos com 3 ou mais marcações; esta lista tem menos que isso."
    return video, text, count, warning


@router.get("/api/chapters/text/{video_id}")
def get_chapters_text(video_id: int):
    """C5: capítulos em texto puro para o botão "Copiar capítulos"."""
    _, text, count, warning = _chapters_text_for_video(video_id)
    return {"text": text, "count": count, "warning": warning}


@router.post("/api/chapters/export/{video_id}")
def export_chapters_txt(video_id: int):
    """C5: salva `<nome da gravação> - capitulos.txt` ao lado do MKV (sobrescreve a versão anterior)."""
    video, text, count, warning = _chapters_text_for_video(video_id)
    mkv_path = security.resolve_contained_path(video.get("file_path"), config.OBS_RECORDINGS_DIR)
    if mkv_path is None:
        raise HTTPException(status_code=400, detail="Caminho do vídeo fora da pasta de gravações permitida.")
    chapters_suffix = " - capitulos.txt"
    parent_len = len(str(mkv_path.parent).rstrip("\\/"))
    max_stem_len = WINDOWS_MAX_PATH_LEN - parent_len - 1 - len(chapters_suffix)
    if max_stem_len < 1:
        raise HTTPException(
            status_code=500,
            detail=(
                f"Caminho da pasta muito longo ({parent_len} caracteres; limite do Windows: {WINDOWS_MAX_PATH_LEN}). "
                "Mova a gravação para uma pasta com nome mais curto e tente novamente."
            ),
        )
    safe_stem = mkv_path.stem[:max_stem_len].rstrip(" .-") or mkv_path.stem[:max_stem_len] or "capitulos"[:max_stem_len]
    out_path = security.resolve_contained_path(
        mkv_path.with_name(f"{safe_stem}{chapters_suffix}"),
        config.OBS_RECORDINGS_DIR,
    )
    if out_path is None:
        raise HTTPException(
            status_code=400, detail="Caminho do arquivo de capítulos fora da pasta de gravações permitida."
        )
    try:
        safe_write_text_windows(out_path, text + "\n", encoding="utf-8")
    except OSError as e:
        raise api_errors.api_error(
            500,
            e,
            fallback_code="falha_gravacao_arquivo",
            log_label="export_chapters_txt",
        )
    return {"success": True, "path": str(out_path), "filename": out_path.name, "count": count, "warning": warning}


class NleExportItem(BaseModel):
    start_sec: float = Field(allow_inf_nan=False)
    end_sec: float = Field(allow_inf_nan=False)
    title: str = "Melhor momento"
    note: str = ""


class NleExportRequest(BaseModel):
    format: Literal["edl", "fcpxml", "xmeml", "csv"] = "fcpxml"
    scope: Literal["selected", "highlights", "chapters", "both"] = "selected"
    items: list[NleExportItem] | None = None
    delivery: Literal["sidecar", "download"] = "sidecar"


def _ascii_header_filename(filename: str, fallback: str) -> str:
    cleaned = re.sub(r"[^\x20-\x7e]", "_", filename)
    cleaned = cleaned.replace('"', "").replace("\\", "").strip()
    return cleaned or fallback


@router.post("/api/nle/export/{video_id}")
def export_nle_timeline(video_id: int, req: NleExportRequest):
    """Exporta capítulos e melhores momentos para EDL, FCPXML, Premiere XMEML ou CSV do Resolve."""
    video = get_video_data_fields(video_id, ("chapters", "highlights", "youtube_overrides"))
    if not video:
        raise HTTPException(status_code=404, detail="Vídeo não encontrado.")

    raw_data = video.get("data")
    data: dict = raw_data if isinstance(raw_data, dict) else {}
    chapters_raw, _ = _resolve_chapters_for_media(data)
    ai_highlights_raw = list(data.get("highlights") or [])

    custom_items: list[dict] | None = None
    if req.items is not None:
        custom_items = []
        for item in req.items:
            if item.start_sec < 0 or item.end_sec <= item.start_sec:
                raise HTTPException(
                    status_code=400,
                    detail="Todos os trechos selecionados precisam ter o fim maior que o início.",
                )
            custom_items.append(item.model_dump())

    if not video.get("has_data") and not custom_items:
        raise HTTPException(
            status_code=404,
            detail="Esta gravação ainda não tem capítulos nem melhores momentos. Analise o vídeo com a IA primeiro.",
        )

    if req.scope == "selected":
        if custom_items is not None:
            if not custom_items:
                if not ai_highlights_raw and not chapters_raw:
                    raise HTTPException(
                        status_code=404,
                        detail="Esta gravação ainda não tem capítulos nem melhores momentos. Analise o vídeo com a IA primeiro.",
                    )
                raise HTTPException(
                    status_code=400,
                    detail="Selecione pelo menos um melhor momento antes de exportar para o editor.",
                )
            highlights_src = custom_items
        else:
            highlights_src = ai_highlights_raw
        chapters_src: list[dict] = []
    elif req.scope == "highlights":
        highlights_src = custom_items if custom_items else ai_highlights_raw
        chapters_src = []
    elif req.scope == "chapters":
        highlights_src = []
        chapters_src = chapters_raw
    else:
        highlights_src = custom_items if custom_items else ai_highlights_raw
        chapters_src = chapters_raw

    norm_chapters = normalize_chapters(chapters_src)
    norm_highlights = normalize_highlights(highlights_src)

    if req.scope == "chapters" and not norm_chapters:
        raise HTTPException(
            status_code=404,
            detail="Esta gravação ainda não tem capítulos. Analise o vídeo com a IA primeiro.",
        )
    if req.scope in ("selected", "highlights") and not norm_highlights:
        raise HTTPException(
            status_code=404,
            detail="Esta gravação ainda não tem melhores momentos. Analise o vídeo com a IA primeiro.",
        )
    if req.scope == "both" and not norm_chapters and not norm_highlights:
        raise HTTPException(
            status_code=404,
            detail="Esta gravação ainda não tem capítulos nem melhores momentos. Analise o vídeo com a IA primeiro.",
        )

    mkv_path = Path(video["file_path"])
    probe_info = probe_media_for_nle(mkv_path, fallback_duration=float(video.get("duration_sec") or 0.0))
    exported = generate_nle_export(
        fmt=req.format,
        scope=req.scope,
        media_path=mkv_path,
        probe_info=probe_info,
        chapters=chapters_src,
        highlights=highlights_src,
        title=mkv_path.stem,
    )

    ext = exported["extension"]
    out_filename = f"{mkv_path.stem} - timeline.{ext}"

    if req.delivery == "download":
        ascii_name = _ascii_header_filename(out_filename, f"timeline.{ext}")
        quoted_name = quote(out_filename)
        return Response(
            content=exported["content"].encode("utf-8"),
            media_type=exported["mime_type"],
            headers={
                "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quoted_name}",
                "X-NLE-Count": str(exported["count"]),
                "X-NLE-Fps": f"{exported['fps']:g}",
            },
        )

    contained_mkv = security.resolve_contained_path(video.get("file_path"), config.OBS_RECORDINGS_DIR)
    if contained_mkv is None:
        raise HTTPException(status_code=400, detail="Caminho do vídeo fora da pasta de gravações permitida.")
    out_path = security.resolve_contained_path(
        contained_mkv.with_name(out_filename),
        config.OBS_RECORDINGS_DIR,
    )
    if out_path is None:
        raise HTTPException(
            status_code=400,
            detail="Caminho do arquivo de linha do tempo fora da pasta de gravações permitida.",
        )
    if out_path == contained_mkv:
        raise HTTPException(status_code=400, detail="O arquivo exportado não pode sobrescrever a gravação original.")
    try:
        safe_write_text_windows(out_path, exported["content"], encoding="utf-8")
    except OSError as e:
        raise api_errors.api_error(500, e, fallback_code="falha_gravacao_arquivo", log_label="export_nle_timeline")

    return {
        "success": True,
        "path": str(out_path),
        "filename": out_path.name,
        "format": req.format,
        "scope": req.scope,
        "count": exported["count"],
        "fps": exported["fps"],
    }
