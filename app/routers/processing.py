"""Rotas que iniciam, retomam e cancelam o processamento (worker), normalização de áudio, reset e histórico."""

from fastapi import APIRouter
import sys
from pathlib import Path
from fastapi import HTTPException
from pydantic import BaseModel

from app import api_errors, updater
from app.config import OBS_RECORDINGS_DIR, TEMP_DIR, LOGS_DIR, VENV_PYTHON
from app.database import (
    sync_obs_videos,
    get_all_videos,
    get_video_by_id,
    reset_video_status,
    has_video_data,
    create_job_record,
    set_job_pid,
    finish_job_record,
    get_job_history,
    get_job_by_id,
    get_latest_job_for_video,
    now_str,
)
from app.friendly_errors import friendly_text
from app.worker_control import (
    ACTIVE_PROCESSES,
    AUDIO_NORM_CHECK_CACHE,
    PROCESS_LOCK,
    _cleanup_boot_log,
    _cleanup_orphan_audio_norm_temps,
    _ensure_not_busy,
    _spawn_worker,
    _unpack_spawn_result,
    kill_process_tree,
    launch_worker_subprocess,
    read_log_tail,
    reconcile_worker_processes,
)

router = APIRouter()


class ProcessRequest(BaseModel):
    manual_game: str | None = ""
    extra_context: str | None = ""
    engine: str | None = "gemini"
    custom_model: str | None = ""
    normalize_audio: bool = False
    separate_tracks: bool | None = None


@router.post("/api/process/{video_id}")
def process_video(video_id: int, req: ProcessRequest):
    return launch_worker_subprocess(
        video_id=video_id,
        mode="full",
        manual_game=req.manual_game or "",
        engine=req.engine or "gemini",
        custom_model=req.custom_model or "",
        extra_context=req.extra_context or "",
        normalize_audio=bool(req.normalize_audio),
        separate_tracks=req.separate_tracks,
    )


@router.post("/api/process/{video_id}/resume-override")
def resume_paused_process(video_id: int):
    """Cria flag para retomar imediatamente um processamento pausado por gravação/jogo ativo."""
    work_dir = TEMP_DIR / f"video_{video_id}_work"
    work_dir.mkdir(parents=True, exist_ok=True)
    flag_path = work_dir / "force_resume.flag"
    flag_path.write_text("1", encoding="utf-8")
    return {"success": True, "message": "Retomada solicitada — o processamento continuará em instantes."}


@router.post("/api/reanalyze-ai/{video_id}")
def reanalyze_video_ai(video_id: int, req: ProcessRequest):
    return launch_worker_subprocess(
        video_id=video_id,
        mode="ai_only",
        manual_game=req.manual_game or "",
        engine=req.engine or "gemini",
        custom_model=req.custom_model or "",
        extra_context=req.extra_context or "",
    )


@router.post("/api/normalize-audio/{video_id}")
def normalize_video_audio(video_id: int):
    reconcile_worker_processes()
    if 0 in ACTIVE_PROCESSES:
        raise HTTPException(
            status_code=409,
            detail="Já existe uma normalização de áudio em lote em execução. Aguarde ou cancele o lote antes.",
        )
    return launch_worker_subprocess(
        video_id=video_id, mode="normalize_audio", manual_game="", engine="ffmpeg", custom_model="youtube_gold_v1"
    )


@router.post("/api/audio/remove-backup/{video_id}")
def remove_video_audio_backup(video_id: int):
    """Remove a faixa extra de backup do mix original (BANIDO_ORIGINAL_MIX=1) via stream copy lossless."""
    from app.lossless_media import remove_original_mix_backup

    _ensure_not_busy(video_id, "remover o backup de áudio deste vídeo")
    video = get_video_by_id(video_id, include_data=False)
    if not video:
        raise HTTPException(status_code=404, detail="Vídeo não encontrado")

    mkv_path = Path(video["file_path"])
    res = remove_original_mix_backup(mkv_path)
    if not res.get("success"):
        raise api_errors.api_error(
            500,
            res.get("error") or "Erro ao remover faixa de backup",
            fallback_code="falha_ffmpeg",
            error_info=res.get("error_info"),
            log_label="remove_video_audio_backup",
        )
    AUDIO_NORM_CHECK_CACHE.pop(video_id, None)
    return res


@router.post("/api/normalize-audio-batch")
def normalize_all_videos_audio():
    with PROCESS_LOCK:  # confere e registra o lote sem que outro início entre no meio (#130)
        return _start_normalize_batch_locked()


def _start_normalize_batch_locked():
    reconcile_worker_processes()
    if updater.is_update_in_progress():
        raise HTTPException(
            status_code=409,
            detail="Há uma atualização em andamento. Aguarde a atualização terminar antes de iniciar a normalização em lote.",
        )
    if 0 in ACTIVE_PROCESSES:
        existing = ACTIVE_PROCESSES[0]
        return {
            "already_running": True,
            "job_id": existing["job_id"],
            "pid": existing["proc"].pid,
            "message": f"A normalização em lote já está em andamento (Job #{existing['job_id']}, PID {existing['proc'].pid}).",
        }
    if ACTIVE_PROCESSES:
        raise HTTPException(
            status_code=409,
            detail="Há outro processamento de vídeo em andamento. Aguarde concluir antes de iniciar o lote de áudio.",
        )

    AUDIO_NORM_CHECK_CACHE.clear()
    sync_obs_videos(OBS_RECORDINGS_DIR)
    job_info = create_job_record(
        video_id=0,
        filename="LOTE COMPLETO — Normalização YouTube Gold (OBS)",
        engine="ffmpeg",
        model="youtube_gold_v1",
        manual_game="",
    )
    job_id = job_info["job_id"]

    python_exe = str(VENV_PYTHON) if VENV_PYTHON.exists() else sys.executable
    cmd = [
        python_exe,
        "-u",
        "-m",
        "app.worker",
        "--job-id",
        str(job_id),
        "--video-id",
        "0",
        "--mode",
        "normalize_batch",
        "--engine",
        "ffmpeg",
        "--model",
        "youtube_gold_v1",
    ]
    boot_log = LOGS_DIR / f"job_{job_id}_boot.log"
    try:
        proc, boot_fh, job_obj = _unpack_spawn_result(_spawn_worker(cmd, boot_log))
    except Exception as spawn_err:
        try:
            boot_log.unlink(missing_ok=True)
        except Exception:
            pass
        finish_job_record(
            job_id,
            status="error",
            last_step="Falha ao iniciar lote de normalização",
            error_detail=f"Falha ao iniciar processo worker: {spawn_err}",
        )
        raise

    set_job_pid(job_id, proc.pid)
    ACTIVE_PROCESSES[0] = {
        "proc": proc,
        "job_id": job_id,
        "mode": "normalize_batch",
        "boot_log": boot_log,
        "boot_fh": boot_fh,
        "job_object": job_obj,
    }
    return {
        "success": True,
        "already_running": False,
        "job_id": job_id,
        "pid": proc.pid,
        "message": f"Normalização em lote iniciada (Job #{job_id}, PID {proc.pid}).",
    }


@router.post("/api/normalize-audio-batch/cancel")
def cancel_normalize_batch():
    with PROCESS_LOCK:
        reconcile_worker_processes()
        info = ACTIVE_PROCESSES.pop(0, None)
    if info is None:
        return {"success": True, "cancelled": False, "message": "Nenhum lote em execução."}

    proc = info["proc"]
    job_id = info["job_id"]
    kill_process_tree(
        proc.pid,
        job_object=info.get("job_object"),
        proc=proc,
        wait_timeout=5.0,
    )
    _cleanup_boot_log(info, append_to_job_log=False)
    _cleanup_orphan_audio_norm_temps()

    # Restaurar qualquer vídeo que estava marcado como processing pelo lote
    with PROCESS_LOCK:
        active_vids = set(ACTIVE_PROCESSES.keys())
    for v in get_all_videos():
        if v.get("status") == "processing" and v["id"] not in active_vids:
            had_data = has_video_data(v["id"])
            reset_video_status(v["id"], "Lote de áudio cancelado pelo usuário.", restore_completed=had_data)

    job = get_job_by_id(job_id)
    if job and job.get("log_file"):
        try:
            with open(job["log_file"], "a", encoding="utf-8") as lf:
                lf.write(
                    f"\n[{now_str()}] 🛑 [CANCELADO] Lote de normalização interrompido pelo usuário (PID {proc.pid} encerrado).\n"
                )
        except Exception:
            pass

    finish_job_record(
        job_id,
        status="cancelled",
        last_step="Cancelado manualmente pelo usuário",
        error_detail="Cancelado pelo usuário",
    )
    return {"success": True, "cancelled": True, "job_id": job_id, "message": "Lote cancelado com segurança!"}


@router.post("/api/reset/{video_id}")
def reset_video(video_id: int):
    with PROCESS_LOCK:
        reconcile_worker_processes()
        info = ACTIVE_PROCESSES.pop(video_id, None)
    cancelled_job_id = None
    cancelled_mode = "full"
    if info is not None:
        proc = info["proc"]
        cancelled_job_id = info["job_id"]
        cancelled_mode = info.get("mode", "full")
        kill_process_tree(
            proc.pid,
            job_object=info.get("job_object"),
            proc=proc,
            wait_timeout=5.0,
        )
        _cleanup_boot_log(info, append_to_job_log=False)

        job = get_job_by_id(cancelled_job_id)
        if job and job.get("log_file"):
            try:
                with open(job["log_file"], "a", encoding="utf-8") as lf:
                    lf.write(
                        f"\n[{now_str()}] 🛑 [CANCELADO] Processamento interrompido manualmente pelo usuário (PID {proc.pid} encerrado).\n"
                    )
            except Exception:
                pass
        finish_job_record(
            cancelled_job_id,
            status="cancelled",
            last_step="Cancelado manualmente pelo usuário",
            error_detail="Cancelado pelo usuário",
        )
        if cancelled_mode in ("normalize_audio", "full"):
            v_cur = get_video_by_id(video_id, include_data=False)
            if v_cur and v_cur.get("file_path"):
                _cleanup_orphan_audio_norm_temps(Path(v_cur["file_path"]))

    restore_prev = has_video_data(video_id)
    if restore_prev:
        if cancelled_job_id is not None:
            status_msg = "Processamento cancelado (transcrição e .SRT já salvos foram preservados! Clique em Re-analisar só com IA)."
        else:
            status_msg = "Status de erro limpo (transcrição e .SRT já salvos foram preservados! Clique em Re-analisar só com IA)."
    else:
        status_msg = ""
    reset_video_status(video_id, status_msg, restore_completed=restore_prev)
    if cancelled_job_id is not None:
        resp_msg = "Processamento cancelado e status restaurado."
    elif restore_prev:
        resp_msg = "Status de erro limpo e transcrição salva restaurada."
    else:
        resp_msg = "Status do vídeo resetado com sucesso."
    return {"success": True, "cancelled_job_id": cancelled_job_id, "message": resp_msg}


@router.get("/api/logs/video/{video_id}")
def get_video_logs(video_id: int, tail: int = 250):
    reconcile_worker_processes()
    job = get_latest_job_for_video(video_id)
    if not job:
        return {"has_job": False, "job": None, "log_text": ""}
    log_text = read_log_tail(job.get("log_file", ""), max_lines=tail)
    return {"has_job": True, "job": job, "is_running": video_id in ACTIVE_PROCESSES, "log_text": log_text}


@router.get("/api/logs/job/{job_id}")
def get_specific_job_logs(job_id: int, tail: int = 800):
    reconcile_worker_processes()
    job = get_job_by_id(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job não encontrado no histórico")
    log_text = read_log_tail(job.get("log_file", ""), max_lines=tail)
    return {"job": job, "log_text": log_text}


@router.get("/api/history")
def list_job_history(limit: int = 50, video_id: int | None = None):
    reconcile_worker_processes()
    jobs = get_job_history(limit=limit, video_id=video_id)
    for job in jobs:
        if job.get("status") == "error":
            job["error_friendly"] = friendly_text(job.get("error_detail") or job.get("last_step"))
    return {"jobs": jobs}
