"""Editor de transcrição: corrigir texto/locutor de uma fala, regenerar o .srt e exportar legendas (A6)."""

from pathlib import Path
import re
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from app import config, security
from app.ai.youtube import build_youtube_description
from app.database import (
    get_video_data_fields,
    get_video_description_metadata,
    get_video_transcript_edit_data,
    now_str,
    update_transcript_segment,
    update_transcript_segments,
)
from app.transcription.srt import export_srt_file, format_srt_content, format_txt_content, format_vtt_content
from app.transcription.subtitle_checks import analyze_subtitle_issues
from app.transcription.edits import (
    MAX_TEXT_LEN,
    clean_speaker,
    clean_text,
    compile_replace_pattern,
    edit_matches_segment,
    load_edits,
    load_edits_state,
    new_batch_id,
    save_edits,
    save_edits_state,
    segment_matches,
    suggest_glossary_terms,
)
from app.transcription.glossary import load_glossary
from app.voice_bank import list_known_voice_names as list_known_voice_names
from app.worker_control import RESTORE_RWLOCK, _ensure_not_busy, get_video_lock

router = APIRouter()

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._ -]+")
_SPEAKER_EDIT_KEYS = ("original_speaker", "speaker", "original_multi_speaker", "multi_speaker")


class TranscriptEditRequest(BaseModel):
    index: int
    start: float
    text: str = ""
    speaker: str | None = None


class TranscriptUndoRequest(BaseModel):
    index: int
    start: float


class TranscriptReplaceAllRequest(BaseModel):
    find: str
    replace: str = ""
    whole_word: bool = False
    case_sensitive: bool = False
    speaker: str | None = None
    overlap_only: bool = False


class TranscriptUndoBatchRequest(BaseModel):
    batch_id: str


def _is_overlap_segment(seg: dict[str, Any]) -> bool:
    speaker = str(seg.get("speaker") or "").strip().lower()
    return bool(seg.get("overlap") or seg.get("multi_speaker") or speaker in ("vários", "varios"))


def _segment_speaker_name(seg: dict[str, Any]) -> str:
    return str(seg.get("speaker") or "Discord")


def _glossary_suggestions_with_term(edits: dict[str, dict[str, Any]], preferred_term: str = "") -> list[str]:
    glossary = load_glossary()
    suggestions = suggest_glossary_terms(edits, glossary)
    term = clean_text(preferred_term)
    if len(term) >= 2:
        known = {g.lower() for g in glossary}
        existing_lower = {s.lower() for s in suggestions}
        if term.lower() not in known and term.lower() not in existing_lower:
            suggestions.insert(0, term)
    return suggestions


def _load_segment(video_id: int, index: int, start: float):
    video = get_video_transcript_edit_data(video_id)
    if not video or not video.get("has_data"):
        raise HTTPException(status_code=404, detail="Vídeo ou transcrição não encontrados")
    segments = video["data"].get("segments") or []
    if index < 0 or index >= len(segments) or not segment_matches(segments[index], start):
        raise HTTPException(
            status_code=409, detail="A legenda mudou desde que foi aberta. Recarregue o vídeo e tente de novo."
        )
    return video, segments


def _persist(
    video: dict[str, Any],
    segments: list,
    *,
    index: int | None = None,
    indices: list[int] | None = None,
    recompute_description: bool = True,
) -> str:
    """Regrava o .srt e atualiza apenas o segmento alterado no SQLite, invalidando `raw_transcript_prompt`."""
    ai_data = video["data"]
    mkv_path = security.resolve_contained_path(video.get("file_path"), config.OBS_RECORDINGS_DIR)
    if mkv_path is None:
        raise HTTPException(status_code=400, detail="Caminho do vídeo fora da pasta de gravações permitida.")
    srt_candidate = Path(video["srt_path"]) if video.get("srt_path") else mkv_path.with_suffix(".srt")
    srt_path = security.resolve_contained_path(srt_candidate, config.OBS_RECORDINGS_DIR)
    if srt_path is None:
        raise HTTPException(status_code=400, detail="Caminho da legenda fora da pasta de gravações permitida.")
    export_srt_file(segments, srt_path)

    existing_desc = ai_data.get("youtube_description")
    has_existing_desc = isinstance(existing_desc, str) and bool(existing_desc.strip())
    desc_to_save: str | None = None
    if recompute_description or not has_existing_desc:
        desc_source: dict[str, Any] = dict(ai_data)
        extra_meta = get_video_description_metadata(video["id"])
        if extra_meta:
            desc_source.update(extra_meta)
        desc_source["segments"] = segments
        if not desc_source.get("main_game") and video.get("game_name"):
            desc_source["main_game"] = video["game_name"]
        yt_desc = build_youtube_description(desc_source)
        ai_data["youtube_description"] = yt_desc
        desc_to_save = yt_desc
    else:
        yt_desc = str(existing_desc)

    if index is not None:
        update_transcript_segment(
            video["id"],
            index,
            segments[index],
            youtube_description=desc_to_save,
            srt_path=str(srt_path),
        )
    elif indices:
        update_transcript_segments(
            video["id"],
            {i: segments[i] for i in indices},
            youtube_description=desc_to_save,
            srt_path=str(srt_path),
        )
    return yt_desc


def _response(edits: dict, text: str, speaker: str, youtube_description: str) -> dict[str, Any]:
    return {
        "success": True,
        "text": text,
        "speaker": speaker,
        "edits": edits,
        "youtube_description": youtube_description,
        "glossary_suggestions": suggest_glossary_terms(edits, load_glossary()),
    }


def _build_download_headers(video: dict[str, Any], video_id: int, ext: str) -> dict[str, str]:
    raw_name = str(video.get("filename") or "").strip()
    stem = Path(raw_name).stem if raw_name else f"legenda-{video_id}"
    utf8_name = f"{stem}.{ext}".replace('"', "").replace("\r", "").replace("\n", "")
    ascii_stem = _SAFE_FILENAME_RE.sub("_", stem).strip(" ._") or f"legenda-{video_id}"
    ascii_name = f"{ascii_stem}.{ext}"
    return {
        "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(utf8_name)}",
    }


def _resolve_existing_srt_path(video: dict[str, Any]) -> Path | None:
    srt_candidate: Path | None = None
    if video.get("srt_path"):
        srt_candidate = Path(video["srt_path"])
    elif video.get("file_path"):
        mkv_path = security.resolve_contained_path(video.get("file_path"), config.OBS_RECORDINGS_DIR)
        if mkv_path is not None:
            srt_candidate = mkv_path.with_suffix(".srt")
    if srt_candidate is None:
        return None
    return security.resolve_contained_path(srt_candidate, config.OBS_RECORDINGS_DIR)


@router.get("/api/video/{video_id}/transcript/issues")
def get_transcript_issues(video_id: int):
    video = get_video_data_fields(video_id, ("segments",))
    if not video or not video.get("has_data"):
        raise HTTPException(status_code=404, detail="Vídeo ou transcrição não encontrados.")
    segments = video["data"].get("segments") or []
    return analyze_subtitle_issues(segments)


@router.get("/api/video/{video_id}/transcript/download")
def download_transcript(
    video_id: int,
    format: str = "srt",
    include_speakers: bool = True,
    include_timestamps: bool = True,
):
    fmt = (format or "srt").strip().lower()
    if fmt not in ("srt", "vtt", "txt"):
        raise HTTPException(status_code=400, detail="Formato inválido. Use 'srt', 'vtt' ou 'txt'.")

    if fmt == "srt" and include_speakers:
        video = get_video_data_fields(video_id, ())
        if not video or not video.get("has_data"):
            raise HTTPException(status_code=404, detail="Vídeo ou transcrição não encontrados.")
        srt_path = _resolve_existing_srt_path(video)
        if srt_path is not None and srt_path.is_file():
            try:
                raw_bytes = srt_path.read_bytes()
            except OSError:
                raw_bytes = b""
            if raw_bytes.strip():
                headers = _build_download_headers(video, video_id, "srt")
                return Response(
                    content=raw_bytes,
                    media_type="application/x-subrip; charset=utf-8",
                    headers=headers,
                )

    video = get_video_data_fields(video_id, ("segments",))
    if not video or not video.get("has_data"):
        raise HTTPException(status_code=404, detail="Vídeo ou transcrição não encontrados.")
    segments = video["data"].get("segments") or []
    if not segments:
        raise HTTPException(status_code=404, detail="Este vídeo ainda não tem falas transcritas.")

    if fmt == "srt":
        content = (
            format_srt_content(segments) if include_speakers else format_srt_content(segments, include_speakers=False)
        )
        media_type = "application/x-subrip; charset=utf-8"
    elif fmt == "vtt":
        content = format_vtt_content(segments, include_speakers=include_speakers)
        media_type = "text/vtt; charset=utf-8"
    else:
        content = format_txt_content(
            segments,
            include_speakers=include_speakers,
            include_timestamps=include_timestamps,
        )
        media_type = "text/plain; charset=utf-8"

    headers = _build_download_headers(video, video_id, fmt)
    return Response(content=content.encode("utf-8"), media_type=media_type, headers=headers)


@router.post("/api/video/{video_id}/transcript/edit")
def edit_transcript_segment(video_id: int, req: TranscriptEditRequest):
    _ensure_not_busy(video_id, "editar a legenda deste vídeo")
    text = clean_text(req.text)
    if not text:
        raise HTTPException(status_code=400, detail="O texto da fala não pode ficar vazio.")
    requested_speaker = clean_speaker(req.speaker) if req.speaker is not None else None
    if req.speaker is not None and not requested_speaker:
        raise HTTPException(status_code=400, detail="O nome do locutor não pode ficar vazio.")

    with RESTORE_RWLOCK.read_lock(), get_video_lock(video_id):
        _ensure_not_busy(video_id, "editar a legenda deste vídeo")
        video, segments = _load_segment(video_id, req.index, req.start)
        seg = segments[req.index]
        edits = load_edits(video_id)
        key = str(req.index)
        existing = edits.get(key)
        matches_existing = edit_matches_segment(existing, seg)
        current_speaker = clean_speaker(seg.get("speaker")) or "Amigo"
        new_speaker = requested_speaker if requested_speaker is not None else current_speaker

        original_text = (
            existing["original"]
            if matches_existing and isinstance(existing, dict) and "original" in existing
            else str(seg.get("text", "")).strip()
        )
        original_speaker = (
            existing["original_speaker"]
            if matches_existing and isinstance(existing, dict) and "original_speaker" in existing
            else current_speaker
        )
        had_multi_speaker = (
            bool(existing["original_multi_speaker"])
            if matches_existing and isinstance(existing, dict) and "original_multi_speaker" in existing
            else bool(seg.get("multi_speaker"))
        )

        speaker_changed = new_speaker != original_speaker
        text_changed = text != original_text

        if not text_changed and not speaker_changed:
            if matches_existing:
                edits.pop(key, None)
            if "original_multi_speaker" in (existing or {}):
                seg["multi_speaker"] = had_multi_speaker
        else:
            entry: dict[str, Any] = {
                "start": seg.get("start", 0.0),
                "original": original_text,
                "text": text,
                "edited_at": now_str(),
            }
            if speaker_changed or (matches_existing and isinstance(existing, dict) and "original_speaker" in existing):
                entry["original_speaker"] = original_speaker
                entry["speaker"] = new_speaker
            if had_multi_speaker and new_speaker.lower() not in ("vários", "varios"):
                entry["original_multi_speaker"] = True
                entry["multi_speaker"] = False
                seg["multi_speaker"] = False
            elif had_multi_speaker and new_speaker.lower() in ("vários", "varios"):
                seg["multi_speaker"] = True
            edits[key] = entry

        speaker_updated = requested_speaker is not None and new_speaker != current_speaker
        seg["text"] = text
        if requested_speaker is not None:
            seg["speaker"] = new_speaker
        yt_desc = _persist(video, segments, index=req.index, recompute_description=speaker_updated)
        save_edits(video_id, edits)
    return _response(edits, text, str(seg.get("speaker", "") or ""), yt_desc)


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
        previous_speaker = str(seg.get("speaker", "") or "")
        restored_text = edit.get("original", str(seg.get("text", "")))
        seg["text"] = restored_text
        if "original_speaker" in edit:
            seg["speaker"] = edit["original_speaker"]
        if "original_multi_speaker" in edit:
            seg["multi_speaker"] = bool(edit["original_multi_speaker"])
        restored_speaker = str(seg.get("speaker", "") or "")
        speaker_updated = restored_speaker != previous_speaker
        yt_desc = _persist(video, segments, index=req.index, recompute_description=speaker_updated)
        save_edits(video_id, edits)
    return _response(edits, restored_text, restored_speaker, yt_desc)


@router.post("/api/video/{video_id}/transcript/replace-all")
def replace_all_transcript(video_id: int, req: TranscriptReplaceAllRequest):
    _ensure_not_busy(video_id, "substituir termos na legenda deste vídeo")
    find_text = str(req.find or "").strip()
    if not find_text:
        raise HTTPException(status_code=400, detail="Informe o termo que deseja localizar.")
    if len(find_text) > MAX_TEXT_LEN:
        raise HTTPException(
            status_code=400, detail=f"O termo para localizar excede o limite de {MAX_TEXT_LEN} caracteres."
        )
    replace_raw = str(req.replace or "")
    if len(replace_raw) > MAX_TEXT_LEN:
        raise HTTPException(status_code=400, detail=f"O texto substituto excede o limite de {MAX_TEXT_LEN} caracteres.")

    speaker_filter = str(req.speaker or "").strip()
    overlap_only = bool(req.overlap_only)
    pattern = compile_replace_pattern(
        find_text,
        whole_word=bool(req.whole_word),
        case_sensitive=bool(req.case_sensitive),
    )

    with RESTORE_RWLOCK.read_lock(), get_video_lock(video_id):
        _ensure_not_busy(video_id, "substituir termos na legenda deste vídeo")
        video = get_video_transcript_edit_data(video_id)
        if not video or not video.get("has_data"):
            raise HTTPException(status_code=404, detail="Vídeo ou transcrição não encontrados.")
        segments = video["data"].get("segments") or []
        edits, batches = load_edits_state(video_id)

        planned: list[tuple[int, dict[str, Any], str, str, int]] = []
        total_occurrences = 0
        for idx, seg in enumerate(segments):
            if speaker_filter and _segment_speaker_name(seg) != speaker_filter:
                continue
            if overlap_only and not _is_overlap_segment(seg):
                continue
            current_text = str(seg.get("text", ""))
            replaced_text, count = pattern.subn(lambda _m: replace_raw, current_text)
            if count <= 0:
                continue
            cleaned_new = clean_text(replaced_text)
            if not cleaned_new:
                raise HTTPException(
                    status_code=400,
                    detail="A substituição deixaria pelo menos uma fala vazia. Informe um texto substituto ou ajuste o filtro.",
                )
            if cleaned_new == current_text:
                continue
            planned.append((idx, seg, current_text, cleaned_new, count))
            total_occurrences += count

        if not planned:
            return {
                "success": True,
                "batch_id": None,
                "replaced_segments": 0,
                "replaced_occurrences": 0,
                "updated_segments": [],
                "edits": edits,
                "youtube_description": str(video["data"].get("youtube_description", "") or ""),
                "glossary_suggestions": suggest_glossary_terms(edits, load_glossary()),
            }

        batch_id = new_batch_id()
        edited_at = now_str()
        batch_entries: list[dict[str, Any]] = []
        updated_segments: list[dict[str, Any]] = []

        for idx, seg, prev_text, new_text, _count in planned:
            key = str(idx)
            existing = edits.get(key)
            matches_existing = edit_matches_segment(existing, seg)
            previous_edit = dict(existing) if matches_existing and isinstance(existing, dict) else None
            original_text = (
                str(existing["original"])
                if matches_existing and isinstance(existing, dict) and "original" in existing
                else prev_text.strip()
            )
            has_speaker_edit = bool(
                matches_existing
                and isinstance(existing, dict)
                and ("original_speaker" in existing or "original_multi_speaker" in existing)
            )

            batch_entries.append(
                {
                    "key": key,
                    "index": idx,
                    "start": seg.get("start", 0.0),
                    "previous_text": prev_text,
                    "previous_edit": previous_edit,
                }
            )

            if new_text == original_text and not has_speaker_edit:
                if matches_existing:
                    edits.pop(key, None)
            else:
                entry: dict[str, Any] = {
                    "start": seg.get("start", 0.0),
                    "original": original_text,
                    "text": new_text,
                    "edited_at": edited_at,
                    "batch_id": batch_id,
                }
                if previous_edit:
                    for extra_key in _SPEAKER_EDIT_KEYS:
                        if extra_key in previous_edit:
                            entry[extra_key] = previous_edit[extra_key]
                edits[key] = entry

            seg["text"] = new_text
            updated_segments.append({"index": idx, "text": new_text})

        batches[batch_id] = {
            "created_at": edited_at,
            "find": find_text,
            "replace": replace_raw,
            "entries": batch_entries,
        }

        yt_desc = _persist(video, segments, indices=[idx for idx, *_ in planned])
        save_edits_state(video_id, edits, batches)
        suggestions = _glossary_suggestions_with_term(edits, replace_raw)

    return {
        "success": True,
        "batch_id": batch_id,
        "replaced_segments": len(updated_segments),
        "replaced_occurrences": total_occurrences,
        "updated_segments": updated_segments,
        "edits": edits,
        "youtube_description": yt_desc,
        "glossary_suggestions": suggestions,
    }


@router.post("/api/video/{video_id}/transcript/undo-batch")
def undo_transcript_batch(video_id: int, req: TranscriptUndoBatchRequest):
    _ensure_not_busy(video_id, "desfazer a substituição em lote deste vídeo")
    batch_id = str(req.batch_id or "").strip()
    if not batch_id:
        raise HTTPException(status_code=400, detail="Informe o identificador do lote para desfazer.")

    with RESTORE_RWLOCK.read_lock(), get_video_lock(video_id):
        _ensure_not_busy(video_id, "desfazer a substituição em lote deste vídeo")
        video = get_video_transcript_edit_data(video_id)
        if not video or not video.get("has_data"):
            raise HTTPException(status_code=404, detail="Vídeo ou transcrição não encontrados.")
        segments = video["data"].get("segments") or []
        edits, batches = load_edits_state(video_id)
        batch = batches.get(batch_id)
        if not isinstance(batch, dict) or not isinstance(batch.get("entries"), list) or not batch["entries"]:
            raise HTTPException(
                status_code=404,
                detail="Este lote de substituição não foi encontrado ou já foi desfeito.",
            )

        restored_segments: list[dict[str, Any]] = []
        for item in batch["entries"]:
            if not isinstance(item, dict):
                continue
            try:
                idx = int(item.get("index", -1))
                start = float(item.get("start", -1.0))
            except (TypeError, ValueError):
                continue
            if idx < 0 or idx >= len(segments) or not segment_matches(segments[idx], start):
                continue
            prev_text = str(item.get("previous_text", ""))
            segments[idx]["text"] = prev_text
            key = str(idx)
            current_edit = edits.get(key)
            speaker_fields: dict[str, Any] = {}
            if edit_matches_segment(current_edit, segments[idx]) and isinstance(current_edit, dict):
                for extra_key in _SPEAKER_EDIT_KEYS:
                    if extra_key in current_edit:
                        speaker_fields[extra_key] = current_edit[extra_key]

            prev_edit = item.get("previous_edit")
            if isinstance(prev_edit, dict):
                restored_edit = dict(prev_edit)
                for extra_key in _SPEAKER_EDIT_KEYS:
                    restored_edit.pop(extra_key, None)
                restored_edit.update(speaker_fields)
                if (
                    not speaker_fields
                    and str(restored_edit.get("text", "")).strip() == str(restored_edit.get("original", "")).strip()
                ):
                    edits.pop(key, None)
                else:
                    edits[key] = restored_edit
            elif speaker_fields:
                edits[key] = {
                    "start": segments[idx].get("start", start),
                    "original": prev_text.strip(),
                    "text": prev_text,
                    "edited_at": now_str(),
                    **speaker_fields,
                }
            else:
                edits.pop(key, None)
            restored_segments.append({"index": idx, "text": prev_text})

        if not restored_segments:
            raise HTTPException(
                status_code=409,
                detail="A legenda mudou desde a substituição em lote. Recarregue o vídeo e tente de novo.",
            )

        batches.pop(batch_id, None)
        yt_desc = _persist(video, segments, indices=[item["index"] for item in restored_segments])
        save_edits_state(video_id, edits, batches)

    return {
        "success": True,
        "batch_id": batch_id,
        "restored_segments": len(restored_segments),
        "updated_segments": restored_segments,
        "edits": edits,
        "youtube_description": yt_desc,
        "glossary_suggestions": suggest_glossary_terms(edits, load_glossary()),
    }
