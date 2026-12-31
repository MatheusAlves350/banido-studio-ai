"""Rotas de vozes: prévia de falantes, confirmação, desfazer, coleta e gerenciamento do banco."""

import copy
import re
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app import api_errors, config, security, worker_control
from app import voice_bank as vb
from app.friendly_errors import explain
from app.ai.prompt import format_transcript_for_ai
from app.ai.youtube import build_youtube_description
from app.config import HOST_SPEAKER_NAME, TEMP_DIR
from app.database import get_video_by_id, get_video_data_fields, save_video_result
from app.transcription.srt import export_srt_file
from app.voice_bank import (
    _segment_sample_quality,
    delete_voice_profile,
    extract_speaker_preview_wav,
    list_known_voice_names,
    merge_voice_profiles,
    rename_voice_profile,
    resolve_canonical_friend_name,
)
from app.voice_bank_cleanup import (
    _validate_wav_filename,
    delete_voice_bank_samples,
    execute_voice_bank_cleanup,
    plan_voice_bank_cleanup,
)
from app.win_fs import is_windows_lock_error
from app.worker_control import (
    ACTIVE_PROCESSES,
    RESTORE_RWLOCK,
    VOICE_BANK_LOCK,
    _ensure_not_busy,
    _run_voice_harvest_batch_subprocess,
    _run_voice_harvest_subprocess,
    _run_voice_rebuild_subprocess,
    get_video_lock,
    reconcile_worker_processes,
)

router = APIRouter()

MAX_PREVIEW_CANDIDATES = 5
MAX_CONFIRM_HISTORY = 20
_MISSING_SENTINEL = "__MISSING__"


def _get_speaker_preview_candidates(
    data: dict[str, Any],
    speaker_tag: str,
    is_host: bool = False,
    max_clips: int = MAX_PREVIEW_CANDIDATES,
) -> list[dict[str, Any]]:
    """Retorna até `max_clips` trechos candidatos para prévia, com fallback para vídeos legados."""
    samples = data.get("speaker_samples") or {}
    segments = data.get("segments") or []

    if not is_host and speaker_tag in samples:
        info = samples[speaker_tag] or {}
        raw_candidates = info.get("candidates")
        if isinstance(raw_candidates, list) and raw_candidates:
            valid = [
                {
                    "start": float(c["start"]),
                    "end": float(c["end"]),
                    "text": str(c.get("text", "")),
                }
                for c in raw_candidates
                if isinstance(c, dict) and c.get("start") is not None and c.get("end") is not None
            ]
            if valid:
                return valid[:max_clips]

    # Fallback para vídeos legados (sem `candidates`) ou para o anfitrião
    tag_low = speaker_tag.strip().lower()
    matching = [
        s
        for s in segments
        if str(s.get("cluster_tag", "")).strip().lower() == tag_low
        or str(s.get("speaker", "")).strip().lower() == tag_low
    ]
    clean_matching = [s for s in matching if not s.get("multi_speaker")]
    ranked = sorted(clean_matching, key=lambda s: _segment_sample_quality(s), reverse=True)
    if len(ranked) < max_clips:
        seen_ids = {id(s) for s in ranked}
        rest = sorted(
            [s for s in matching if id(s) not in seen_ids],
            key=lambda s: _segment_sample_quality(s),
            reverse=True,
        )
        ranked.extend(rest)

    out: list[dict[str, Any]] = []
    if not is_host and speaker_tag in samples:
        info = samples[speaker_tag] or {}
        if info.get("start") is not None and info.get("end") is not None:
            out.append(
                {
                    "start": float(info["start"]),
                    "end": float(info["end"]),
                    "text": str(info.get("text", "")),
                }
            )

    for seg in ranked:
        if len(out) >= max_clips:
            break
        s_start = float(seg.get("start", 0.0))
        s_end = float(seg.get("end", 0.0))
        if any(abs(existing["start"] - s_start) < 0.05 and abs(existing["end"] - s_end) < 0.05 for existing in out):
            continue
        out.append(
            {
                "start": s_start,
                "end": s_end,
                "text": str(seg.get("text", "")),
            }
        )

    return out[:max_clips]


@router.get("/api/speakers/preview/{video_id}/{speaker_tag:path}")
def preview_speaker_audio(
    video_id: int,
    speaker_tag: str,
    clip_index: int = Query(default=0),
):
    """
    Extrai (ou reutiliza em cache) um trecho limpo de 3s-12s da voz diretamente do MKV
    para o usuário ouvir no navegador antes de confirmar e salvar no Banco de Vozes.
    Aceita `clip_index` (0..N-1) para alternar entre até 5 trechos candidatos.
    """
    if clip_index < 0:
        raise HTTPException(status_code=400, detail="Índice de trecho inválido.")

    is_host = speaker_tag.strip().lower() == HOST_SPEAKER_NAME.strip().lower()
    video = get_video_data_fields(video_id, ("segments",) if is_host else ("speaker_samples",))
    if not video or not video.get("has_data"):
        raise HTTPException(status_code=404, detail="Vídeo ou transcrição não encontrados")

    mkv_path = Path(video["file_path"])
    if not mkv_path.exists():
        raise HTTPException(status_code=404, detail="Arquivo MKV não encontrado no disco")

    data = video["data"]
    # Só lê os segmentos (campo grande) quando o trecho pedido não está em speaker_samples
    info = ({} if is_host else (data.get("speaker_samples") or {}).get(speaker_tag)) or {}
    has_saved = info.get("start") is not None and info.get("end") is not None
    if not is_host and not info.get("candidates") and not (clip_index == 0 and has_saved):
        seg_video = get_video_data_fields(video_id, ("segments",))
        data = {**data, "segments": (seg_video["data"].get("segments") or []) if seg_video else []}
    candidates = _get_speaker_preview_candidates(data, speaker_tag, is_host=is_host)
    if not candidates:
        raise HTTPException(status_code=404, detail=f"Nenhum trecho de áudio encontrado para '{speaker_tag}'")
    if clip_index >= len(candidates):
        raise HTTPException(status_code=404, detail=f"Trecho {clip_index + 1} não disponível para '{speaker_tag}'")

    chosen = candidates[clip_index]
    start_sec = float(chosen["start"])
    end_sec = float(chosen["end"])

    safe_tag = re.sub(r"[^A-Za-z0-9_-]+", "_", speaker_tag.strip())[:40] or "voz"
    preview_dir = TEMP_DIR / "previews"
    preview_wav = (
        preview_dir / f"v{video_id}_{int(video.get('mtime') or 0)}_{safe_tag}_c{clip_index}_{int(start_sec)}.wav"
    )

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


class SpeakerBatchAssignment(BaseModel):
    speaker_tag: str
    friend_name: str


class SpeakerBatchConfirmRequest(BaseModel):
    video_id: int
    assignments: list[SpeakerBatchAssignment]


class SpeakerUndoRequest(BaseModel):
    video_id: int
    receipt_id: str | None = None


def _ensure_no_active_process(action_desc: str):
    """Recusa com 409 enquanto qualquer processamento estiver ativo."""
    reconcile_worker_processes()
    if ACTIVE_PROCESSES:
        raise HTTPException(status_code=409, detail=f"Não é possível {action_desc} enquanto há um processamento ativo.")


def _resolve_video_paths(video: dict[str, Any]) -> tuple[Path, Path]:
    """Caminhos do MKV e da legenda, sempre contidos na pasta de gravações."""
    mkv_path = security.resolve_contained_path(video.get("file_path"), config.OBS_RECORDINGS_DIR)
    if mkv_path is None:
        raise HTTPException(status_code=400, detail="Caminho do vídeo fora da pasta de gravações permitida.")
    srt_candidate = Path(video["srt_path"]) if video.get("srt_path") else mkv_path.with_suffix(".srt")
    srt_path = security.resolve_contained_path(srt_candidate, config.OBS_RECORDINGS_DIR)
    if srt_path is None:
        raise HTTPException(status_code=400, detail="Caminho da legenda fora da pasta de gravações permitida.")
    return mkv_path, srt_path


def _format_harvest_error(raw_err: str) -> dict[str, Any]:
    """Traduz erros técnicos da coleta de amostras para o formato amigável da API."""
    info = explain(raw_err)
    if not info["known"]:
        info = explain(f"Erro ao salvar amostras de voz: {raw_err}")
        info["technical"] = raw_err
    return info


def _validate_speaker_assignments(raw_assignments: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Valida os pares (speaker_tag, friend_name) e resolve os nomes canônicos."""
    if not raw_assignments:
        raise HTTPException(status_code=400, detail="Informe ao menos um falante para confirmar.")

    validated: list[tuple[str, str]] = []
    for raw_tag, raw_name in raw_assignments:
        tag = str(raw_tag or "").strip()
        if not tag:
            raise HTTPException(status_code=400, detail="Identificador de falante inválido.")
        clean_name = resolve_canonical_friend_name(raw_name)
        if not clean_name:
            raise HTTPException(status_code=400, detail="Informe um nome válido para o participante.")
        validated.append((tag, clean_name))
    return validated


def _harvest_speaker_samples_batch(
    validated: list[tuple[str, str]],
    mkv_path: Path,
    snapshot_segments: list[dict[str, Any]],
    video_id: int,
) -> list[tuple[dict[str, Any], dict[str, Any] | None]] | None:
    """Tenta coletar amostras de vários falantes em um único subprocesso; retorna None em falha para fallback."""
    try:
        batch_items = _run_voice_harvest_batch_subprocess(
            mkv_path=mkv_path,
            segments=snapshot_segments,
            assignments=validated,
            max_samples=3,
            video_id=video_id,
        )
        if len(batch_items) != len(validated):
            raise RuntimeError(
                f"Subprocesso de voz em lote retornou {len(batch_items)} item(ns) para {len(validated)} falante(s)."
            )
        harvests: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
        for item in batch_items:
            raw_err = item.get("error")
            if raw_err:
                harvests.append(({}, _format_harvest_error(str(raw_err))))
            else:
                res_dict = item.get("result")
                harvests.append((res_dict if isinstance(res_dict, dict) else {}, None))
        return harvests
    except Exception as e:
        print(f"[VOZES] Erro no harvest manual em lote isolado: {e}")
        return None


def _harvest_speaker_samples_individually(
    validated: list[tuple[str, str]],
    mkv_path: Path,
    snapshot_segments: list[dict[str, Any]],
    video_id: int,
) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
    """Executa a coleta isolada de amostras de voz um participante por vez."""
    harvests: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    for speaker_tag, clean_name in validated:
        res: dict[str, Any] = {}
        error: dict[str, Any] | None = None
        try:
            res = _run_voice_harvest_subprocess(
                mode="friend",
                mkv_path=mkv_path,
                segments=snapshot_segments,
                speaker_tag=speaker_tag,
                friend_name=clean_name,
                max_samples=3,
                video_id=video_id,
            )
        except Exception as e:
            print(f"[VOZES] Erro no harvest manual isolado: {e}")
            raw_err = f"{type(e).__name__}: {e}" if str(e) else type(e).__name__
            error = _format_harvest_error(raw_err)
        harvests.append((res, error))
    return harvests


def _harvest_speaker_samples(
    validated: list[tuple[str, str]],
    mkv_path: Path,
    snapshot_segments: list[dict[str, Any]],
    video_id: int,
) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
    """Executa a coleta de amostras em lote quando aplicável, com fallback individual em caso de falha."""
    use_batch_harvest = len(validated) > 1 and (
        _run_voice_harvest_batch_subprocess is not worker_control._run_voice_harvest_batch_subprocess
        or _run_voice_harvest_subprocess is worker_control._run_voice_harvest_subprocess
    )
    if use_batch_harvest:
        batch_harvests = _harvest_speaker_samples_batch(validated, mkv_path, snapshot_segments, video_id)
        if batch_harvests is not None:
            return batch_harvests
    # Uma falha no lote não derruba todos: repete um participante por vez.
    return _harvest_speaker_samples_individually(validated, mkv_path, snapshot_segments, video_id)


def _rename_matching_segments(
    segments: list[dict[str, Any]],
    speaker_tag: str,
    clean_name: str,
    previous_segments_map: dict[int, dict[str, Any]],
) -> int:
    """Atualiza o falante dos segmentos correspondentes e registra snapshot anterior."""
    tag_lower = speaker_tag.lower()
    updated_count = 0
    for seg_idx, seg in enumerate(segments):
        c_tag = str(seg.get("cluster_tag", "")).strip().lower()
        spk = str(seg.get("speaker", "")).strip().lower()
        if c_tag == tag_lower or spk == tag_lower:
            if seg_idx not in previous_segments_map:
                previous_segments_map[seg_idx] = {
                    "index": seg_idx,
                    "speaker": seg.get("speaker"),
                    "cluster_tag": seg.get("cluster_tag"),
                }
            if not seg.get("cluster_tag"):
                seg["cluster_tag"] = speaker_tag
            seg["speaker"] = clean_name
            updated_count += 1
    return updated_count


def _mark_speaker_sample_confirmed(samples_dict: Any, speaker_tag: str, clean_name: str) -> None:
    """Marca os metadados da amostra do falante como confirmados manualmente."""
    if isinstance(samples_dict, dict) and isinstance(samples_dict.get(speaker_tag), dict):
        samples_dict[speaker_tag]["known"] = True
        samples_dict[speaker_tag]["confirmed_manually"] = True
        samples_dict[speaker_tag]["confirmed_name"] = clean_name
        samples_dict[speaker_tag]["avg_confidence"] = 1.0


def _mutate_video_for_confirmations(
    ai_data: dict[str, Any],
    validated: list[tuple[str, str]],
    harvests: list[tuple[dict[str, Any], dict[str, Any] | None]],
) -> tuple[dict[str, Any], list[dict[str, Any]], int, int]:
    """Atualiza segmentos e metadados do vídeo e registra o recibo de desfazimento."""
    segments = ai_data.get("segments", [])
    if not isinstance(ai_data.get("speaker_mapping"), dict):
        ai_data["speaker_mapping"] = {}
    speaker_mapping = ai_data["speaker_mapping"]
    samples_dict = ai_data.get("speaker_samples")

    previous_segments_map: dict[int, dict[str, Any]] = {}
    previous_speaker_samples: dict[str, Any] = {}
    previous_speaker_mapping: dict[str, Any] = {}
    saved_files_records: list[dict[str, Any]] = []
    confirmed_items: list[dict[str, Any]] = []
    total_updated_segments = 0
    total_samples_saved = 0

    for (speaker_tag, clean_name), (harvest_res, harvest_error) in zip(validated, harvests, strict=True):
        if speaker_tag not in previous_speaker_mapping:
            previous_speaker_mapping[speaker_tag] = copy.deepcopy(speaker_mapping.get(speaker_tag, _MISSING_SENTINEL))
        if isinstance(samples_dict, dict) and speaker_tag not in previous_speaker_samples:
            previous_speaker_samples[speaker_tag] = copy.deepcopy(samples_dict.get(speaker_tag, _MISSING_SENTINEL))

        updated_count = _rename_matching_segments(segments, speaker_tag, clean_name, previous_segments_map)
        saved_list = list(harvest_res.get("samples_saved") or []) if isinstance(harvest_res, dict) else []
        if saved_list:
            saved_files_records.append(
                {
                    "friend_name": str(harvest_res.get("friend") or clean_name),
                    "filenames": saved_list,
                }
            )
            total_samples_saved += len(saved_list)

        speaker_mapping[speaker_tag] = f"{clean_name} (Confirmado manualmente)"
        _mark_speaker_sample_confirmed(samples_dict, speaker_tag, clean_name)

        total_updated_segments += updated_count
        confirmed_items.append(
            {
                "speaker_tag": speaker_tag,
                "friend_name": clean_name,
                "updated_segments": updated_count,
                "harvest": harvest_res,
                "harvest_ok": harvest_error is None,
                "harvest_error": harvest_error,
            }
        )

    receipt = {
        "id": uuid.uuid4().hex[:12],
        "created_at": int(time.time()),
        "assignments": [{"speaker_tag": t, "friend_name": n} for t, n in validated],
        "previous_segments": [previous_segments_map[k] for k in sorted(previous_segments_map.keys())],
        "previous_speaker_samples": previous_speaker_samples,
        "previous_speaker_mapping": previous_speaker_mapping,
        "saved_files": saved_files_records,
    }
    history = ai_data.get("speaker_confirm_history")
    if not isinstance(history, list):
        history = []
    history.append(receipt)
    ai_data["speaker_confirm_history"] = history[-MAX_CONFIRM_HISTORY:]

    return receipt, confirmed_items, total_updated_segments, total_samples_saved


def _persist_video_speaker_changes(
    video_id: int,
    video: dict[str, Any],
    srt_path: Path,
    busy_action_desc: str | None = None,
) -> None:
    """Reexporta legenda .srt, regenera prompt/descrição e persiste o resultado no banco."""
    ai_data = video["data"]
    segments = ai_data.get("segments", [])

    export_srt_file(segments, srt_path)
    ai_data["raw_transcript_prompt"] = format_transcript_for_ai(
        segments,
        ai_data.get("hype_scores", []),
        manual_game=ai_data.get("main_game", video.get("game_name", "")),
        known_friends=list_known_voice_names(exclude_host=False),
        extra_context=video.get("session_context", ""),
    )
    ai_data["youtube_description"] = build_youtube_description(ai_data)

    if busy_action_desc:
        _ensure_not_busy(video_id, busy_action_desc)
    save_video_result(
        video_id=video_id,
        game_name=video.get("game_name", ""),
        duration=video.get("duration_sec", 0.0),
        mosaic_path=video.get("mosaic_path", ""),
        srt_path=str(srt_path),
        ai_data=ai_data,
    )


def _find_confirm_receipt_index(history: list[Any], receipt_id: str | None) -> int:
    """Localiza o índice do recibo solicitado ou do recibo mais recente no histórico."""
    if not receipt_id:
        return len(history) - 1
    for idx in range(len(history) - 1, -1, -1):
        if isinstance(history[idx], dict) and history[idx].get("id") == receipt_id:
            return idx
    raise HTTPException(status_code=404, detail="Recibo de confirmação não encontrado.")


def _restore_dict_snapshot(target: Any, snapshot: dict[str, Any] | None) -> None:
    """Restaura um dicionário a partir de um snapshot que usa `_MISSING_SENTINEL`."""
    if not isinstance(target, dict):
        return
    for tag, prev_val in (snapshot or {}).items():
        if prev_val == _MISSING_SENTINEL:
            target.pop(tag, None)
        else:
            target[tag] = prev_val


def _pop_and_restore_confirm_receipt(ai_data: dict[str, Any], receipt_id: str | None) -> tuple[dict[str, Any], int]:
    """Remove o recibo do histórico e restaura segmentos, speaker_samples e speaker_mapping."""
    history = ai_data.get("speaker_confirm_history")
    if not isinstance(history, list) or not history:
        raise HTTPException(status_code=404, detail="Nenhuma confirmação recente para desfazer.")

    receipt_idx = _find_confirm_receipt_index(history, receipt_id)
    receipt = history.pop(receipt_idx)
    segments = ai_data.get("segments", [])

    restored_segments = 0
    for prev in receipt.get("previous_segments") or []:
        idx = prev.get("index")
        if isinstance(idx, int) and 0 <= idx < len(segments):
            if prev.get("speaker") is None:
                segments[idx].pop("speaker", None)
            else:
                segments[idx]["speaker"] = prev["speaker"]
            if prev.get("cluster_tag") is None:
                segments[idx].pop("cluster_tag", None)
            else:
                segments[idx]["cluster_tag"] = prev["cluster_tag"]
            restored_segments += 1

    _restore_dict_snapshot(ai_data.get("speaker_samples"), receipt.get("previous_speaker_samples"))
    _restore_dict_snapshot(ai_data.get("speaker_mapping"), receipt.get("previous_speaker_mapping"))
    return receipt, restored_segments


def _rebuild_undone_friends(affected_friends: list[str]) -> list[str]:
    """Reconstrói embeddings dos perfis afetados em lote (ou individualmente se houver apenas um)."""
    if not affected_friends:
        return []
    if len(affected_friends) == 1:
        friend = affected_friends[0]
        try:
            _run_voice_rebuild_subprocess(friend_name=friend)
            return [friend]
        except Exception as e:
            print(f"[VOZES] Aviso ao reconstruir embeddings após desfazer ({friend}): {e}")
            return []

    try:
        rebuild_res = _run_voice_rebuild_subprocess(friend_names=affected_friends)
        rebuilt_list = rebuild_res.get("rebuilt_friends") if isinstance(rebuild_res, dict) else None
        if isinstance(rebuilt_list, list):
            return [str(f) for f in rebuilt_list if f]
        return list(affected_friends)
    except Exception as e:
        friends_label = ", ".join(affected_friends)
        print(f"[VOZES] Aviso ao reconstruir embeddings após desfazer ({friends_label}): {e}")
        return []


def _cleanup_and_rebuild_undone_samples(
    saved_files: list[dict[str, Any]] | None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Exclui amostras .wav da confirmação desfeita e reconstrói embeddings dos perfis afetados."""
    removed_files: list[dict[str, Any]] = []
    affected_friends_to_rebuild: list[str] = []
    seen_friends: set[str] = set()

    for rec in saved_files or []:
        raw_friend = str(rec.get("friend_name") or "")
        fnames = [str(f) for f in (rec.get("filenames") or []) if f]
        clean_friend = resolve_canonical_friend_name(raw_friend)
        if not clean_friend or not fnames:
            continue
        try:
            del_res = delete_voice_bank_samples(clean_friend, fnames)
        except (FileNotFoundError, ValueError):
            continue
        if del_res["deleted_files"]:
            removed_files.append(
                {
                    "friend_name": del_res["friend"],
                    "filenames": del_res["deleted_files"],
                }
            )
        if del_res["remaining_wavs"] > 0 and del_res["friend"] not in seen_friends:
            seen_friends.add(del_res["friend"])
            affected_friends_to_rebuild.append(del_res["friend"])

    rebuilt_friends = _rebuild_undone_friends(affected_friends_to_rebuild)
    return removed_files, rebuilt_friends


def _apply_speaker_assignments(
    video_id: int,
    raw_assignments: list[tuple[str, str]],
) -> dict[str, Any]:
    """
    Aplica uma ou mais confirmações de falantes em uma única operação,
    exportando .srt, regenerando prompts/descrição e gravando recibo de desfazer uma única vez.
    """
    validated = _validate_speaker_assignments(raw_assignments)
    _ensure_not_busy(video_id, "confirmar vozes neste vídeo")

    # Três fases sob RESTORE_RWLOCK compartilhado para nunca segurar o lock por vídeo
    # durante o subprocesso de voz (até 240s) nem manter get_video_lock e VOICE_BANK_LOCK juntos.
    with RESTORE_RWLOCK.read_lock():
        # Fase 1: valida o estado e captura os segmentos
        with get_video_lock(video_id):
            _ensure_not_busy(video_id, "confirmar vozes neste vídeo")
            video = get_video_by_id(video_id)
            if not video or "data" not in video:
                raise HTTPException(status_code=404, detail="Vídeo não encontrado")
            mkv_path, _ = _resolve_video_paths(video)
            snapshot_segments = [dict(seg) for seg in video["data"].get("segments", [])]

        # Fase 2: coleta as amostras de voz sem bloquear edições de transcrição
        with VOICE_BANK_LOCK:
            harvests = _harvest_speaker_samples(validated, mkv_path, snapshot_segments, video_id)

        # Fase 3: recarrega o estado atual e aplica a renomeação
        with get_video_lock(video_id):
            _ensure_not_busy(video_id, "confirmar vozes neste vídeo")
            video = get_video_by_id(video_id)
            if not video or "data" not in video:
                raise HTTPException(status_code=404, detail="Vídeo não encontrado")

            _, srt_path = _resolve_video_paths(video)
            receipt, confirmed_items, total_updated_segments, total_samples_saved = _mutate_video_for_confirmations(
                video["data"], validated, harvests
            )
            _persist_video_speaker_changes(
                video_id=video_id,
                video=video,
                srt_path=srt_path,
                busy_action_desc="confirmar vozes neste vídeo",
            )

    return {
        "receipt_id": receipt["id"],
        "confirmed": confirmed_items,
        "total_updated_segments": total_updated_segments,
        "total_samples_saved": total_samples_saved,
    }


@router.post("/api/speakers/confirm")
def confirm_speaker(req: SpeakerConfirmRequest):
    result = _apply_speaker_assignments(req.video_id, [(req.speaker_tag, req.friend_name)])
    item = result["confirmed"][0]
    return {
        "success": True,
        "receipt_id": result["receipt_id"],
        "friend_name": item["friend_name"],
        "updated_segments": item["updated_segments"],
        "harvest": item["harvest"],
        "harvest_ok": item["harvest_ok"],
        "harvest_error": item["harvest_error"],
    }


@router.post("/api/speakers/confirm-batch")
def confirm_speakers_batch(req: SpeakerBatchConfirmRequest):
    """Confirma múltiplos falantes em lote em uma única operação."""
    pairs = [(a.speaker_tag, a.friend_name) for a in (req.assignments or [])]
    result = _apply_speaker_assignments(req.video_id, pairs)
    return {
        "success": True,
        **result,
    }


@router.post("/api/speakers/undo")
def undo_speaker_confirmation(req: SpeakerUndoRequest):
    """
    Desfaz uma confirmação de falante (individual ou em lote):
    restaura rótulos de segmentos, speaker_samples, reexporta .srt, exclui os .wav coletados
    e reconstrói automaticamente os embeddings dos amigos afetados.
    """
    _ensure_no_active_process("desfazer confirmação de voz")
    _ensure_not_busy(req.video_id, "desfazer confirmação de voz")

    with RESTORE_RWLOCK.read_lock(), get_video_lock(req.video_id):
        _ensure_no_active_process("desfazer confirmação de voz")
        _ensure_not_busy(req.video_id, "desfazer confirmação de voz")

        video = get_video_by_id(req.video_id)
        if not video or "data" not in video:
            raise HTTPException(status_code=404, detail="Vídeo não encontrado")

        receipt, restored_segments = _pop_and_restore_confirm_receipt(video["data"], req.receipt_id)
        _, srt_path = _resolve_video_paths(video)
        _persist_video_speaker_changes(video_id=req.video_id, video=video, srt_path=srt_path)

    with RESTORE_RWLOCK.read_lock(), VOICE_BANK_LOCK:
        removed_files, rebuilt_friends = _cleanup_and_rebuild_undone_samples(receipt.get("saved_files"))

    return {
        "success": True,
        "receipt_id": receipt.get("id", ""),
        "restored_segments": restored_segments,
        "removed_files": removed_files,
        "rebuilt_friends": rebuilt_friends,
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
                max_samples=3,
                video_id=video_id,
            )
        except Exception as e:
            raise api_errors.api_error(
                500,
                e,
                fallback_code="erro_banco_vozes",
                log_label="harvest_host_samples",
            )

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
            raise api_errors.api_error(
                500,
                e,
                fallback_code="erro_banco_vozes",
                log_label="rebuild_voice_bank",
            )

    return {
        "success": True,
        "rebuild": rebuild_res,
        "known_friends": list_known_voice_names(exclude_host=False),
    }


class VoiceBankCleanupRequest(BaseModel):
    friend_name: str
    filenames: list[str] | None = None


class VoiceBankDeleteSamplesRequest(BaseModel):
    friend_name: str
    filenames: list[str]


class VoiceProfileRenameRequest(BaseModel):
    old_name: str
    new_name: str


class VoiceProfileMergeRequest(BaseModel):
    source_name: str
    target_name: str


def _raise_if_windows_lock_error(exc: OSError, action_label: str) -> None:
    """Converte erros de bloqueio de arquivo/pasta no Windows em HTTP 409 com orientação clara."""
    if isinstance(exc, PermissionError) or is_windows_lock_error(exc):
        raise HTTPException(
            status_code=409,
            detail=(
                f"Não foi possível {action_label} porque um arquivo ou pasta do Banco de Vozes "
                "está em uso no Windows. Pause o áudio no painel, feche a pasta no Explorador "
                "de Arquivos e tente novamente."
            ),
        ) from exc


def _build_plan_update(
    *,
    updated_friends: list[dict[str, Any]] | None = None,
    removed_friends: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "updated_friends": list(updated_friends or []),
        "removed_friends": list(removed_friends or []),
    }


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
        except OSError as e:
            _raise_if_windows_lock_error(e, "limpar amostras de voz")
            raise

    remaining_plan = cleanup_res.get("remaining_plan") if isinstance(cleanup_res, dict) else None
    updated_friends = [remaining_plan] if isinstance(remaining_plan, dict) else []

    return {
        "success": True,
        "cleanup": cleanup_res,
        "plan_update": _build_plan_update(updated_friends=updated_friends),
    }


@router.get("/api/speakers/bank/{friend_name}/sample/{filename:path}")
def get_voice_bank_sample(friend_name: str, filename: str):
    """Serve um arquivo .wav salvo em vozes_amigos/<friend_name>/<filename> para audição em linha."""
    clean_friend = resolve_canonical_friend_name(friend_name)
    if not clean_friend:
        raise HTTPException(status_code=400, detail="Nome de perfil inválido.")
    try:
        clean_file = _validate_wav_filename(filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    bank_dir = vb.VOICE_BANK_DIR.resolve()
    friend_dir = (vb.VOICE_BANK_DIR / clean_friend).resolve()
    if friend_dir.parent != bank_dir or not friend_dir.is_dir():
        raise HTTPException(status_code=404, detail=f"Perfil '{clean_friend}' não encontrado.")

    candidate = (friend_dir / clean_file).resolve()
    if candidate.parent != friend_dir:
        raise HTTPException(status_code=400, detail="Caminho de arquivo inválido.")
    if not candidate.is_file():
        raise HTTPException(status_code=404, detail=f"Amostra '{clean_file}' não encontrada.")

    return FileResponse(str(candidate), media_type="audio/wav", filename=candidate.name)


@router.post("/api/speakers/bank/delete-samples")
def delete_voice_bank_samples_route(req: VoiceBankDeleteSamplesRequest):
    """
    Exclui quaisquer amostras .wav selecionadas (inclusive mantidas) da pasta de um amigo
    e reconstrói automaticamente embedding.npy e embeddings_bank.npy daquele perfil.
    """
    _ensure_no_active_process("excluir amostras de voz")

    clean_friend = resolve_canonical_friend_name(req.friend_name)
    if not clean_friend:
        raise HTTPException(status_code=400, detail="Informe uma pasta de amigo válida.")

    with RESTORE_RWLOCK.read_lock(), VOICE_BANK_LOCK:
        _ensure_no_active_process("excluir amostras de voz")
        try:
            del_res = delete_voice_bank_samples(
                friend_name=clean_friend,
                filenames=req.filenames,
            )
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except OSError as e:
            _raise_if_windows_lock_error(e, "excluir amostras de voz")
            raise

        rebuild_res: dict[str, Any] = {}
        if del_res["deleted_count"] > 0 and del_res["remaining_wavs"] > 0:
            try:
                rebuild_res = _run_voice_rebuild_subprocess(friend_name=del_res["friend"])
            except Exception as e:
                raise api_errors.api_error(
                    500,
                    e,
                    prefix="Amostras excluídas, mas erro ao atualizar o banco de vozes.",
                    fallback_code="erro_banco_vozes",
                    log_label="delete_voice_bank_samples",
                )

    scoped_plan = plan_voice_bank_cleanup(friend_name=del_res["friend"])
    updated_friends = scoped_plan.get("friends", []) if isinstance(scoped_plan, dict) else []

    return {
        "success": True,
        "deleted": del_res,
        "rebuild": rebuild_res,
        "plan_update": _build_plan_update(updated_friends=updated_friends),
        "known_friends": list_known_voice_names(exclude_host=False),
    }


@router.post("/api/speakers/profiles/rename")
def rename_voice_profile_route(req: VoiceProfileRenameRequest):
    """Renomeia uma pasta de perfil em vozes_amigos/."""
    _ensure_no_active_process("renomear perfil de voz")

    with RESTORE_RWLOCK.read_lock(), VOICE_BANK_LOCK:
        _ensure_no_active_process("renomear perfil de voz")
        try:
            res = rename_voice_profile(req.old_name, req.new_name)
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except FileExistsError as e:
            raise HTTPException(status_code=409, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except OSError as e:
            _raise_if_windows_lock_error(e, "renomear o perfil de voz")
            raise

    scoped_plan = plan_voice_bank_cleanup(friend_name=res["new_name"])
    updated_friends = scoped_plan.get("friends", []) if isinstance(scoped_plan, dict) else []
    removed_friends = [res["old_name"]] if res["old_name"] != res["new_name"] else []

    return {
        "success": True,
        "profile": res,
        "plan_update": _build_plan_update(
            updated_friends=updated_friends,
            removed_friends=removed_friends,
        ),
        "known_friends": list_known_voice_names(exclude_host=False),
    }


@router.post("/api/speakers/profiles/merge")
def merge_voice_profiles_route(req: VoiceProfileMergeRequest):
    """Mescla amostras de um perfil em outro e reconstrói automaticamente os embeddings do destino."""
    _ensure_no_active_process("mesclar perfis de voz")

    with RESTORE_RWLOCK.read_lock(), VOICE_BANK_LOCK:
        _ensure_no_active_process("mesclar perfis de voz")
        try:
            res = merge_voice_profiles(req.source_name, req.target_name)
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except OSError as e:
            _raise_if_windows_lock_error(e, "mesclar os perfis de voz")
            raise

        rebuild_res: dict[str, Any] = {}
        if res["total_target_wavs"] > 0:
            try:
                rebuild_res = _run_voice_rebuild_subprocess(friend_name=res["target_name"])
            except Exception as e:
                raise api_errors.api_error(
                    500,
                    e,
                    prefix="Perfis mesclados, mas erro ao atualizar o banco de vozes.",
                    fallback_code="erro_banco_vozes",
                    log_label="merge_voice_profiles",
                )

    scoped_plan = plan_voice_bank_cleanup(friend_name=res["target_name"])
    updated_friends = scoped_plan.get("friends", []) if isinstance(scoped_plan, dict) else []

    return {
        "success": True,
        "merge": res,
        "rebuild": rebuild_res,
        "plan_update": _build_plan_update(
            updated_friends=updated_friends,
            removed_friends=[res["source_name"]],
        ),
        "known_friends": list_known_voice_names(exclude_host=False),
    }


@router.delete("/api/speakers/profiles/{friend_name:path}")
def delete_voice_profile_route(friend_name: str):
    """Exclui definitivamente a pasta de um perfil em vozes_amigos/."""
    _ensure_no_active_process("excluir perfil de voz")

    with RESTORE_RWLOCK.read_lock(), VOICE_BANK_LOCK:
        _ensure_no_active_process("excluir perfil de voz")
        try:
            res = delete_voice_profile(friend_name)
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except OSError as e:
            _raise_if_windows_lock_error(e, "excluir o perfil de voz")
            raise

    return {
        "success": True,
        "deleted": res,
        "plan_update": _build_plan_update(removed_friends=[res["friend"]]),
        "known_friends": list_known_voice_names(exclude_host=False),
    }
