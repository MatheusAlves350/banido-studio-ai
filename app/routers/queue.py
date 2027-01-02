"""Rotas da fila de vídeos e do processamento noturno (item E3)."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app import queue_manager
from app.database import get_setting

router = APIRouter()


class QueueAddRequest(BaseModel):
    video_ids: list[int]
    engine: str | None = "gemini"
    custom_model: str | None = ""
    normalize_audio: bool = False
    separate_tracks: bool | None = None
    start_time: str | None = None  # "23:00"; "" = começar agora; omitido/None = preservar se fila ativa
    after: str | None = None  # none | sleep | shutdown; omitido/None = preservar se fila ativa
    confirm_power: bool = False


class QueueMoveRequest(BaseModel):
    direction: str


class QueueSettingsRequest(BaseModel):
    start_time: str | None = None  # "23:00"; "" = começar agora; omitido/None = manter atual
    after: str | None = None  # none | sleep | shutdown; omitido/None = manter atual
    confirm_power: bool = False


@router.get("/api/queue")
def get_queue():
    return queue_manager.snapshot()


@router.post("/api/queue/add")
def add_queue(req: QueueAddRequest):
    res = queue_manager.add_to_queue(
        video_ids=req.video_ids,
        engine=req.engine or "gemini",
        model=req.custom_model or "",
        normalize_audio=req.normalize_audio,
        separate_tracks=req.separate_tracks,
        start_time=None if req.start_time is None else req.start_time.strip(),
        after=req.after,
        confirm_power=req.confirm_power,
    )
    persisted_start_at = get_setting(queue_manager.K_START_AT, "")
    if res["added"] and not persisted_start_at:
        queue_manager.tick()  # começa na hora, sem esperar o próximo ciclo do agendador
    return {**res, **queue_manager.snapshot()}


@router.post("/api/queue/remove/{item_id}")
def remove_queue_item(item_id: int):
    if not queue_manager.remove_item(item_id):
        raise HTTPException(status_code=404, detail="Esse item não está mais aguardando na fila.")
    return queue_manager.snapshot()


@router.post("/api/queue/move/{item_id}")
def move_queue_item(item_id: int, req: QueueMoveRequest):
    if not queue_manager.move_item(item_id, req.direction):
        raise HTTPException(status_code=404, detail="Esse item não está mais aguardando na fila.")
    return queue_manager.snapshot()


@router.post("/api/queue/pause")
def pause_queue():
    queue_manager.pause_queue()
    return queue_manager.snapshot()


@router.post("/api/queue/resume")
def resume_queue():
    queue_manager.resume_queue()
    start_at = queue_manager.settings_snapshot().get("start_at", "")
    if not queue_manager.has_future_start_at(start_at):
        queue_manager.tick()
    return queue_manager.snapshot()


@router.post("/api/queue/clear")
def clear_queue_finished():
    queue_manager.clear_finished()
    return queue_manager.snapshot()


@router.post("/api/queue/cancel")
def cancel_queue():
    """Tira da fila tudo que ainda não começou. O vídeo em andamento termina normalmente."""
    queue_manager.cancel_waiting()
    queue_manager.cancel_power()
    return queue_manager.snapshot()


@router.post("/api/queue/start-now")
def start_queue_now():
    queue_manager.start_now()
    queue_manager.tick()
    return queue_manager.snapshot()


@router.post("/api/queue/cancel-power")
def cancel_queue_power():
    queue_manager.cancel_power()
    return queue_manager.snapshot()


@router.post("/api/queue/settings")
def update_queue_settings(req: QueueSettingsRequest):
    cleaned_start = None if req.start_time is None else req.start_time.strip()
    queue_manager.update_schedule(
        start_time=cleaned_start,
        after=req.after,
        confirm_power=req.confirm_power,
    )
    if cleaned_start == "" and get_setting(queue_manager.K_PAUSED, "") != "1":
        queue_manager.tick()
    return queue_manager.snapshot()
