"""Editor de transcrição: corrigir o texto de uma fala e regenerar o .srt (A6)."""
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app import config, security
from app.ai.prompt import format_transcript_for_ai
from app.ai.youtube import build_youtube_description
from app.database import get_video_by_id, now_str, save_video_result
from app.transcription.srt import export_srt_file
from app.transcription.edits import (
    clean_text, edit_matches_segment, load_edits, save_edits, segment_matches, suggest_glossary_terms,
)
from app.transcription.glossary import load_glossary
from app.voice_bank import list_known_voice_names
from app.worker_control import RESTORE_RWLOCK, _ensure_not_busy, get_video_lock

router = APIRouter()


class TranscriptEditRequest(BaseModel):
    index: int
    start: float
    text: str = ""


class TranscriptUndoRequest(BaseModel):
    index: int
    start: float


def _load_segment(video_id: int, index: int, start: float):
    video = get_video_by_id(video_id)
    if not video or not video.get("data"):
        raise HTTPException(status_code=404, detail="Vídeo ou transcrição não encontrados")
    segments = video["data"].get("segments") or []
    if index < 0 or index >= len(segments) or not segment_matches(segments[index], start):
        raise HTTPException(status_code=409, detail="A legenda mudou desde que foi aberta. Recarregue o vídeo e tente de novo.")
    return video, segments


def _persist(video: dict[str, Any], segments: list) -> str:
    """Regrava o .srt e atualiza texto da IA e descrição do YouTube, como na confirmação de vozes."""
    ai_data = video["data"]
    mkv_path = security.resolve_contained_path(video.get("file_path"), config.OBS_RECORDINGS_DIR)
    if mkv_path is None:
        raise HTTPException(status_code=400, detail="Caminho do vídeo fora da pasta de gravações permitida.")
    srt_candidate = Path(video["srt_path"]) if video.get("srt_path") else mkv_path.with_suffix(".srt")
    srt_path = security.resolve_contained_path(srt_candidate, config.OBS_RECORDINGS_DIR)
    if srt_path is None:
        raise HTTPException(status_code=400, detail="Caminho da legenda fora da pasta de gravações permitida.")
    export_srt_file(segments, srt_path)
    ai_data["raw_transcript_prompt"] = format_transcript_for_ai(
        segments,
        ai_data.get("hype_scores", []),
        manual_game=ai_data.get("main_game", video.get("game_name", "")),
        known_friends=list_known_voice_names(exclude_host=False),
        extra_context=video.get("session_context", ""),
    )
    yt_desc = build_youtube_description(ai_data)
    ai_data["youtube_description"] = yt_desc
    save_video_result(
        video_id=video["id"],
        game_name=video.get("game_name", ""),
        duration=video.get("duration_sec", 0.0),
        mosaic_path=video.get("mosaic_path", ""),
        srt_path=str(srt_path),
        ai_data=ai_data,
    )
    return yt_desc


def _response(edits: dict, text: str, youtube_description: str) -> dict[str, Any]:
    return {
        "success": True,
        "text": text,
        "edits": edits,
        "youtube_description": youtube_description,
        "glossary_suggestions": suggest_glossary_terms(edits, load_glossary()),
    }


@router.post("/api/video/{video_id}/transcript/edit")
def edit_transcript_segment(video_id: int, req: TranscriptEditRequest):
    _ensure_not_busy(video_id, "editar a legenda deste vídeo")
    text = clean_text(req.text)
    if not text:
        raise HTTPException(status_code=400, detail="O texto da fala não pode ficar vazio.")
    with RESTORE_RWLOCK.read_lock(), get_video_lock(video_id):
        _ensure_not_busy(video_id, "editar a legenda deste vídeo")
        video, segments = _load_segment(video_id, req.index, req.start)
        seg = segments[req.index]
        edits = load_edits(video_id)
        key = str(req.index)
        existing = edits.get(key)
        original = (
            existing["original"]
            if existing is not None and edit_matches_segment(existing, seg)
            else str(seg.get("text", "")).strip()
        )
        if text == original:
            if edit_matches_segment(existing, seg):
                edits.pop(key, None)
        else:
            edits[key] = {"start": seg.get("start", 0.0), "original": original, "text": text, "edited_at": now_str()}
        seg["text"] = text
        yt_desc = _persist(video, segments)
        save_edits(video_id, edits)
    return _response(edits, text, yt_desc)


@router.post("/api/video/{video_id}/transcript/undo")
def undo_transcript_edit(video_id: int, req: TranscriptUndoRequest):
    _ensure_not_busy(video_id, "desfazer a edição da legenda deste vídeo")
    with RESTORE_RWLOCK.read_lock(), get_video_lock(video_id):
        _ensure_not_busy(video_id, "desfazer a edição da legenda deste vídeo")
        video, segments = _load_segment(video_id, req.index, req.start)
        seg = segments[req.index]
        edits = load_edits(video_id)
        key = str(req.index)
        existing = edits.get(key)
        if not edit_matches_segment(existing, seg):
            raise HTTPException(status_code=404, detail="Esta fala não foi editada.")
        edit = edits.pop(key)
        restored_text = edit["original"]
        seg["text"] = restored_text
        yt_desc = _persist(video, segments)
        save_edits(video_id, edits)
    return _response(edits, restored_text, yt_desc)
