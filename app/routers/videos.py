"""Rotas de status, lista de vídeos, jogos e detalhes do vídeo."""

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.config import (
    BASE_DIR,
    OBS_RECORDINGS_DIR,
    VOICE_BANK_DIR,
    CLIPS_DIR,
    TEMP_DIR,
    HOST_SPEAKER_NAME,
    GROUP_NAME,
    PC_SPECS,
)
from app.database import (
    sync_obs_videos,
    get_all_videos,
    get_video_by_id,
    get_job_count,
    get_job_by_id,
    now_str,
    set_video_audio_normalized,
    get_game_history,
    record_game_history,
    delete_game_from_history,
    update_video_game_and_context,
    has_video_data,
    update_video_youtube_overrides,
    clear_video_youtube_overrides,
)
from app.ai.youtube import (
    apply_youtube_overrides,
    build_youtube_description,
    build_youtube_tags_csv,
    sanitize_video_title,
    normalize_youtube_chapters,
    parse_chapters_text,
)
from app.library_search import search_library
from app.lossless_media import inspect_mkv_audio_norm
from app.thumbnails import sanitize_thumbnails
from app.transcription.edits import load_edits
from app.voice_bank import list_known_voice_names
from app.friendly_errors import explain
from app.worker_control import (
    ACTIVE_PROCESSES,
    AUDIO_NORM_CHECK_CACHE,
    PROCESS_LOCK,
    _ensure_not_busy,
    reconcile_worker_processes,
)

router = APIRouter()


@router.get("/api/status")
def server_status():
    reconcile_worker_processes()
    with PROCESS_LOCK:
        active_snapshot = list(ACTIVE_PROCESSES.items())
    active_jobs = []
    batch_job = None
    for vid, info in active_snapshot:
        job = get_job_by_id(info["job_id"])
        if job:
            entry = {
                "video_id": vid,
                "job_id": job["id"],
                "pid": info["proc"].pid,
                "mode": info.get("mode", "full"),
                "filename": job["filename"],
                "last_step": job["last_step"],
                "progress_pct": job["progress_pct"],
                "elapsed_sec": job["elapsed_sec"],
                "eta_sec": job.get("eta_sec"),
            }
            active_jobs.append(entry)
            if vid == 0 and info.get("mode") == "normalize_batch":
                batch_job = entry
    return {
        "online": True,
        "server_time": now_str(),
        "active_count": len(active_jobs),
        "active_jobs": active_jobs,
        "batch_audio_active": batch_job is not None,
        "batch_job": batch_job,
        "total_jobs": get_job_count(),
        "config": {
            "host_name": HOST_SPEAKER_NAME,
            "group_name": GROUP_NAME,
            "base_dir": str(BASE_DIR),
            "obs_dir": str(OBS_RECORDINGS_DIR),
            "clips_dir": str(CLIPS_DIR),
            "voice_bank_dir": str(VOICE_BANK_DIR),
            "temp_dir": str(TEMP_DIR),
            "gpu": PC_SPECS.get("gpu", ""),
        },
    }


@router.get("/api/videos")
def list_videos(sync: bool = True):
    reconcile_worker_processes()
    if sync:
        AUDIO_NORM_CHECK_CACHE.clear()
        sync_obs_videos(OBS_RECORDINGS_DIR)
    videos = get_all_videos()
    return {"videos": videos}


@router.get("/api/library/search")
def search_library_speech(q: str = "", limit: int = 100):
    """Busca uma palavra ou frase nas falas de todas as gravações (E7)."""
    return search_library(q, limit=limit)


@router.get("/api/games")
def list_games():
    return {"games": get_game_history(limit=40)}


class GameHistoryRequest(BaseModel):
    name: str
    default_context: str | None = None


@router.post("/api/games")
def add_game_history(req: GameHistoryRequest):
    clean = " ".join(str(req.name or "").strip().split())
    if not clean:
        raise HTTPException(status_code=400, detail="Informe o nome do jogo.")
    record_game_history(clean, default_context=req.default_context, increment=True)
    return {"success": True, "games": get_game_history(limit=40)}


@router.delete("/api/games/{game_name:path}")
def remove_game_history(game_name: str):
    delete_game_from_history(game_name)
    return {"success": True, "games": get_game_history(limit=40)}


class VideoGameContextRequest(BaseModel):
    game_name: str | None = ""
    session_context: str | None = ""
    save_default_context: bool = False


@router.post("/api/video/{video_id}/game")
def save_video_game_and_context(video_id: int, req: VideoGameContextRequest):
    video = get_video_by_id(video_id, include_data=False)
    if not video:
        raise HTTPException(status_code=404, detail="Vídeo não encontrado")
    clean_ctx = str(req.session_context or "").strip()
    update_video_game_and_context(
        video_id=video_id,
        game_name=req.game_name,
        session_context=clean_ctx if clean_ctx else None,
        save_default_context=req.save_default_context,
    )
    return {
        "success": True,
        "game_name": " ".join(str(req.game_name or "").strip().split()),
        "session_context": clean_ctx if clean_ctx else str(video.get("session_context") or "").strip(),
        "games": get_game_history(limit=40),
    }


def _apply_effective_youtube_metadata(data: dict[str, Any], duration_sec: float | None = None) -> dict[str, bool]:
    """Recomputa os metadados padrão da IA e aplica `youtube_overrides` por cima sem sobrescrever edições manuais."""
    if isinstance(data.get("title_options"), list):
        data["title_options"] = [sanitize_video_title(t) for t in data["title_options"] if str(t or "").strip()]
    if isinstance(data.get("chapters"), list) and data["chapters"]:
        data["chapters"] = normalize_youtube_chapters(data["chapters"], duration_sec=duration_sec)
    data["youtube_tags_csv"] = build_youtube_tags_csv(data)
    data["youtube_description"] = build_youtube_description(data)
    active = apply_youtube_overrides(data)
    data["youtube_overrides_active"] = active
    return active


class YoutubeMetadataPatchRequest(BaseModel):
    youtube_description: str | None = None
    youtube_tags_csv: str | None = None
    chapters: list[dict[str, Any]] | None = None
    chapters_text: str | None = None


@router.patch("/api/video/{video_id}/youtube-metadata")
def update_video_youtube_metadata(video_id: int, req: YoutubeMetadataPatchRequest):
    """Persiste sobrescritas manuais de descrição, tags e capítulos em `youtube_overrides`."""
    _ensure_not_busy(video_id, "salvar metadados deste vídeo")
    video = get_video_by_id(video_id, include_data=True)
    if not video or not video.get("data"):
        raise HTTPException(status_code=404, detail="Vídeo ou dados de metadados não encontrados")

    data = video["data"]
    existing_overrides = data.get("youtube_overrides")
    overrides: dict[str, Any] = dict(existing_overrides) if isinstance(existing_overrides, dict) else {}

    if req.youtube_description is not None:
        overrides["youtube_description"] = req.youtube_description
    if req.youtube_tags_csv is not None:
        overrides["youtube_tags_csv"] = req.youtube_tags_csv
    if req.chapters is not None:
        cleaned_chapters: list[dict[str, str]] = []
        for item in req.chapters:
            if not isinstance(item, dict):
                continue
            ts = str(item.get("timestamp") or item.get("time") or "").strip()
            title = str(item.get("title") or item.get("name") or "").strip()
            if ts and title:
                cleaned_chapters.append({"timestamp": ts, "title": title})
        overrides["chapters"] = cleaned_chapters
    elif req.chapters_text is not None:
        parsed_chapters, invalid_lines = parse_chapters_text(req.chapters_text)
        if invalid_lines:
            raise HTTPException(
                status_code=400,
                detail=f'Linha de capítulo inválida: "{invalid_lines[0]}". Use o formato 00:00:00 - Título ou 00:00 - Título.',
            )
        overrides["chapters"] = parsed_chapters

    if not update_video_youtube_overrides(video_id, overrides):
        raise HTTPException(status_code=500, detail="Não foi possível salvar os metadados no banco de dados.")

    data["youtube_overrides"] = overrides
    active = _apply_effective_youtube_metadata(data, duration_sec=video.get("duration_sec"))
    return {
        "success": True,
        "youtube_description": data.get("youtube_description", ""),
        "youtube_tags_csv": data.get("youtube_tags_csv", ""),
        "chapters": data.get("chapters", []),
        "youtube_overrides_active": active,
    }


@router.delete("/api/video/{video_id}/youtube-metadata")
def reset_video_youtube_metadata(video_id: int):
    """Remove `youtube_overrides` e devolve os metadados recomputados a partir da saída original da IA."""
    _ensure_not_busy(video_id, "restaurar metadados deste vídeo")
    video = get_video_by_id(video_id, include_data=True)
    if not video or not video.get("data"):
        raise HTTPException(status_code=404, detail="Vídeo ou dados de metadados não encontrados")

    if not clear_video_youtube_overrides(video_id):
        raise HTTPException(status_code=500, detail="Não foi possível restaurar os metadados no banco de dados.")

    data = video["data"]
    data.pop("youtube_overrides", None)
    active = _apply_effective_youtube_metadata(data, duration_sec=video.get("duration_sec"))
    return {
        "success": True,
        "youtube_description": data.get("youtube_description", ""),
        "youtube_tags_csv": data.get("youtube_tags_csv", ""),
        "chapters": data.get("chapters", []),
        "youtube_overrides_active": active,
    }


@router.get("/api/video/{video_id}")
def get_video_details(video_id: int, include_data: bool = True):
    reconcile_worker_processes()
    video = get_video_by_id(video_id, include_data=include_data)
    if not video:
        raise HTTPException(status_code=404, detail="Vídeo não encontrado")
    with PROCESS_LOCK:
        video["is_worker_alive"] = video_id in ACTIVE_PROCESSES
    video["has_video_data"] = has_video_data(video_id)
    msg = video.get("progress_msg") or ""
    if video.get("status") == "error" or (video.get("status") == "unprocessed" and "interrompido" in msg):
        video["error_info"] = explain(msg)
    if include_data:
        video["known_friends"] = list_known_voice_names(exclude_host=False)
        video["transcript_edits"] = load_edits(video_id)

    # Sincroniza status de normalização da tag do MKV com cache em memória (evita ffprobe a cada clique!)
    if not video.get("audio_normalized") and video.get("status") != "processing":
        try:
            mkv_p = Path(video["file_path"])
            if mkv_p.exists():
                cur_mtime = float(mkv_p.stat().st_mtime)
                cached = AUDIO_NORM_CHECK_CACHE.get(video_id)
                if cached is None or abs(cached[0] - cur_mtime) > 0.5:
                    insp = inspect_mkv_audio_norm(mkv_p)
                    is_norm = bool(insp.get("is_normalized"))
                    AUDIO_NORM_CHECK_CACHE[video_id] = (cur_mtime, is_norm)
                    if is_norm:
                        set_video_audio_normalized(video_id, normalized=True)
                        video["audio_normalized"] = 1
                elif cached[1]:
                    set_video_audio_normalized(video_id, normalized=True)
                    video["audio_normalized"] = 1
        except Exception:
            pass

    # Garantir que descrição, capítulos (regra 00:00:00 do YouTube), tags e títulos sigam sempre o formato mais recente
    # preservando eventuais sobrescritas manuais salvas em youtube_overrides
    data = video.get("data")
    if include_data and isinstance(data, dict) and data:
        _apply_effective_youtube_metadata(data, duration_sec=video.get("duration_sec"))
        if "thumbnails" in data:
            data["thumbnails"] = sanitize_thumbnails(data.get("thumbnails"))
    return video
