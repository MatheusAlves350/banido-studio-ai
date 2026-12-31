"""Rota do relatório de diagnóstico."""

from fastapi import APIRouter, HTTPException, Response

from app.database import get_job_history, get_job_by_id, get_latest_job_for_video
from app.worker_control import (
    reconcile_worker_processes,
)

router = APIRouter()


# ==============================================================================
# DIAGNÓSTICO / RELATÓRIO DE BUGS (LOGS SANITIZADOS)
# ==============================================================================


def _resolve_diagnostic_job(job_id: int | None = None, video_id: int | None = None):
    if job_id is not None:
        return get_job_by_id(job_id)
    if video_id is not None:
        return get_latest_job_for_video(video_id)
    recent = get_job_history(limit=1)
    return recent[0] if recent else None


@router.get("/api/diagnostics/report")
def get_diagnostic_report(
    job_id: int | None = None,
    video_id: int | None = None,
    strip_transcripts: bool = True,
    redact_filenames: bool = False,
):
    """Monta um relatório sanitizado de diagnóstico (pronto para revisão, download ou Issue no GitHub)."""
    from app.diagnostics import build_diagnostic_report

    reconcile_worker_processes()
    job = _resolve_diagnostic_job(job_id=job_id, video_id=video_id)

    return build_diagnostic_report(
        job=job,
        strip_transcript_lines=strip_transcripts,
        redact_filenames=redact_filenames,
    )


@router.get("/api/diagnostics/package")
def download_problem_package(
    job_id: int | None = None,
    video_id: int | None = None,
):
    """F3: gera o .zip "relatório de problema" (sem chaves, vídeos ou caminhos completos)."""
    from app.problem_report import ReportBlocked, build_problem_zip

    reconcile_worker_processes()
    job = _resolve_diagnostic_job(job_id=job_id, video_id=video_id)
    try:
        data, filename = build_problem_zip(job=job)
    except ReportBlocked as e:
        raise HTTPException(status_code=500, detail=str(e))
    return Response(
        content=data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
