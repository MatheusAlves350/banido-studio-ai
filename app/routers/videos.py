"""Rotas de status, lista de vídeos, jogos e detalhes do vídeo."""

from fastapi import APIRouter
from pathlib import Path
from fastapi import HTTPException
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
    update_video_publish_metadata,
    has_video_data,
)
from app.ai.youtube import (
    build_youtube_description,
    build_youtube_tags_csv,
    format_chapters_list,
    parse_chapters_text,
    sanitize_video_title,
    normalize_youtube_chapters,
)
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

    # Garantir que descrição, capítulos (regra 00:00:00 do YouTube), tags e títulos sigam sempre o formato mais recente,
    # preservando campos editados manualmente pelo usuário na aba Publicar.
    data = video.get("data")
    if include_data and isinstance(data, dict) and data:
        edited_fields = set(data.get("publish_edited_fields") or [])
        if isinstance(data.get("title_options"), list):
            data["title_options"] = [sanitize_video_title(t) for t in data["title_options"] if str(t or "").strip()]
        if "chapters" not in edited_fields and isinstance(data.get("chapters"), list) and data["chapters"]:
            data["chapters"] = normalize_youtube_chapters(data["chapters"], duration_sec=video.get("duration_sec"))
        if "youtube_tags_csv" not in edited_fields:
            data["youtube_tags_csv"] = build_youtube_tags_csv(data)
        if "youtube_description" not in edited_fields:
            data["youtube_description"] = build_youtube_description(data)
        if "thumbnails" in data:
            data["thumbnails"] = sanitize_thumbnails(data.get("thumbnails"))
    return video


class PublishMetadataUpdateRequest(BaseModel):
    title: str | None = None
    youtube_description: str | None = None
    youtube_tags_csv: str | None = None
    chapters_text: str | None = None
    chapters: list[dict[str, str]] | None = None
    restore_original: bool = False


def _build_publish_original_snapshot(video: dict, ai_data: dict) -> dict:
    """Monta cópia original gerada pela IA para restauração segura (inclusive em vídeos legados)."""
    existing = ai_data.get("publish_original")
    if isinstance(existing, dict) and existing:
        return {
            "title": str(existing.get("title") or ""),
            "youtube_description": str(existing.get("youtube_description") or ""),
            "youtube_tags_csv": str(existing.get("youtube_tags_csv") or ""),
            "chapters": list(existing.get("chapters") or []),
        }
    title_options = [sanitize_video_title(t) for t in (ai_data.get("title_options") or []) if str(t or "").strip()]
    base_data = dict(ai_data)
    base_data.pop("publish_edited_fields", None)
    norm_chapters = (
        normalize_youtube_chapters(base_data.get("chapters") or [], duration_sec=video.get("duration_sec"))
        if base_data.get("chapters")
        else []
    )
    base_data["chapters"] = norm_chapters
    base_tags = build_youtube_tags_csv(base_data)
    base_data["youtube_tags_csv"] = base_tags
    base_desc = build_youtube_description(base_data)
    return {
        "title": title_options[0] if title_options else "",
        "youtube_description": base_desc,
        "youtube_tags_csv": base_tags,
        "chapters": norm_chapters,
    }


@router.patch("/api/video/{video_id}/publish-metadata")
def update_publish_metadata(video_id: int, req: PublishMetadataUpdateRequest):
    """Persiste edições da aba Publicar (título, descrição, tags e capítulos) ou restaura o original da IA."""
    _ensure_not_busy(video_id, "salvar metadados de publicação deste vídeo")
    video = get_video_by_id(video_id, include_data=True)
    if not video or not video.get("data"):
        raise HTTPException(status_code=404, detail="Dados de publicação não encontrados para este vídeo.")

    ai_data = dict(video["data"])
    original = _build_publish_original_snapshot(video, ai_data)
    if not isinstance(ai_data.get("publish_original"), dict) or not ai_data.get("publish_original"):
        ai_data["publish_original"] = original

    if req.restore_original:
        restored_title = str(original.get("title") or "")
        restored_desc = str(original.get("youtube_description") or "")
        restored_tags = str(original.get("youtube_tags_csv") or "")
        restored_chapters = list(original.get("chapters") or [])
        ai_data["youtube_description"] = restored_desc
        ai_data["youtube_tags_csv"] = restored_tags
        ai_data["chapters"] = restored_chapters
        ai_data.pop("publish_edited_fields", None)
        update_video_publish_metadata(video_id, ai_data=ai_data, chosen_title=restored_title)
        return {
            "success": True,
            "restored": True,
            "chosen_title": restored_title,
            "youtube_description": restored_desc,
            "youtube_tags_csv": restored_tags,
            "chapters": restored_chapters,
            "chapters_text": format_chapters_list(restored_chapters),
        }

    edited_fields = set(ai_data.get("publish_edited_fields") or [])
    new_chosen_title: str | None = None
    if req.title is not None:
        new_chosen_title = req.title.strip()

    if req.youtube_description is not None:
        ai_data["youtube_description"] = req.youtube_description
        edited_fields.add("youtube_description")

    if req.youtube_tags_csv is not None:
        ai_data["youtube_tags_csv"] = req.youtube_tags_csv
        edited_fields.add("youtube_tags_csv")

    if req.chapters_text is not None:
        try:
            parsed_chapters = parse_chapters_text(req.chapters_text)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        ai_data["chapters"] = parsed_chapters
        edited_fields.add("chapters")
    elif req.chapters is not None:
        normalized_input: list[dict[str, str]] = []
        for idx, ch in enumerate(req.chapters, start=1):
            ts = str(ch.get("timestamp") or "").strip()
            ch_title = str(ch.get("title") or "").strip()
            try:
                parsed_one = parse_chapters_text(f"{ts} - {ch_title}")
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc).replace("Linha 1 ", f"Linha {idx} ")) from exc
            normalized_input.extend(parsed_one)
        ai_data["chapters"] = normalized_input
        edited_fields.add("chapters")

    ai_data["publish_edited_fields"] = sorted(edited_fields)
    update_video_publish_metadata(video_id, ai_data=ai_data, chosen_title=new_chosen_title)

    final_title = new_chosen_title if new_chosen_title is not None else str(video.get("chosen_title") or "")
    final_chapters = ai_data.get("chapters") or []
    return {
        "success": True,
        "restored": False,
        "chosen_title": final_title,
        "youtube_description": str(ai_data.get("youtube_description") or ""),
        "youtube_tags_csv": str(ai_data.get("youtube_tags_csv") or ""),
        "chapters": final_chapters,
        "chapters_text": format_chapters_list(final_chapters),
    }
