"""Rotas do fluxo manual com o Claude Web (prompt e importação da resposta)."""

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app import api_errors, friendly_errors

from app.database import (
    get_video_by_id,
    get_video_data_fields,
    get_video_validation_metadata,
    save_video_result,
    update_raw_transcript_prompt,
    update_video_info,
)
from app.ai.prompt import format_transcript_for_ai, generate_claude_web_prompt
from app.ai.parsing import parse_claude_web_response
from app.ai.youtube import ALLOWED_AI_KEYS, apply_youtube_overrides, build_youtube_description
from app.thumbnails import sanitize_thumbnails
from app.voice_bank import list_known_voice_names
from app.worker_control import (
    _ensure_not_busy,
)

router = APIRouter()


def _get_or_rebuild_raw_transcript_prompt(video_id: int) -> str:
    """Lê `raw_transcript_prompt` via projeção leve e reconstrói sob demanda quando ausente ou vazio."""
    video = get_video_data_fields(video_id, ("raw_transcript_prompt",))
    if not video or not video.get("has_data"):
        raise HTTPException(status_code=404, detail="Dados de transcrição não encontrados")
    raw_prompt = video["data"].get("raw_transcript_prompt")
    if isinstance(raw_prompt, str) and raw_prompt.strip():
        return raw_prompt

    full_video = get_video_by_id(video_id)
    if not full_video or not full_video.get("data"):
        raise HTTPException(status_code=404, detail="Dados de transcrição não encontrados")
    ai_data = full_video["data"]
    segments = ai_data.get("segments") or []
    if not segments:
        return str(raw_prompt or "")

    rebuilt = format_transcript_for_ai(
        segments,
        ai_data.get("hype_scores", []),
        manual_game=ai_data.get("main_game", full_video.get("game_name", "")),
        known_friends=list_known_voice_names(exclude_host=False),
        extra_context=full_video.get("session_context", ""),
    )
    if rebuilt:
        update_raw_transcript_prompt(video_id, rebuilt)
    return rebuilt


@router.get("/api/ai/estimate/{video_id}")
def estimate_ai_tokens(video_id: int, engine: str = "gemini", model: str = ""):
    """Estimativa (aproximada) de tokens do envio à IA, antes de enviar (B10)."""
    from app.ai.tokens import estimate_request
    from app.config import DATABASE_DIR

    transcript = _get_or_rebuild_raw_transcript_prompt(video_id)
    mosaics = list((DATABASE_DIR / "mosaics").glob(f"{video_id}_mosaic*.jpg"))
    return estimate_request(transcript, engine, model, mosaic_count=len(mosaics))


def _load_validation_ai_data(video_id: int) -> dict[str, Any]:
    from pathlib import Path
    from app.ai.validator import probe_video_format

    video = get_video_validation_metadata(video_id)
    if not video or not video.get("has_data"):
        raise HTTPException(status_code=404, detail="Dados de transcrição não encontrados")
    ai_data = video["data"]
    if not ai_data.get("video_info") and video.get("file_path"):
        probed = probe_video_format(Path(video["file_path"]))
        ai_data["video_info"] = probed
        if probed and video.get("has_video_data"):
            update_video_info(video_id, probed)
    apply_youtube_overrides(ai_data)
    return ai_data


@router.get("/api/validate-metadata/{video_id}")
def validate_metadata(video_id: int, title: str = ""):
    """Avisos sobre título, descrição, tags e capítulos antes de publicar (B4)."""
    from app.ai.validator import validate_youtube_metadata

    ai_data = _load_validation_ai_data(video_id)
    return validate_youtube_metadata(ai_data, title=title)


class ValidateMetadataRequest(BaseModel):
    title: str = ""
    description: str | None = None
    tags_csv: str | None = None
    chapters: list[dict[str, Any]] | None = None
    chapters_text: str | None = None


@router.post("/api/validate-metadata/{video_id}")
def validate_metadata_post(video_id: int, req: ValidateMetadataRequest):
    """Valida edições não salvas de título, descrição, tags e capítulos em tempo real."""
    from app.ai.validator import validate_youtube_metadata

    ai_data = _load_validation_ai_data(video_id)
    return validate_youtube_metadata(
        ai_data,
        title=req.title,
        description=req.description,
        tags_csv=req.tags_csv,
        chapters=req.chapters,
        chapters_text=req.chapters_text,
    )


class RegenerateTitleRequest(BaseModel):
    index: int
    mode: str = "other_tone"  # "shorter" ou "other_tone"
    engine: str = "gemini"
    model: str = ""


@router.post("/api/titles/regenerate/{video_id}")
def regenerate_video_title(video_id: int, req: RegenerateTitleRequest):
    """Refaz um título só ("Mais curto" ou "Outro tom") com uma chamada curta à IA (B9)."""
    from app.ai.titles import regenerate_title, make_generator
    from app.database import get_setting
    from app.model_catalog import DEFAULT_GOOGLE_MODEL, DEFAULT_NVIDIA_MODEL

    _ensure_not_busy(video_id, "refazer título deste vídeo")
    video = get_video_by_id(video_id)
    if not video or not video.get("data"):
        raise HTTPException(status_code=404, detail="Dados de transcrição não encontrados")
    ai_data = video["data"]

    if req.engine == "gemini":
        key = get_setting("google_api_key", "")
        model = req.model or get_setting("google_model", DEFAULT_GOOGLE_MODEL)
    elif req.engine == "nvidia":
        key = get_setting("nvidia_api_key", "")
        model = req.model or get_setting("nvidia_model", DEFAULT_NVIDIA_MODEL)
    else:
        raise HTTPException(
            status_code=400, detail="Para refazer um título, escolha Gemini ou NVIDIA (o Claude Web é manual)."
        )
    if not key:
        raise HTTPException(status_code=400, detail="Configure a chave da IA escolhida para refazer títulos.")

    generator = make_generator(req.engine, key, model)
    if generator is None:
        raise HTTPException(
            status_code=400, detail="Para refazer um título, escolha Gemini ou NVIDIA (o Claude Web é manual)."
        )

    try:
        new_title = regenerate_title(ai_data, req.index, req.mode, generator)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise api_errors.api_error(502, e, log_label="regenerate_video_title")

    _ensure_not_busy(video_id, "refazer título deste vídeo")
    ai_data["title_options"][req.index] = new_title
    save_video_result(
        video_id=video_id,
        game_name=ai_data.get("main_game", video.get("game_name", "")),
        duration=video.get("duration_sec", 0.0),
        mosaic_path=video.get("mosaic_path", ""),
        srt_path=video.get("srt_path", ""),
        ai_data=ai_data,
    )
    return {"success": True, "title": new_title, "title_options": ai_data["title_options"]}


@router.get("/api/mosaics/{video_id}")
def list_video_mosaics(video_id: int):
    """Mosaicos do vídeo (principal, por hora e de mudanças de cena), para anexar no Claude Web (B8)."""
    import re
    from app.config import DATABASE_DIR

    folder = DATABASE_DIR / "mosaics"
    files = []
    for path in sorted(folder.glob(f"{video_id}_mosaic*.jpg")):
        suffix = path.stem[len(f"{video_id}_mosaic") :]
        if not suffix:
            label = "Sessão inteira (16 cenas)"
        elif suffix == "_scenes":
            label = "Mudanças de cena"
        else:
            m = re.match(r"_h(\d+)$", suffix)
            label = f"Hora {int(m.group(1))}" if m else suffix.strip("_")
        files.append({"name": path.name, "url": f"/mosaics/{path.name}", "label": label})
    return {"files": files}


class ThumbnailRequest(BaseModel):
    engine: str = ""  # "gemini" ou "nvidia" para sugerir os textos; vazio = só os quadros
    model: str = ""


@router.get("/api/thumbnails/{video_id}")
def get_thumbnails(video_id: int):
    """Última sugestão de miniaturas salva para o vídeo (B6)."""
    video = get_video_data_fields(video_id, ("thumbnails",))
    if not video or not video.get("has_data"):
        raise HTTPException(status_code=404, detail="Dados de transcrição não encontrados")
    return sanitize_thumbnails(video["data"].get("thumbnails"))


@router.post("/api/thumbnails/{video_id}")
def suggest_thumbnails(video_id: int, req: ThumbnailRequest):
    """Escolhe 3 a 5 quadros nítidos nos picos de hype (1280x720) e sugere 2 textos curtos (B6)."""
    from pathlib import Path
    from app.config import DATABASE_DIR
    from app.database import get_setting
    from app.model_catalog import DEFAULT_GOOGLE_MODEL, DEFAULT_NVIDIA_MODEL
    from app.thumbnails import generate_thumbnails, suggest_thumbnail_texts
    from app.ai.titles import make_generator

    _ensure_not_busy(video_id, "gerar miniaturas neste vídeo")
    video = get_video_by_id(video_id)
    if not video or not video.get("data"):
        raise HTTPException(status_code=404, detail="Dados de transcrição não encontrados")
    if not video.get("file_path") or not Path(video["file_path"]).exists():
        raise HTTPException(status_code=404, detail="O arquivo de vídeo não foi encontrado no disco.")
    ai_data = video["data"]
    duration = float(video.get("duration_sec") or 0.0)

    frames = generate_thumbnails(Path(video["file_path"]), DATABASE_DIR / "mosaics", video_id, ai_data, duration)
    if not frames:
        raise HTTPException(status_code=500, detail="Não foi possível extrair quadros deste vídeo.")

    texts: list[str] = []
    note = ""
    note_error_info: dict[str, Any] | None = None
    if req.engine in ("gemini", "nvidia"):
        key = get_setting("google_api_key" if req.engine == "gemini" else "nvidia_api_key", "")
        model = req.model or get_setting(
            "google_model" if req.engine == "gemini" else "nvidia_model",
            DEFAULT_GOOGLE_MODEL if req.engine == "gemini" else DEFAULT_NVIDIA_MODEL,
        )
        if key:
            try:
                texts = suggest_thumbnail_texts(ai_data, make_generator(req.engine, key, model))
            except Exception as e:
                note_error_info = friendly_errors.explain(str(e))
                note = (
                    f"Quadros prontos, mas a IA não sugeriu textos. {note_error_info['what']} {note_error_info['todo']}"
                ).strip()
        else:
            note = "Quadros prontos. Configure a chave da IA para receber sugestões de texto."

    existing = sanitize_thumbnails(ai_data.get("thumbnails"))
    manual_frames = [f for f in existing["frames"] if f.get("source") == "manual"]
    combined_frames = [*frames, *manual_frames]
    ai_data["thumbnails"] = {"frames": combined_frames, "texts": texts}
    save_video_result(
        video_id=video_id,
        game_name=ai_data.get("main_game", video.get("game_name", "")),
        duration=duration,
        mosaic_path=video.get("mosaic_path", ""),
        srt_path=video.get("srt_path", ""),
        ai_data=ai_data,
    )
    return {"frames": combined_frames, "texts": texts, "note": note, "note_error_info": note_error_info}


class CaptureThumbnailRequest(BaseModel):
    time_sec: float


@router.post("/api/thumbnails/{video_id}/capture")
def capture_thumbnail(video_id: int, req: CaptureThumbnailRequest):
    """Captura o quadro exato pedido pelo usuário em 1280x720 sem apagar miniaturas existentes."""
    import math
    from pathlib import Path
    from app.config import DATABASE_DIR
    from app.thumbnails import capture_thumbnail_frame

    _ensure_not_busy(video_id, "capturar quadro deste vídeo")
    video = get_video_by_id(video_id)
    if not video or not video.get("data"):
        raise HTTPException(status_code=404, detail="Dados de transcrição não encontrados")
    if not video.get("file_path") or not Path(video["file_path"]).exists():
        raise HTTPException(status_code=404, detail="O arquivo de vídeo não foi encontrado no disco.")

    duration = float(video.get("duration_sec") or 0.0)
    if not math.isfinite(req.time_sec) or req.time_sec < 0 or (duration > 0 and req.time_sec > duration):
        raise HTTPException(status_code=400, detail="O instante informado está fora da duração do vídeo.")

    try:
        frame = capture_thumbnail_frame(Path(video["file_path"]), DATABASE_DIR / "mosaics", video_id, req.time_sec)
    except Exception as e:
        info = friendly_errors.explain(str(e))
        msg = f"{info['what']} {info['todo']}".strip()
        raise HTTPException(status_code=500, detail=msg)

    ai_data = video["data"]
    existing = sanitize_thumbnails(ai_data.get("thumbnails"))
    ai_data["thumbnails"] = {
        "frames": [*existing["frames"], frame],
        "texts": list(existing["texts"]),
    }
    save_video_result(
        video_id=video_id,
        game_name=ai_data.get("main_game", video.get("game_name", "")),
        duration=duration,
        mosaic_path=video.get("mosaic_path", ""),
        srt_path=video.get("srt_path", ""),
        ai_data=ai_data,
    )
    sanitized = sanitize_thumbnails(ai_data["thumbnails"])
    return {"frame": frame, "thumbnails": sanitized}


@router.get("/api/ollama/status")
def get_ollama_status():
    """O Ollama (IA local) está aberto e quais modelos já foram baixados (B11)."""
    from app.ai.ollama import ollama_status

    return ollama_status()


@router.get("/api/claude-prompt/{video_id}")
def get_claude_prompt(video_id: int):
    raw_prompt = _get_or_rebuild_raw_transcript_prompt(video_id)
    full_prompt = generate_claude_web_prompt(raw_prompt)
    return {"prompt": full_prompt}


class ClaudeImportRequest(BaseModel):
    claude_response: str


@router.post("/api/claude-import/{video_id}")
def import_claude_response(video_id: int, req: ClaudeImportRequest):
    _ensure_not_busy(video_id, "importar análise do Claude neste vídeo")
    video = get_video_by_id(video_id)
    if not video or not video.get("data"):
        raise HTTPException(status_code=404, detail="Vídeo não encontrado")

    try:
        parsed = parse_claude_web_response(req.claude_response, duration_sec=video.get("duration_sec"))
        safe_parsed = {k: parsed[k] for k in ALLOWED_AI_KEYS if k in parsed}
        ai_data = video["data"]
        ai_data.update(safe_parsed)
        ai_data["ai_warning"] = ""
        from app.ai.highlight_check import check_highlights
        from app.ai.ranking import rank_highlights

        check_highlights(ai_data, video.get("duration_sec"))
        rank_highlights(ai_data)
        ai_data["youtube_description"] = build_youtube_description(ai_data)

        save_video_result(
            video_id=video_id,
            game_name=ai_data.get("main_game", video.get("game_name", "")),
            duration=video.get("duration_sec", 0.0),
            mosaic_path=video.get("mosaic_path", ""),
            srt_path=video.get("srt_path", ""),
            ai_data=ai_data,
        )
        if "thumbnails" in ai_data:
            ai_data["thumbnails"] = sanitize_thumbnails(ai_data.get("thumbnails"))
        return {"success": True, "data": ai_data}
    except Exception as e:
        raise api_errors.api_error(
            400,
            e,
            context_hint="Erro ao interpretar resposta do Claude",
            fallback_code="erro_resposta_claude",
            log_label="import_claude_response",
        )
