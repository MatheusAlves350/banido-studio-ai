"""Rotas dos avisos de fim de processamento (item E4): link do Discord e aviso de teste."""

from fastapi import APIRouter, Body, HTTPException
from pydantic import BaseModel

from app import notifications
from app.database import get_setting, save_setting
from app.worker_control import _mask_secret

router = APIRouter()

_INVALID_WEBHOOK_DETAIL = "Esse link não parece um webhook do Discord. Ele começa com https://discord.com/api/webhooks/"


class WebhookModel(BaseModel):
    url: str | None = ""
    clear: bool = False


class NotifyTestModel(BaseModel):
    url: str | None = None


def _state():
    raw = get_setting(notifications.WEBHOOK_SETTING, "")
    return {"has_discord_webhook": bool(raw), "discord_webhook_masked": _mask_secret(raw)}


@router.get("/api/notify")
def get_notify_settings():
    return _state()


@router.post("/api/notify/webhook")
def save_notify_webhook(req: WebhookModel):
    """Guarda (ou remove) o link do webhook do Discord. O link nunca volta inteiro: só mascarado."""
    if req.clear:
        save_setting(notifications.WEBHOOK_SETTING, "")
    else:
        url = (req.url or "").strip()
        if not url:
            raise HTTPException(status_code=400, detail="Cole o link do webhook do Discord.")
        if not notifications.is_valid_webhook(url):
            raise HTTPException(status_code=400, detail=_INVALID_WEBHOOK_DETAIL)
        save_setting(notifications.WEBHOOK_SETTING, url)
    return {"success": True, **_state()}


@router.post("/api/notify/test")
def notify_test(req: NotifyTestModel | None = Body(default=None)):
    """Manda um aviso de teste pelos canais ligados, para o usuário conferir se aparece."""
    typed_url = (req.url or "").strip() if req else ""
    if typed_url and not notifications.is_valid_webhook(typed_url):
        raise HTTPException(status_code=400, detail=_INVALID_WEBHOOK_DETAIL)
    title = "Banido Studio: aviso de teste"
    text = "Se você leu isto, os avisos de fim de processamento estão funcionando."
    win_result = notifications.send_windows_toast_result(title, text)
    win_status = win_result["status"]
    win_error = win_result.get("error", "")
    hook = typed_url or get_setting(notifications.WEBHOOK_SETTING, "")
    discord_ok = notifications.send_discord(hook, f"**{title}**\n{text}") if hook else False
    return {
        "success": True,
        "windows": win_status == "sent",
        "windows_status": win_status,
        "windows_error": win_error,
        "discord": discord_ok,
        "discord_configured": bool(hook),
        "discord_unsaved": bool(typed_url),
    }
