"""Rotas da tela "Configurações avançadas" (edição do .env pelo painel, item D2)."""

import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app import api_errors, env_settings, first_run, security, updater
from app.config import (
    OBS_RECORDINGS_DIR,
    CLIPS_DIR,
    VOICE_BANK_DIR,
    MODELS_DIR,
    TEMP_DIR,
    SERVER_HOST,
)

router = APIRouter()


class EnvSettingsModel(BaseModel):
    values: dict[str, Any] = {}
    create_missing_folders: bool = False


def _effective_folders() -> dict[str, str]:
    return {
        "BANIDO_OBS_DIR": str(OBS_RECORDINGS_DIR),
        "BANIDO_CLIPS_DIR": str(CLIPS_DIR),
        "BANIDO_VOICE_BANK_DIR": str(VOICE_BANK_DIR),
        "BANIDO_MODELS_DIR": str(MODELS_DIR),
        "BANIDO_TEMP_DIR": str(TEMP_DIR),
    }


def _can_pick_folder() -> bool:
    return os.name == "nt" and not security.is_network_mode(SERVER_HOST)


@router.get("/api/env-settings")
def get_env_settings():
    data = env_settings.describe(_effective_folders())
    data["can_pick_folder"] = _can_pick_folder()
    data["restart_supported"] = updater.launched_by_launcher()
    return data


@router.post("/api/env-settings/pick-folder")
def env_settings_pick_folder(title: str = "Escolha a pasta"):
    """Abre a janela de pastas do Windows no computador onde o servidor roda (uso local)."""
    if not _can_pick_folder():
        raise HTTPException(
            status_code=400, detail="Escolher pasta por janela só funciona no Windows, no próprio computador."
        )
    try:
        folder = first_run.pick_folder_windows(title[:80])
    except first_run.FolderPickerBusyError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        raise api_errors.api_error(
            500,
            e,
            fallback_code="seletor_pastas",
            log_label="env_settings_pick_folder",
        )
    return {"folder": folder}


@router.post("/api/env-settings")
def save_env_settings(req: EnvSettingsModel):
    clean, errors = env_settings.validate(req.values, create_missing_folders=req.create_missing_folders)
    if errors:
        content: dict[str, Any] = {"detail": " ".join(errors.values()), "errors": errors}
        if not req.create_missing_folders:
            missing_keys = [k for k, msg in errors.items() if first_run.is_missing_folder_error(msg)]
            if missing_keys and len(missing_keys) == len(errors):
                content["can_create_missing_folders"] = True
                content["missing_folders"] = [
                    str(Path(str(req.values.get(k, "")).strip().strip('"').strip("'")).expanduser())
                    for k in missing_keys
                ]
        return JSONResponse(status_code=400, content=content)
    baseline = env_settings.describe(_effective_folders())["values"]
    changes = env_settings.changed_only(clean, baseline)
    if changes:
        try:
            first_run.upsert_env(changes)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise api_errors.api_error(
                500,
                e,
                fallback_code="falha_gravacao_arquivo",
                log_label="save_env_settings",
            )
    return {
        "success": True,
        "changed": sorted(changes),
        "restart_needed": bool(changes),
        "restart_supported": updater.launched_by_launcher(),
    }
