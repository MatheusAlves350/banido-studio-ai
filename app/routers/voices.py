"""Rotas de vozes: prévia de falantes, confirmação e coleta de amostras."""
from fastapi import APIRouter, Body, HTTPException
import re
from pathlib import Path
from typing import Any
from fastapi.responses import FileResponse
from pydantic import BaseModel
from app import config, security
from app.friendly_errors import explain

from app.config import (
    TEMP_DIR, HOST_SPEAKER_NAME
)
from app.database import (
    get_video_by_id, get_video_data_fields, save_video_result
)
from app.transcription.srt import export_srt_file
from app.ai.prompt import format_transcript_for_ai
from app.ai.youtube import build_youtube_description
from app.voice_bank import (
    list_known_voice_names, resolve_canonical_friend_name,
    extract_speaker_preview_wav,
)
from app.voice_bank_cleanup import (
    plan_voice_bank_cleanup, execute_voice_bank_cleanup,
)
from app.worker_control import (
    ACTIVE_PROCESSES,
    RESTORE_RWLOCK,
    VOICE_BANK_LOCK,
    _ensure_not_busy,
    _run_voice_harvest_subprocess,
    _run_voice_rebuild_subprocess,
    get_video_lock,
    reconcile_worker_processes,
)

router = APIRouter()


@router.get("/api/speakers/preview/{video_id}/{speaker_tag:path}")
def preview_speaker_audio(video_id: int, speaker_tag: str):
    """
    Extrai (ou reutiliza em cache) um trecho limpo de 3s-12s da voz diretamente do MKV
    para o usuário ouvir no navegador antes de confirmar e salvar no Banco de Vozes.
    """
    is_host = speaker_tag.strip().lower() == HOST_SPEAKER_NAME.strip().lower()
    initial_fields = ("segments",) if is_host else ("speaker_samples",)
    video = get_video_data_fields(video_id, initial_fields)
    if not video or not video.get("has_data"):
        raise HTTPException(status_code=404, detail="Vídeo ou transcrição não encontrados")

    mkv_path = Path(video["file_path"])
    if not mkv_path.exists():
        raise HTTPException(status_code=404, detail="Arquivo MKV não encontrado no disco")

    data = video["data"]
    samples = data.get("speaker_samples") or {}

    start_sec = None
    end_sec = None

    if not is_host and speaker_tag in samples:
        info = samples[speaker_tag] or {}
        if info.get("start") is not None and info.get("end") is not None:
            start_sec = float(info["start"])
            end_sec = float(info["end"])

    if start_sec is None or end_sec is None:
        if is_host:
            segments = data.get("segments") or []
        else:
            seg_video = get_video_data_fields(video_id, ("segments",))
            segments = (seg_video["data"].get("segments") or []) if seg_video else []
        tag_low = speaker_tag.strip().lower()
        matching = [
            s for s in segments
            if str(s.get("cluster_tag", "")).strip().lower() == tag_low
            or str(s.get("speaker", "")).strip().lower() == tag_low
        ]
        if not matching:
            raise HTTPException(status_code=404, detail=f"Nenhum trecho de áudio encontrado para '{speaker_tag}'")
        best_seg = max(matching, key=lambda s: float(s.get("end", 0)) - float(s.get("start", 0)))
        start_sec = float(best_seg["start"])
        end_sec = float(best_seg["end"])

    safe_tag = re.sub(r"[^A-Za-z0-9_-]+", "_", speaker_tag.strip())[:40] or "voz"
    preview_dir = TEMP_DIR / "previews"
    preview_wav = preview_dir / f"v{video_id}_{int(video.get('mtime') or 0)}_{safe_tag}_{int(start_sec)}.wav"

    if not preview_wav.exists() or preview_wav.stat().st_size <= 1000:
        ok = extract_speaker_preview_wav(mkv_path, start_sec, end_sec, preview_wav, is_host=is_host)
        if not ok:
            raise HTTPException(status_code=500, detail="Não foi possível extrair o trecho de áudio do MKV.")
        security.prune_directory(preview_dir)

    return FileResponse(str(preview_wav), media_type="audio/wav", filename=preview_wav.name)


class SpeakerConfirmRequest(BaseModel):
    video_id: int
    speaker_tag: str
    friend_name: str


def _ensure_no_active_process(action_desc: str):
    """Recusa com 409 enquanto qualquer processamento estiver ativo."""
    reconcile_worker_processes()
    if ACTIVE_PROCESSES:
        raise HTTPException(
            status_code=409,
            detail=f"Não é possível {action_desc} enquanto há um processamento ativo."
        )


@router.post("/api/speakers/confirm")
def confirm_speaker(req: SpeakerConfirmRequest):
    _ensure_not_busy(req.video_id, "confirmar vozes neste vídeo")

    clean_name = resolve_canonical_friend_name(req.friend_name)
    if not clean_name:
        raise HTTPException(status_code=400, detail="Informe um nome válido para o participante.")

    # Três fases sob RESTORE_RWLOCK compartilhado para nunca segurar o lock por vídeo
    # durante o subprocesso de voz (até 240s) nem manter get_video_lock e VOICE_BANK_LOCK juntos.
    with RESTORE_RWLOCK.read_lock():
        # Fase 1: valida estado do vídeo e captura snapshot dos segmentos sob o lock por vídeo
        with get_video_lock(req.video_id):
            _ensure_not_busy(req.video_id, "confirmar vozes neste vídeo")
            video = get_video_by_id(req.video_id)
            if not video or "data" not in video:
                raise HTTPException(status_code=404, detail="Vídeo não encontrado")

            mkv_path = security.resolve_contained_path(video.get("file_path"), config.OBS_RECORDINGS_DIR)
            if mkv_path is None:
                raise HTTPException(status_code=400, detail="Caminho do vídeo fora da pasta de gravações permitida.")
            srt_candidate = Path(video["srt_path"]) if video.get("srt_path") else mkv_path.with_suffix(".srt")
            srt_path = security.resolve_contained_path(srt_candidate, config.OBS_RECORDINGS_DIR)
            if srt_path is None:
                raise HTTPException(status_code=400, detail="Caminho da legenda fora da pasta de gravações permitida.")

            snapshot_segments = [dict(seg) for seg in video["data"].get("segments", [])]

        # Fase 2: coleta embeddings no banco de vozes sem bloquear edições de transcrição
        harvest_res: dict[str, Any] = {}
        harvest_ok = True
        harvest_error: dict[str, Any] | None = None
        with VOICE_BANK_LOCK:
            try:
                harvest_res = _run_voice_harvest_subprocess(
                    mode="friend",
                    mkv_path=mkv_path,
                    segments=snapshot_segments,
                    speaker_tag=req.speaker_tag,
                    friend_name=clean_name,
                    max_samples=3
                )
            except Exception as e:
                print(f"[VOZES] Erro no harvest manual isolado: {e}")
                harvest_ok = False
                raw_err = f"{type(e).__name__}: {e}" if str(e) else type(e).__name__
                info = explain(raw_err)
                if not info["known"]:
                    info = explain(f"Erro ao salvar amostras de voz: {raw_err}")
                    info["technical"] = raw_err
                harvest_error = info

        # Fase 3: readquire o lock por vídeo, recarrega estado atualizado do SQLite,
        # aplica a renomeação preservando edições concorrentes, exporta .srt e salva.
        with get_video_lock(req.video_id):
            # Se um processamento começou durante a extração das amostras, ele vai
            # regravar o resultado; salvar aqui apagaria o trabalho dele.
            _ensure_not_busy(req.video_id, "confirmar vozes neste vídeo")
            video = get_video_by_id(req.video_id)
            if not video or "data" not in video:
                raise HTTPException(status_code=404, detail="Vídeo não encontrado")

            ai_data = video["data"]
            segments = ai_data.get("segments", [])
            tag_lower = req.speaker_tag.strip().lower()

            updated_count = 0
            for seg in segments:
                c_tag = str(seg.get("cluster_tag", "")).strip().lower()
                spk = str(seg.get("speaker", "")).strip().lower()
                if c_tag == tag_lower or spk == tag_lower:
                    if not seg.get("cluster_tag"):
                        seg["cluster_tag"] = req.speaker_tag
                    seg["speaker"] = clean_name
                    updated_count += 1

            mkv_path = security.resolve_contained_path(video.get("file_path"), config.OBS_RECORDINGS_DIR)
            if mkv_path is None:
                raise HTTPException(status_code=400, detail="Caminho do vídeo fora da pasta de gravações permitida.")
            srt_candidate = Path(video["srt_path"]) if video.get("srt_path") else mkv_path.with_suffix(".srt")
            srt_path = security.resolve_contained_path(srt_candidate, config.OBS_RECORDINGS_DIR)
            if srt_path is None:
                raise HTTPException(status_code=400, detail="Caminho da legenda fora da pasta de gravações permitida.")

            if not isinstance(ai_data.get("speaker_mapping"), dict):
                ai_data["speaker_mapping"] = {}
            ai_data["speaker_mapping"][req.speaker_tag] = f"{clean_name} (Confirmado manualmente)"

            # Atualizar imediatamente speaker_samples para o card da interface refletir ✅ Confirmado na hora
            samples_dict = ai_data.get("speaker_samples")
            if isinstance(samples_dict, dict) and req.speaker_tag in samples_dict and isinstance(samples_dict[req.speaker_tag], dict):
                samples_dict[req.speaker_tag]["known"] = True
                samples_dict[req.speaker_tag]["confirmed_manually"] = True
                samples_dict[req.speaker_tag]["confirmed_name"] = clean_name
                samples_dict[req.speaker_tag]["avg_confidence"] = 1.0

            ai_data["raw_transcript_prompt"] = format_transcript_for_ai(
                segments,
                ai_data.get("hype_scores", []),
                manual_game=ai_data.get("main_game", video.get("game_name", "")),
                known_friends=list_known_voice_names(exclude_host=False),
                extra_context=video.get("session_context", "")
            )
            ai_data["youtube_description"] = build_youtube_description(ai_data)

            export_srt_file(segments, srt_path)
            save_video_result(
                video_id=req.video_id,
                game_name=video.get("game_name", ""),
                duration=video.get("duration_sec", 0.0),
                mosaic_path=video.get("mosaic_path", ""),
                srt_path=str(srt_path),
                ai_data=ai_data
            )

    return {
        "success": True,
        "friend_name": clean_name,
        "updated_segments": updated_count,
        "harvest": harvest_res,
        "harvest_ok": harvest_ok,
        "harvest_error": harvest_error,
    }


@router.post("/api/speakers/harvest-host/{video_id}")
def harvest_host_samples(video_id: int):
    _ensure_not_busy(video_id, "salvar amostras vocais deste vídeo")

    with RESTORE_RWLOCK.read_lock(), VOICE_BANK_LOCK:
        _ensure_not_busy(video_id, "salvar amostras vocais deste vídeo")
        video = get_video_by_id(video_id)
        if not video or not video.get("data"):
            raise HTTPException(status_code=404, detail="Vídeo não encontrado ou ainda não transcrito")

        segments = video["data"].get("segments", [])
        mkv_path = Path(video["file_path"])
        try:
            harvest_res = _run_voice_harvest_subprocess(
                mode="host",
                mkv_path=mkv_path,
                segments=segments,
                max_samples=3
            )
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Erro ao salvar amostras de {HOST_SPEAKER_NAME}: {e}")

    return {"success": True, "harvest": harvest_res}


class VoiceBankRebuildRequest(BaseModel):
    friend_name: str | None = None


@router.post("/api/speakers/rebuild-bank")
def rebuild_voice_bank(req: VoiceBankRebuildRequest | None = Body(default=None)):
    """
    Recalcula embedding.npy e embeddings_bank.npy das pastas em vozes_amigos/
    considerando todos os arquivos .wav válidos salvos em disco.
    """
    _ensure_no_active_process("recalcular o banco de vozes")

    friend_target = None
    if req and req.friend_name and req.friend_name.strip():
        friend_target = resolve_canonical_friend_name(req.friend_name)
        if not friend_target:
            raise HTTPException(status_code=400, detail="Nome de amigo inválido.")

    with RESTORE_RWLOCK.read_lock(), VOICE_BANK_LOCK:
        _ensure_no_active_process("recalcular o banco de vozes")
        try:
            rebuild_res = _run_voice_rebuild_subprocess(friend_name=friend_target)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Erro ao recalcular banco de vozes: {e}")

    return {
        "success": True,
        "rebuild": rebuild_res,
        "known_friends": list_known_voice_names(exclude_host=False),
    }


class VoiceBankCleanupRequest(BaseModel):
    friend_name: str
    filenames: list[str] | None = None


@router.get("/api/speakers/cleanup-preview")
def preview_voice_bank_cleanup(friend_name: str | None = None):
    """
    Lista por pasta de amigo quais .wav permanecem e quais estão elegíveis para limpeza
    (curtos < 1s, inválidos ou excedentes além do limite de protótipos).
    """
    return plan_voice_bank_cleanup(friend_name=friend_name or None)


@router.post("/api/speakers/cleanup")
def cleanup_voice_bank_friend(req: VoiceBankCleanupRequest):
    """
    Exclui apenas os .wav selecionados dentro da pasta de UM amigo específico,
    mantendo embedding.npy e embeddings_bank.npy intactos.
    """
    _ensure_no_active_process("limpar amostras de voz")

    clean_friend = resolve_canonical_friend_name(req.friend_name)
    if not clean_friend:
        raise HTTPException(status_code=400, detail="Informe uma pasta de amigo válida.")

    with RESTORE_RWLOCK.read_lock(), VOICE_BANK_LOCK:
        _ensure_no_active_process("limpar amostras de voz")
        try:
            cleanup_res = execute_voice_bank_cleanup(
                friend_name=clean_friend,
                filenames=req.filenames,
            )
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    return {
        "success": True,
        "cleanup": cleanup_res,
        "plan": plan_voice_bank_cleanup(),
    }
