"""Rotas da API para modelos de descrição do YouTube com marcadores de posição."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.ai.youtube import (
    DESCRIPTION_PLACEHOLDER_META,
    MAX_DESCRIPTION_PROFILES,
    MAX_DESCRIPTION_TEMPLATE_CHARS,
    YT_MAX_DESC_CHARS,
    apply_youtube_overrides,
    build_sample_description_blocks,
    build_youtube_description,
    build_youtube_tags_csv,
    find_unknown_description_placeholders,
    normalize_youtube_chapters,
)
from app.database import get_video_by_id, update_video_youtube_overrides
from app.description_templates import (
    create_description_profile,
    delete_description_profile,
    get_description_profile,
    load_description_profiles,
    update_description_profile,
)
from app.worker_control import ACTIVE_PROCESSES, PROCESS_LOCK, reconcile_worker_processes

router = APIRouter()


class DescriptionTemplateCreateRequest(BaseModel):
    name: str
    body: str
    set_as_default: bool = False


class DescriptionTemplateUpdateRequest(BaseModel):
    name: str | None = None
    body: str | None = None
    set_as_default: bool | None = None


class ApplyDescriptionTemplateRequest(BaseModel):
    template_id: str | None = None


def _serialize_store(store: dict[str, Any]) -> dict[str, Any]:
    default_id = store["default_template_id"]
    profiles = [
        {
            "id": p["id"],
            "name": p["name"],
            "body": p["body"],
            "is_default": p["id"] == default_id,
        }
        for p in store["profiles"]
    ]
    return {
        "profiles": profiles,
        "default_template_id": default_id,
        "max_profiles": MAX_DESCRIPTION_PROFILES,
        "max_chars": MAX_DESCRIPTION_TEMPLATE_CHARS,
        "youtube_max_chars": YT_MAX_DESC_CHARS,
        "placeholders": list(DESCRIPTION_PLACEHOLDER_META),
        "sample_blocks": build_sample_description_blocks(),
    }


@router.get("/api/description-templates")
def list_description_templates():
    store = load_description_profiles(ensure_persisted=True)
    return _serialize_store(store)


@router.post("/api/description-templates")
def create_description_template(req: DescriptionTemplateCreateRequest):
    try:
        result = create_description_profile(req.name, req.body, set_as_default=req.set_as_default)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    payload = _serialize_store(result["store"])
    payload["profile"] = {
        **result["profile"],
        "is_default": result["profile"]["id"] == result["store"]["default_template_id"],
    }
    payload["unknown_placeholders"] = result["unknown_placeholders"]
    payload["warnings"] = result["warnings"]
    return payload


@router.put("/api/description-templates/{template_id}")
def edit_description_template(template_id: str, req: DescriptionTemplateUpdateRequest):
    try:
        result = update_description_profile(
            template_id,
            name=req.name,
            body=req.body,
            set_as_default=req.set_as_default,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    payload = _serialize_store(result["store"])
    payload["profile"] = {
        **result["profile"],
        "is_default": result["profile"]["id"] == result["store"]["default_template_id"],
    }
    payload["unknown_placeholders"] = result["unknown_placeholders"]
    payload["warnings"] = result["warnings"]
    return payload


@router.delete("/api/description-templates/{template_id}")
def remove_description_template(template_id: str):
    try:
        result = delete_description_profile(template_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return _serialize_store(result["store"])


@router.post("/api/video/{video_id}/apply-description-template")
def apply_description_template_to_video(video_id: int, req: ApplyDescriptionTemplateRequest):
    reconcile_worker_processes()
    with PROCESS_LOCK:
        if video_id in ACTIVE_PROCESSES:
            raise HTTPException(
                status_code=409,
                detail="Este vídeo está em processamento. Aguarde terminar antes de aplicar um modelo de descrição.",
            )

    video = get_video_by_id(video_id, include_data=True)
    if not video or not video.get("data"):
        raise HTTPException(status_code=404, detail="Vídeo ou dados de metadados não encontrados.")

    profile = get_description_profile(req.template_id)
    if not profile:
        raise HTTPException(status_code=404, detail="Modelo de descrição não encontrado.")

    data = dict(video["data"])
    existing_overrides = data.get("youtube_overrides")
    overrides: dict[str, Any] = dict(existing_overrides) if isinstance(existing_overrides, dict) else {}

    # Preparar cópia dos dados com capítulos/tags sobrescritos (se houver) para renderizar o modelo
    render_source = dict(data)
    if isinstance(overrides.get("chapters"), list) and overrides["chapters"]:
        render_source["chapters"] = normalize_youtube_chapters(
            overrides["chapters"], duration_sec=video.get("duration_sec")
        )
    elif isinstance(render_source.get("chapters"), list) and render_source["chapters"]:
        render_source["chapters"] = normalize_youtube_chapters(
            render_source["chapters"], duration_sec=video.get("duration_sec")
        )
    if isinstance(overrides.get("youtube_tags_csv"), str):
        render_source["youtube_tags_csv"] = overrides["youtube_tags_csv"]
    else:
        render_source["youtube_tags_csv"] = build_youtube_tags_csv(render_source)

    rendered_desc = build_youtube_description(
        render_source,
        max_chars=YT_MAX_DESC_CHARS,
        template_body=profile["body"],
    )

    overrides["youtube_description"] = rendered_desc
    if not update_video_youtube_overrides(video_id, overrides):
        raise HTTPException(status_code=500, detail="Não foi possível salvar a descrição aplicada no banco de dados.")

    data["youtube_overrides"] = overrides
    data["youtube_description"] = rendered_desc
    active = apply_youtube_overrides(data)
    unknown = find_unknown_description_placeholders(profile["body"])

    return {
        "success": True,
        "template_id": profile["id"],
        "template_name": profile["name"],
        "youtube_description": rendered_desc,
        "youtube_overrides_active": active,
        "unknown_placeholders": unknown,
    }
