"""F4: rotas de backup e restauração do banco de vozes e do banco de dados."""

import asyncio
import os
import sqlite3
from datetime import datetime

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app import api_errors, backup, queue_manager, security, updater
from app.config import SERVER_HOST
from app.win_fs import safe_replace_windows
from app.worker_control import (
    ACTIVE_PROCESSES,
    AUDIO_NORM_CHECK_CACHE,
    PROCESS_LOCK,
    RESTORE_RWLOCK,
    reconcile_worker_processes,
)

router = APIRouter()

MAX_IMPORT_BYTES = 2 * 1024**3


class BackupName(BaseModel):
    name: str


class BackupFolder(BaseModel):
    folder: str = ""


def _run(fn, *args):
    try:
        return fn(*args)
    except backup.BackupError as e:
        if getattr(e, "error_info", None):
            raise api_errors.api_error(400, str(e), error_info=e.error_info, log_label="backup")
        raise HTTPException(status_code=400, detail=str(e))
    except PermissionError:
        raise HTTPException(
            status_code=409,
            detail="Não foi possível concluir a operação porque um arquivo está em uso ou sem permissão de escrita. Feche outros programas que estejam usando a pasta e tente novamente.",
        )
    except sqlite3.OperationalError:
        raise HTTPException(
            status_code=409,
            detail="O banco de dados está temporariamente ocupado ou bloqueado. Aguarde alguns instantes e tente novamente.",
        )
    except OSError:
        raise HTTPException(
            status_code=400,
            detail="Não foi possível acessar ou gravar os arquivos no disco. Verifique o espaço livre e as permissões da pasta.",
        )


def _can_pick_folder() -> bool:
    return os.name == "nt" and not security.is_network_mode(SERVER_HOST)


@router.get("/api/backup/status")
def backup_status():
    folder = backup.get_backup_dir()
    return {
        "folder": str(folder),
        "backups": backup.list_backups(folder),
        "auto_every_days": backup.AUTO_EVERY.days,
        "auto_keep": backup.AUTO_KEEP,
        "privacy_notice": backup.PRIVACY_NOTICE,
        "can_pick_folder": _can_pick_folder(),
        "restart_supported": updater.launched_by_launcher(),
    }


@router.post("/api/backup/create")
def backup_create():
    reconcile_worker_processes()
    path = _run(backup.create_backup)
    return {"success": True, "name": path.name, "size_mb": round(path.stat().st_size / (1024 * 1024), 2)}


@router.post("/api/backup/download")
def backup_download(req: BackupName):
    path = _run(backup.resolve_backup_file, req.name)
    return FileResponse(str(path), media_type="application/zip", filename=path.name)


@router.post("/api/backup/preview")
def backup_preview(req: BackupName):
    path = _run(backup.resolve_backup_file, req.name)
    return _run(backup.verify_backup, path)


@router.post("/api/backup/import")
async def backup_import(request: Request):
    """Recebe o .zip como corpo da requisição (sem multipart), confere e guarda na pasta de backups."""
    folder = await asyncio.to_thread(backup.get_backup_dir)
    final = folder / f"{backup.IMPORT_PREFIX}{datetime.now().strftime('%Y%m%d-%H%M%S')}.zip"
    tmp = final.with_suffix(".zip.parcial")
    total = 0
    try:
        fh = await asyncio.to_thread(open, tmp, "wb")
        try:
            async for chunk in request.stream():
                if not chunk:
                    continue
                total += len(chunk)
                if total > MAX_IMPORT_BYTES:
                    raise HTTPException(status_code=413, detail="Arquivo grande demais para importar (limite de 2 GB).")
                await asyncio.to_thread(fh.write, chunk)
        finally:
            await asyncio.to_thread(fh.close)
        if total == 0:
            raise HTTPException(status_code=400, detail="Nenhum arquivo recebido.")
        try:
            info = await asyncio.to_thread(backup.verify_backup, tmp)
        except backup.BackupError as e:
            raise HTTPException(status_code=400, detail=str(e))
        await asyncio.to_thread(safe_replace_windows, tmp, final)
    finally:
        await asyncio.to_thread(tmp.unlink, missing_ok=True)
    info["name"] = final.name
    return info


@router.post("/api/backup/restore")
def backup_restore(req: BackupName):
    with RESTORE_RWLOCK.write_lock(), queue_manager.pause_scheduler_for_maintenance(), PROCESS_LOCK:
        reconcile_worker_processes()
        if ACTIVE_PROCESSES:
            raise HTTPException(
                status_code=409, detail="Há um processamento em andamento. Aguarde ou cancele antes de restaurar."
            )
        path = _run(backup.resolve_backup_file, req.name)
        result = _run(backup.restore_backup, path)
        AUDIO_NORM_CHECK_CACHE.clear()
    result["success"] = True
    result["restart_supported"] = updater.launched_by_launcher()
    return result


@router.post("/api/backup/folder")
def backup_folder(req: BackupFolder):
    folder = _run(backup.set_backup_dir, req.folder)
    return {"success": True, "folder": str(folder), "backups": backup.list_backups(folder)}
