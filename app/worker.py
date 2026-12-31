import argparse
from collections.abc import Callable
from datetime import datetime
import math
import os
from pathlib import Path
import shutil
import sys
import time
import traceback
from typing import Any

# Garantir UTF-8 no Windows
os.environ["PYTHONIOENCODING"] = "utf-8"

from app import crash_capture
from app.config import DATABASE_DIR, LOGS_DIR, TEMP_DIR, LEGACY_TEMP_DIR, OBS_RECORDINGS_DIR, GROUP_NAME
from app.database import (
    get_video_by_id,
    get_all_videos,
    get_job_by_id,
    update_video_progress,
    update_job_step,
    finish_job_record,
    save_video_result,
    save_video_transcription_checkpoint,
    has_video_data,
    get_setting,
    set_video_audio_normalized,
    reset_video_status,
    update_video_game_and_context,
)
from app.lossless_media import (
    normalize_mkv_audio_lossless,
    inspect_mkv_audio_norm,
    prepare_single_pass_norm,
    finalize_normalized_mkv,
)
from app.mosaic_generator import generate_video_mosaic
from app.extra_mosaics import ensure_extra_mosaics
from app.ai.validator import probe_video_format
from app.ai.highlight_check import check_highlights
from app.ai.ranking import rank_highlights
from app.ai.ollama import OllamaProvider
from app.ai.tokens import explain_ai_failure, warn_if_over_limit
from app.transcription.pipeline import run_transcription_pipeline
from app.voice_bank import list_known_voice_names
from app.model_catalog import DEFAULT_GOOGLE_MODEL, DEFAULT_NVIDIA_MODEL
from app.ai.prompt import format_transcript_for_ai
from app.ai.gemini import analyze_with_google_gemini
from app.ai.nvidia import analyze_with_nvidia_nim
from app.ai.youtube import build_youtube_description


class TimestampedLogWriter:
    def __init__(self, log_path: Path, orig_stream):
        self.log_file = open(log_path, "a", encoding="utf-8", buffering=1, errors="replace")
        self.orig_stream = orig_stream
        self._at_line_start = True

    def write(self, data: str):
        if not data:
            return 0
        ts = datetime.now().strftime("%H:%M:%S")
        out_chunks = []
        for ch in data:
            if self._at_line_start and ch not in ("\r", "\n"):
                out_chunks.append(f"[{ts}] ")
                self._at_line_start = False
            out_chunks.append(ch)
            if ch == "\n":
                self._at_line_start = True
        formatted = "".join(out_chunks)
        try:
            self.log_file.write(formatted)
            self.log_file.flush()
        except Exception:
            pass
        if self.orig_stream:
            try:
                self.orig_stream.write(formatted)
                self.orig_stream.flush()
            except Exception:
                pass
        return len(data)

    def flush(self):
        try:
            self.log_file.flush()
        except Exception:
            pass
        if self.orig_stream:
            try:
                self.orig_stream.flush()
            except Exception:
                pass

    def close(self):
        try:
            self.log_file.close()
        except Exception:
            pass


ReportFn = Callable[[str, float], None]


def _resolve_temp_job_dir(video_id: int) -> Path:
    temp_job_dir = TEMP_DIR / f"video_{video_id}_work"
    legacy_job_dir = LEGACY_TEMP_DIR / f"video_{video_id}_work"
    has_current = (
        (temp_job_dir / "whisper_checkpoint.jsonl").exists()
        or (temp_job_dir / "whisper_checkpoint.json").exists()
        or (temp_job_dir / "transcription_checkpoint.json").exists()
    )
    has_legacy = (
        (legacy_job_dir / "whisper_checkpoint.jsonl").exists()
        or (legacy_job_dir / "whisper_checkpoint.json").exists()
        or (legacy_job_dir / "transcription_checkpoint.json").exists()
    )
    if not has_current and has_legacy:
        return legacy_job_dir
    return temp_job_dir


def _load_video_and_path(video_id: int, include_data: bool = False) -> tuple[dict[str, Any], Path]:
    video = get_video_by_id(video_id, include_data=include_data)
    if not video:
        raise RuntimeError(f"Vídeo #{video_id} não encontrado no banco de dados.")
    mkv_path = Path(video["file_path"])
    if not mkv_path.exists():
        raise RuntimeError(f"Arquivo MKV não encontrado no disco: {mkv_path}")
    return video, mkv_path


def _run_normalize_audio(job_id: int, video_id: int, t_start: float, report: ReportFn) -> None:
    _video, mkv_path = _load_video_and_path(video_id)
    had_data = has_video_data(video_id)
    res = normalize_mkv_audio_lossless(mkv_path, progress_callback=report, force=False)
    if not res.get("success"):
        raise RuntimeError(res.get("error", "Falha ao normalizar áudio do MKV."))

    set_video_audio_normalized(
        video_id,
        normalized=True,
        size_gb=res.get("size_gb"),
        mtime=res.get("mtime"),
    )
    total_elapsed = time.time() - t_start
    if res.get("skipped"):
        done_msg = f"Áudio já estava normalizado ({res.get('norm_tag', 'YouTube Gold')})!"
    else:
        done_msg = f"Áudio YouTube Gold normalizado em {int(total_elapsed // 60)}m {int(total_elapsed % 60)}s! (Vídeo 100% lossless)"

    reset_video_status(video_id, done_msg, restore_completed=had_data)
    finish_job_record(job_id, status="completed", last_step=done_msg)
    print("========================================================================", flush=True)
    print(f"✅ [SUCESSO] {done_msg}", flush=True)
    print("========================================================================", flush=True)


_ETA_MIN_ELAPSED_SEC = 15.0
_ETA_MIN_PROGRESS_DELTA = 0.02
_ETA_EMA_ALPHA = 0.25
_ETA_MAX_SEC = 24.0 * 3600.0
_ETA_STALL_TIMEOUT_SEC = 90.0


class _EtaEstimator:
    """Estima tempo restante (em segundos) a partir de amostras (timestamp, pct) com suavização EMA."""

    def __init__(
        self,
        *,
        alpha: float = _ETA_EMA_ALPHA,
        min_elapsed_sec: float = _ETA_MIN_ELAPSED_SEC,
        min_progress_delta: float = _ETA_MIN_PROGRESS_DELTA,
        max_eta_sec: float = _ETA_MAX_SEC,
        stall_timeout_sec: float = _ETA_STALL_TIMEOUT_SEC,
    ):
        self._alpha = alpha
        self._min_elapsed_sec = min_elapsed_sec
        self._min_progress_delta = min_progress_delta
        self._max_eta_sec = max_eta_sec
        self._stall_timeout_sec = stall_timeout_sec
        self.reset()

    def reset(self) -> None:
        self._window_start: float | None = None
        self._base_pct: float | None = None
        self._last_ts: float | None = None
        self._last_pct: float | None = None
        self._last_advance_ts: float | None = None
        self._ema_rate: float | None = None

    def update(self, pct: float, msg: str = "", *, now: float | None = None) -> float | None:
        if (msg or "").startswith("⏸️ Pausado"):
            self.reset()
            return None

        if not isinstance(pct, (int, float)) or not math.isfinite(pct):
            return None

        pct_val = max(0.0, float(pct))
        if pct_val >= 1.0:
            return None

        ts = time.monotonic() if now is None else float(now)

        if self._window_start is None or self._base_pct is None or pct_val < self._base_pct:
            self._window_start = ts
            self._base_pct = pct_val
            self._last_ts = ts
            self._last_pct = pct_val
            self._last_advance_ts = ts
            self._ema_rate = None
            return None

        assert self._last_ts is not None
        assert self._last_pct is not None
        assert self._last_advance_ts is not None

        if pct_val > self._last_pct:
            dt = ts - self._last_ts
            if dt > 0:
                inst_rate = (pct_val - self._last_pct) / dt
                if self._ema_rate is None:
                    elapsed_win = ts - self._window_start
                    self._ema_rate = (pct_val - self._base_pct) / elapsed_win if elapsed_win > 0 else inst_rate
                else:
                    self._ema_rate = self._alpha * inst_rate + (1.0 - self._alpha) * self._ema_rate
                self._last_ts = ts
            self._last_pct = pct_val
            self._last_advance_ts = ts

        if (ts - self._last_advance_ts) > self._stall_timeout_sec:
            self._ema_rate = None
            return None

        if (ts - self._window_start) < self._min_elapsed_sec:
            return None

        if (pct_val - self._base_pct) < self._min_progress_delta:
            return None

        if self._ema_rate is None or self._ema_rate <= 0:
            return None

        eta = min((1.0 - pct_val) / self._ema_rate, self._max_eta_sec)
        return round(eta, 1) if eta > 0 else None


def _persist_job_step(job_id: int, msg: str, pct: float, eta_sec: float | None) -> None:
    if eta_sec is None:
        update_job_step(job_id, msg, pct)
    else:
        update_job_step(job_id, msg, pct, eta_sec=eta_sec)


def _normalize_batch_item(
    job_id: int,
    idx: int,
    total: int,
    video: dict[str, Any],
    eta_estimator: _EtaEstimator | None = None,
) -> tuple[str, str | None]:
    vid = video["id"]
    vpath = Path(video["file_path"])
    vname = video["filename"]
    base_pct = (idx - 1) / float(total)
    span_pct = 1.0 / float(total)

    if not vpath.exists():
        print(f"[AUDIO LOTE] ({idx}/{total}) Arquivo ausente, pulando: {vname}", flush=True)
        return "skipped", None

    if vpath.suffix.lower() != ".mkv":
        print(f"[AUDIO LOTE] ({idx}/{total}) Formato sem ajuste de volume (só MKV), pulando: {vname}", flush=True)
        return "skipped", None

    # Checagem rápida de tag já normalizada
    try:
        info = inspect_mkv_audio_norm(vpath)
    except Exception as insp_err:
        msg_e = f"{vname}: {insp_err}"
        print(f"[AUDIO LOTE] ({idx}/{total}) ⚠️ Erro ao ler arquivo (pulado): {msg_e}", flush=True)
        return "error", msg_e

    if info.get("is_normalized"):
        set_video_audio_normalized(vid, normalized=True)
        print(f"[AUDIO LOTE] ({idx}/{total}) ✅ Já normalizado, pulando: {vname}", flush=True)
        step_msg = f"[{idx}/{total}] Já normalizado: {vname}"
        step_pct = min(0.99, idx / float(total))
        eta_sec = eta_estimator.update(step_pct, step_msg) if eta_estimator else None
        _persist_job_step(job_id, step_msg, step_pct, eta_sec)
        return "skipped", None

    had_data = has_video_data(vid)
    print(f"\n[AUDIO LOTE] ({idx}/{total}) 🔊 Normalizando: {vname} ({video.get('size_gb', 0)} GB)", flush=True)
    update_video_progress(vid, f"Lote [{idx}/{total}]: Normalizando áudio YouTube Gold...", 0.05, "processing")

    def batch_cb(sub_msg: str, sub_pct: float, _vid=vid, _idx=idx, _vname=vname, _base=base_pct, _span=span_pct):
        update_video_progress(_vid, f"Lote [{_idx}/{total}]: {sub_msg}", sub_pct, "processing")
        step_msg = f"[{_idx}/{total}] {_vname} — {sub_msg}"
        step_pct = min(0.99, _base + sub_pct * _span)
        eta_sec = eta_estimator.update(step_pct, step_msg) if eta_estimator else None
        _persist_job_step(job_id, step_msg, step_pct, eta_sec)

    res = normalize_mkv_audio_lossless(vpath, progress_callback=batch_cb, force=False, orig_info=info)
    if res.get("success"):
        set_video_audio_normalized(vid, normalized=True, size_gb=res.get("size_gb"), mtime=res.get("mtime"))
        reset_video_status(vid, "Áudio YouTube Gold normalizado (100% lossless)!", restore_completed=had_data)
        return ("skipped" if res.get("skipped") else "ok"), None

    err_txt = res.get("error", "Erro desconhecido")
    print(f"[AUDIO LOTE] ({idx}/{total}) ❌ Falha em {vname}: {err_txt}", flush=True)
    reset_video_status(vid, f"Aviso na normalização de áudio: {err_txt[:140]}", restore_completed=had_data)
    return "error", f"{vname}: {err_txt}"


def _run_normalize_batch(job_id: int, t_start: float) -> None:
    videos = get_all_videos()
    total = len(videos)
    if total == 0:
        done_msg = f"Nenhum vídeo encontrado em {OBS_RECORDINGS_DIR}."
        finish_job_record(job_id, status="completed", last_step=done_msg)
        return

    print(f"[AUDIO LOTE] Iniciando varredura e normalização em lote de {total} vídeo(s)...", flush=True)
    ok_count = 0
    skipped_count = 0
    err_list: list[str] = []
    eta_estimator = _EtaEstimator()

    for idx, video in enumerate(videos, 1):
        status, err_msg = _normalize_batch_item(job_id, idx, total, video, eta_estimator=eta_estimator)
        if status == "ok":
            ok_count += 1
        elif status == "skipped":
            skipped_count += 1
        elif err_msg:
            err_list.append(err_msg)

    total_elapsed = time.time() - t_start
    done_msg = (
        f"Lote concluído em {int(total_elapsed // 60)}m {int(total_elapsed % 60)}s! "
        f"Normalizados: {ok_count} | Já prontos/pulados: {skipped_count} | Avisos/Erros: {len(err_list)}"
    )
    print("========================================================================", flush=True)
    print(f"✅ [SUCESSO] {done_msg}", flush=True)
    if err_list:
        print("[AVISO] Arquivos com erro/bloqueio (demais foram concluídos):", flush=True)
        for e_item in err_list:
            print(f"  - {e_item}", flush=True)
    print("========================================================================", flush=True)
    finish_job_record(job_id, status="completed", last_step=done_msg, error_detail="; ".join(err_list)[:500])


def _prepare_single_pass_audio(mkv_path: Path) -> tuple[dict[str, Any], Path | None, float | None]:
    single_pass_prep = prepare_single_pass_norm(mkv_path)
    if single_pass_prep.get("should_run"):
        print(
            "[AUDIO NORM] ⚡ Passada Única ativada: o MKV YouTube Gold será gerado "
            "EM PARALELO durante a extração do Whisper (zero reprocessamento no final)!",
            flush=True,
        )
        return single_pass_prep, single_pass_prep["temp_mkv"], time.time()
    if single_pass_prep.get("already_normalized"):
        print("[AUDIO NORM] ✅ Vídeo já está normalizado (YouTube Gold); etapa de áudio será pulada.", flush=True)
    else:
        print(
            f"[AUDIO NORM] ⚠️ Passada Única indisponível ({single_pass_prep.get('error', 'motivo desconhecido')}); "
            f"seguindo com a transcrição normalmente.",
            flush=True,
        )
    return single_pass_prep, None, None


def _reapply_manual_subtitle_edits(video_id: int, segments: list[dict[str, Any]], srt_path: Path) -> None:
    try:  # reaplica correções manuais da legenda (A6) feitas numa transcrição anterior
        from app.transcription.edits import load_edits, reapply_edits, save_edits
        from app.transcription.srt import export_srt_file as _export_srt

        saved_edits = load_edits(video_id)
        if not saved_edits:
            return
        applied, updated_edits = reapply_edits(segments, saved_edits)
        if updated_edits != saved_edits:
            save_edits(video_id, updated_edits)
        if applied:
            _export_srt(segments, srt_path)
    except Exception as e:
        print(f"[LEGENDA] Não foi possível reaplicar as correções manuais: {e}", flush=True)


def _prepare_video_inputs(
    *,
    mode: str,
    video_id: int,
    video: dict[str, Any],
    mkv_path: Path,
    mosaic_jpg: Path,
    srt_path: Path,
    temp_job_dir: Path,
    effective_game: str,
    effective_context: str,
    normalize_audio: bool,
    separate_tracks: bool | None,
    report: ReportFn,
) -> dict[str, Any]:
    if mode == "ai_only":
        existing_data = video.get("data") or {}
        segments = existing_data.get("segments") or []
        if not segments:
            raise RuntimeError(
                "Este vídeo ainda não possui transcrição salva. Execute o Processamento Completo primeiro."
            )
        if not mosaic_jpg.exists():
            report("Gerando Mosaico Visual 4x4 (16 cenas HD)...", 0.20)
            generate_video_mosaic(mkv_path, mosaic_jpg)
        return {
            "segments": segments,
            "hype_scores": existing_data.get("hype_scores") or [],
            "speaker_samples": existing_data.get("speaker_samples") or {},
            "duration_sec": video.get("duration_sec") or 0.0,
            "single_pass_prep": None,
            "single_pass_norm_mkv": None,
            "single_pass_t0": None,
        }

    # 1. Gerar Mosaico Visual 4x4 (reaproveita se já gerado em checkpoint anterior)
    has_prior_ckpt = (temp_job_dir / "extract_meta.json").exists() or (
        temp_job_dir / "transcription_checkpoint.json"
    ).exists()
    if mosaic_jpg.exists() and has_prior_ckpt:
        print(f"[CHECKPOINT] Reaproveitando Mosaico Visual existente ({mosaic_jpg.name})!", flush=True)
    else:
        report("Etapa 1/4: Gerando Mosaico Visual 4x4 (16 cenas HD)...", 0.04)
        print(f"[MOSAICO] Extraindo 16 frames HD distribuídos de '{mkv_path.name}'...", flush=True)
        generate_video_mosaic(mkv_path, mosaic_jpg)

    # 1.5 Preparar Passada Única de normalização de áudio (evita reler/reprocessar o MKV no final!)
    single_pass_prep = None
    norm_output_target = None
    single_pass_t0 = None
    if normalize_audio:
        single_pass_prep, norm_output_target, single_pass_t0 = _prepare_single_pass_audio(mkv_path)

    single_pass_has_original_backup = bool(
        ((single_pass_prep or {}).get("orig_info") or {}).get("has_original_backup", False)
    )

    # 2. Transcrição Completa + Telemetria + Vozes (+ Normalização em Passada Única se ativa)
    temp_job_dir.mkdir(parents=True, exist_ok=True)
    source_info = single_pass_prep.get("orig_info") if isinstance(single_pass_prep, dict) else None
    trans_res = run_transcription_pipeline(
        mkv_path,
        temp_job_dir,
        srt_path,
        progress_callback=report,
        manual_game=effective_game,
        extra_context=effective_context,
        norm_output_mkv=norm_output_target,
        separate_tracks=separate_tracks,
        source_info=source_info,
        has_original_backup=single_pass_has_original_backup,
    )
    segments = trans_res["segments"]
    _reapply_manual_subtitle_edits(video_id, segments, srt_path)
    single_pass_norm_mkv = Path(trans_res["single_pass_norm_mkv"]) if trans_res.get("single_pass_norm_mkv") else None
    return {
        "segments": segments,
        "hype_scores": trans_res["hype_scores"],
        "speaker_samples": trans_res["speaker_samples"],
        "duration_sec": trans_res["duration"],
        "single_pass_prep": single_pass_prep,
        "single_pass_norm_mkv": single_pass_norm_mkv,
        "single_pass_t0": single_pass_t0,
    }


def _run_ai_analysis(
    *,
    engine: str,
    mode: str,
    custom_model: str,
    transcript_for_ai: str,
    mosaic_jpg: Path,
    extra_mosaics: list[Path],
    duration_sec: float,
    report: ReportFn,
    ai_data: dict[str, Any],
) -> None:
    if engine not in ("gemini", "nvidia", "ollama"):
        print("[IA CLAUDE WEB] Pacote de prompt preparado para cópia manual no Claude Web!", flush=True)
        return

    mosaic_count = 1 + len(extra_mosaics)
    missing_key_msg = ""
    check_tokens = False
    use_limit_hint = False

    if engine == "gemini":
        api_key = get_setting("google_api_key", "")
        model_name = custom_model or get_setting("google_model", DEFAULT_GOOGLE_MODEL)
        label = f"IA Gemini ({model_name})"
        if not api_key:
            missing_key_msg = (
                "Chave da API Google Gemini não configurada. Legenda .SRT gerada; configure a chave ou use Claude Web."
            )
        check_tokens = True
        use_limit_hint = True

        def invoke_ai() -> dict[str, Any]:
            return analyze_with_google_gemini(
                api_key,
                transcript_for_ai,
                mosaic_jpg_path=mosaic_jpg,
                model_name=model_name,
                duration_sec=duration_sec,
                progress_callback=report,
                extra_mosaic_paths=extra_mosaics,
            )

    elif engine == "nvidia":
        api_key = get_setting("nvidia_api_key", "")
        model_name = custom_model or get_setting("nvidia_model", DEFAULT_NVIDIA_MODEL)
        label = f"IA NVIDIA ({model_name})"
        if not api_key:
            missing_key_msg = (
                "Chave da API NVIDIA NIM não configurada. Legenda .SRT gerada; configure a chave ou use Claude Web."
            )
        check_tokens = True
        use_limit_hint = True

        def invoke_ai() -> dict[str, Any]:
            return analyze_with_nvidia_nim(
                api_key,
                transcript_for_ai,
                model_name=model_name,
                duration_sec=duration_sec,
                progress_callback=report,
            )

    else:
        model_name = custom_model or get_setting("ollama_model", "")
        label = f"IA local Ollama ({model_name or 'sem modelo'})"

        def invoke_ai() -> dict[str, Any]:
            return OllamaProvider(model_name).analyze(
                transcript_for_ai,
                duration_sec=duration_sec,
                progress_callback=report,
            )

    if missing_key_msg:
        print(f"[AVISO IA] {missing_key_msg}", flush=True)
        ai_data["ai_warning"] = missing_key_msg
        return

    if check_tokens:
        aviso_limite = (
            warn_if_over_limit(transcript_for_ai, engine, model_name, mosaic_count=mosaic_count)
            if engine == "gemini"
            else warn_if_over_limit(transcript_for_ai, engine, model_name)
        )
        if aviso_limite:
            print(aviso_limite, flush=True)

    try:
        ai_res = invoke_ai()
        ai_data.update(ai_res)
        ai_data["ai_warning"] = ""
    except Exception as ai_err:
        hint = (
            explain_ai_failure(str(ai_err), transcript_for_ai, engine, model_name, mosaic_count=mosaic_count)
            if use_limit_hint
            else ""
        )
        hint_suffix = f" {hint}" if hint else ""
        err_txt = f"Falha na etapa da {label}: {ai_err}{hint_suffix}"
        print(f"[AVISO IA] {err_txt}", flush=True)
        if mode == "ai_only":
            raise RuntimeError(err_txt) from ai_err
        ai_data["ai_warning"] = err_txt


def _finalize_post_ai_audio(
    *,
    video_id: int,
    mkv_path: Path,
    single_pass_prep: dict[str, Any] | None,
    single_pass_norm_mkv: Path | None,
    single_pass_t0: float | None,
    report: ReportFn,
) -> str:
    def _norm_cb(sub_msg: str, sub_pct: float):
        mapped_pct = 0.95 + min(0.04, float(sub_pct) * 0.04)
        report(f"Áudio YouTube Gold: {sub_msg}", mapped_pct)

    if single_pass_prep and single_pass_prep.get("already_normalized"):
        set_video_audio_normalized(video_id, normalized=True)
        print("[AUDIO NORM] ✅ Vídeo já estava normalizado (YouTube Gold); etapa pulada automaticamente.", flush=True)
        return " | Áudio já normalizado"

    if single_pass_norm_mkv and single_pass_norm_mkv.exists():
        print(
            "\n[AUDIO NORM] ⚡ Passada Única concluída em paralelo! Validando e substituindo MKV instantaneamente...",
            flush=True,
        )
        report("Validando e aplicando MKV YouTube Gold (Passada Única)...", 0.96)
        norm_res = finalize_normalized_mkv(
            mkv_path=mkv_path,
            temp_mkv=single_pass_norm_mkv,
            orig_info=single_pass_prep.get("orig_info") if single_pass_prep else None,
            orig_size=single_pass_prep.get("orig_size") if single_pass_prep else None,
            orig_atime=single_pass_prep.get("orig_atime") if single_pass_prep else None,
            orig_mtime=single_pass_prep.get("orig_mtime") if single_pass_prep else None,
            t_start=single_pass_t0,
            progress_callback=_norm_cb,
        )
        if norm_res.get("success"):
            set_video_audio_normalized(
                video_id,
                normalized=True,
                size_gb=norm_res.get("size_gb"),
                mtime=norm_res.get("mtime"),
            )
            return " | Áudio YouTube Gold (Passada Única)"
        norm_err = norm_res.get("error", "Falha desconhecida")
        print(
            f"[AUDIO NORM] ⚠️ Validação da Passada Única falhou (transcrição e IA preservadas): {norm_err}", flush=True
        )
        return f" | Aviso áudio: {norm_err[:80]}"

    if single_pass_prep and not single_pass_prep.get("should_run") and single_pass_prep.get("error"):
        norm_err = single_pass_prep["error"]
        print(f"[AUDIO NORM] ⚠️ Normalização pulada (transcrição e IA preservadas): {norm_err}", flush=True)
        return f" | Aviso áudio: {norm_err[:80]}"

    # Fallback (ex.: transcrição reaproveitada de checkpoint anterior onde o FFmpeg não rodou novamente)
    print(
        "\n[AUDIO NORM] Transcrição reaproveitada de checkpoint; executando normalização YouTube Gold (vídeo 100% lossless)...",
        flush=True,
    )
    report("Etapa Opcional: Normalizando áudio YouTube Gold (vídeo 100% lossless)...", 0.95)
    norm_res = normalize_mkv_audio_lossless(mkv_path, progress_callback=_norm_cb, force=False)
    if norm_res.get("success"):
        set_video_audio_normalized(
            video_id,
            normalized=True,
            size_gb=norm_res.get("size_gb"),
            mtime=norm_res.get("mtime"),
        )
        if norm_res.get("skipped"):
            print(
                "[AUDIO NORM] ✅ Vídeo já estava normalizado (YouTube Gold); etapa pulada automaticamente.", flush=True
            )
            return " | Áudio já normalizado"
        return " | Áudio YouTube Gold normalizado"

    norm_err = norm_res.get("error", "Falha desconhecida")
    print(f"[AUDIO NORM] ⚠️ Normalização opcional não concluída (transcrição e IA preservadas): {norm_err}", flush=True)
    return f" | Aviso áudio: {norm_err[:80]}"


def _run_video_pipeline(
    *,
    job_id: int,
    video_id: int,
    mode: str,
    manual_game: str,
    engine: str,
    custom_model: str,
    extra_context: str,
    normalize_audio: bool,
    separate_tracks: bool | None,
    temp_job_dir: Path,
    t_start: float,
    report: ReportFn,
) -> None:
    video, mkv_path = _load_video_and_path(video_id, include_data=(mode == "ai_only"))

    mosaics_dir = DATABASE_DIR / "mosaics"
    mosaics_dir.mkdir(parents=True, exist_ok=True)
    mosaic_jpg = mosaics_dir / f"{video_id}_mosaic.jpg"
    srt_path = mkv_path.with_suffix(".srt")

    clean_game = (manual_game or "").strip()
    clean_ctx = (extra_context or "").strip()
    effective_game = clean_game or (video.get("game_name") or "").strip()
    effective_context = clean_ctx or (video.get("session_context") or "").strip()
    if clean_game or clean_ctx:
        update_video_game_and_context(
            video_id=video_id,
            game_name=clean_game or None,
            session_context=clean_ctx or None,
            save_default_context=bool(clean_game and clean_ctx),
        )

    inputs = _prepare_video_inputs(
        mode=mode,
        video_id=video_id,
        video=video,
        mkv_path=mkv_path,
        mosaic_jpg=mosaic_jpg,
        srt_path=srt_path,
        temp_job_dir=temp_job_dir,
        effective_game=effective_game,
        effective_context=effective_context,
        normalize_audio=normalize_audio,
        separate_tracks=separate_tracks,
        report=report,
    )
    segments = inputs["segments"]
    hype_scores = inputs["hype_scores"]
    speaker_samples = inputs["speaker_samples"]
    duration_sec = inputs["duration_sec"]

    # 3. Preparar prompt e SALVAR CHECKPOINT NO SQLITE ANTES DA API DA IA
    known_friends = list_known_voice_names(exclude_host=False)
    transcript_for_ai = format_transcript_for_ai(
        segments,
        hype_scores,
        manual_game=effective_game,
        known_friends=known_friends,
        extra_context=effective_context,
    )

    ai_data: dict[str, Any] = {
        "main_game": manual_game or video.get("game_name") or "Gameplay",
        "other_games": [],
        "title_options": [f"{manual_game or GROUP_NAME} - Sessão com Amigos no Discord ({mkv_path.stem})"],
        "session_summary": "Sessão gravada com amigos no Discord.",
        "chapters": [{"timestamp": "00:00:00", "title": "Início da Gravação"}],
        "topics": [],
        "highlights": [],
        "speaker_mapping": {},
        "ai_warning": "",
        "raw_transcript_prompt": transcript_for_ai,
        "speaker_samples": speaker_samples,
        "segments": segments,
        "hype_scores": hype_scores,
        "video_info": probe_video_format(mkv_path),
    }
    ai_data["youtube_description"] = build_youtube_description(ai_data)

    if mode != "ai_only":
        save_video_transcription_checkpoint(
            video_id=video_id,
            game_name=ai_data["main_game"],
            duration=duration_sec,
            mosaic_path=f"/mosaics/{mosaic_jpg.name}",
            srt_path=str(srt_path),
            ai_data=ai_data,
            progress_msg=f"Transcrição e vozes salvas no banco! Consultando Diretor Criativo ({engine})...",
            progress_pct=0.90,
        )
        print(
            f"[CHECKPOINT] ✅ Transcrição ({len(segments)} falas), vozes e .SRT salvos no banco SQLite "
            f"ANTES da chamada à API! Se a API falhar, nada será perdido.",
            flush=True,
        )

    report(f"Etapa Final: Consultando Diretor Criativo de IA ({engine})...", 0.92)

    # Mosaicos adicionais (por hora e em mudanças de cena) para sessões longas (B8); nunca derrubam o processo
    extra_mosaics: list[Path] = []
    if engine in ("gemini", "manual_claude") and mosaic_jpg.exists():
        extra_mosaics = ensure_extra_mosaics(mkv_path, mosaic_jpg.parent, video_id, duration_sec)
        if extra_mosaics:
            print(
                f"[MOSAICO] {len(extra_mosaics)} mosaico(s) adicional(is): {', '.join(p.name for p in extra_mosaics)}",
                flush=True,
            )

    _run_ai_analysis(
        engine=engine,
        mode=mode,
        custom_model=custom_model,
        transcript_for_ai=transcript_for_ai,
        mosaic_jpg=mosaic_jpg,
        extra_mosaics=extra_mosaics,
        duration_sec=duration_sec,
        report=report,
        ai_data=ai_data,
    )

    # Confere os destaques contra a fala: encaixa início/fim em frases e descarta trechos sem fala (B2)
    if engine in ("gemini", "nvidia", "ollama") and ai_data.get("highlights"):
        for line in check_highlights(ai_data, duration_sec) + rank_highlights(ai_data):
            print(line, flush=True)

    # 4. Deduções da IA mantidas APENAS como sugestão no painel (SEM auto-salvar amostras .WAV!)
    if isinstance(ai_data.get("speaker_mapping"), dict) and ai_data["speaker_mapping"]:
        print(
            f"[VOZES] Sugestões de nomes da IA registradas ({len(ai_data['speaker_mapping'])} voz(es)) — "
            f"nenhuma amostra .WAV foi salva automaticamente. Ouça os trechos no painel e confirme manualmente!",
            flush=True,
        )

    # Recalcular descrição final do YouTube já com os integrantes finais (segments + speaker_mapping) e ffprobe
    ai_data["youtube_description"] = build_youtube_description(ai_data)

    # Preservar sobrescritas manuais salvas pelo criador para que reanalisar com a IA não as apague silenciosamente
    existing_data = video.get("data") if isinstance(video, dict) else None
    if isinstance(existing_data, dict) and isinstance(existing_data.get("youtube_overrides"), dict):
        if existing_data["youtube_overrides"]:
            ai_data["youtube_overrides"] = dict(existing_data["youtube_overrides"])

    # Persistir resultado completo no SQLite ANTES da etapa opcional de normalização de áudio
    # (garante que a transcrição, vozes e análise da IA fiquem 100% salvas mesmo se faltar espaço em disco)
    save_video_result(
        video_id=video_id,
        game_name=ai_data.get("main_game", manual_game or "Gameplay"),
        duration=duration_sec,
        mosaic_path=f"/mosaics/{mosaic_jpg.name}",
        srt_path=str(srt_path),
        ai_data=ai_data,
        status_msg="Análise de IA concluída!",
    )

    audio_norm_suffix = ""
    if mode == "full" and normalize_audio:
        audio_norm_suffix = _finalize_post_ai_audio(
            video_id=video_id,
            mkv_path=mkv_path,
            single_pass_prep=inputs["single_pass_prep"],
            single_pass_norm_mkv=inputs["single_pass_norm_mkv"],
            single_pass_t0=inputs["single_pass_t0"],
            report=report,
        )

    total_elapsed = time.time() - t_start
    done_msg = f"Concluído em {int(total_elapsed // 60)}m {int(total_elapsed % 60)}s!{audio_norm_suffix}"
    if ai_data.get("ai_warning"):
        done_msg += " (Legenda pronta; verifique aviso da IA)"

    update_video_progress(video_id, done_msg, 1.0, "completed")
    finish_job_record(job_id, status="completed", last_step=done_msg)
    print("========================================================================", flush=True)
    print(f"✅ [SUCESSO] Processamento finalizado com êxito em {total_elapsed:.1f}s!", flush=True)
    print("========================================================================", flush=True)


def run_worker(
    job_id: int,
    video_id: int,
    mode: str,
    manual_game: str,
    engine: str,
    custom_model: str,
    extra_context: str = "",
    normalize_audio: bool = False,
    separate_tracks: bool | None = None,
):
    job = get_job_by_id(job_id)
    log_path = Path(job["log_file"]) if job and job.get("log_file") else (DATABASE_DIR / "logs" / f"job_{job_id}.log")
    log_path.parent.mkdir(parents=True, exist_ok=True)

    orig_out, orig_err = sys.stdout, sys.stderr
    logger_stream = TimestampedLogWriter(log_path, orig_out)
    sys.stdout = logger_stream
    sys.stderr = logger_stream

    temp_job_dir = _resolve_temp_job_dir(video_id)
    job_succeeded = False
    handled_failure = False  # erro tratado (o traceback já está no log): dispensa o relatório de queda

    eta_estimator = _EtaEstimator()

    def report(msg: str, pct: float):
        crash_capture.set_stage(msg)
        eta_sec = eta_estimator.update(pct, msg)
        if video_id > 0:
            update_video_progress(video_id, msg, pct, "processing")
        _persist_job_step(job_id, msg, pct, eta_sec)

    try:
        t_start = time.time()
        crash_capture.start(job_id, LOGS_DIR)  # F1: caixa-preta para investigar quedas
        from app.game_guard import lower_current_process_priority

        prio_ok = lower_current_process_priority()
        prio_note = " | Prioridade CPU: abaixo do normal" if prio_ok else ""
        print(
            f"[SISTEMA] Worker iniciado (PID {os.getpid()}) | Modo: {mode} | Temp: {temp_job_dir}{prio_note}",
            flush=True,
        )

        if mode == "normalize_audio":
            _run_normalize_audio(job_id, video_id, t_start, report)
        elif mode == "normalize_batch":
            _run_normalize_batch(job_id, t_start)
        else:
            _run_video_pipeline(
                job_id=job_id,
                video_id=video_id,
                mode=mode,
                manual_game=manual_game,
                engine=engine,
                custom_model=custom_model,
                extra_context=extra_context,
                normalize_audio=normalize_audio,
                separate_tracks=separate_tracks,
                temp_job_dir=temp_job_dir,
                t_start=t_start,
                report=report,
            )
        job_succeeded = True

    except Exception as e:
        handled_failure = True
        tb = traceback.format_exc()
        print(f"\n❌ [ERRO FATAL] {e}\n{tb}", flush=True)
        err_short = f"Erro: {str(e)}"
        if video_id > 0:
            if has_video_data(video_id):
                update_video_progress(
                    video_id,
                    f"Aviso (transcrição e .SRT preservados!): {str(e)[:140]}",
                    1.0,
                    "completed",
                )
            else:
                update_video_progress(video_id, err_short, 0.0, "error")
        finish_job_record(job_id, status="error", last_step="Falhou com erro", error_detail=str(e))
        sys.exit(1)
    finally:
        crash_capture.stop(job_succeeded or handled_failure)
        if job_succeeded and temp_job_dir.exists():
            try:
                shutil.rmtree(temp_job_dir, ignore_errors=True)
                print(f"[LIMPEZA] Pasta temporária {temp_job_dir.name} removida.", flush=True)
            except Exception:
                pass
        elif not job_succeeded and temp_job_dir.exists():
            print(
                f"[CHECKPOINT] Arquivos intermediários mantidos em {temp_job_dir.name} para retomada automática na próxima tentativa.",
                flush=True,
            )
        sys.stdout = orig_out
        sys.stderr = orig_err
        logger_stream.close()


def _resolve_extra_context(context_text: str = "", context_file: str = "") -> str:
    """Lê contexto de arquivo temporário UTF-8 (quando informado) e remove o arquivo ao final."""
    if context_file:
        ctx_path = Path(context_file)
        try:
            if ctx_path.is_file():
                return ctx_path.read_text(encoding="utf-8", errors="replace")
        finally:
            try:
                ctx_path.unlink(missing_ok=True)
            except Exception:
                pass
    return context_text or ""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Banido Studio Worker")
    parser.add_argument("--job-id", type=int, required=True)
    parser.add_argument("--video-id", type=int, required=True)
    parser.add_argument(
        "--mode", type=str, default="full", choices=["full", "ai_only", "normalize_audio", "normalize_batch"]
    )
    parser.add_argument("--game", type=str, default="")
    parser.add_argument("--context", type=str, default="")
    parser.add_argument("--context-file", type=str, default="")
    parser.add_argument("--engine", type=str, default="gemini")
    parser.add_argument("--model", type=str, default="")
    parser.add_argument("--normalize-audio", action="store_true", default=False)
    parser.add_argument("--separate-tracks", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--no-notify", action="store_true", default=False)
    args = parser.parse_args()

    extra_context = _resolve_extra_context(args.context, args.context_file)

    from app.keep_awake import stay_awake
    from app.notifications import notify_job_end

    # E4: o PC não suspende enquanto o job roda e o resultado é avisado ao terminar.
    with stay_awake():
        try:
            run_worker(
                job_id=args.job_id,
                video_id=args.video_id,
                mode=args.mode,
                manual_game=args.game,
                engine=args.engine,
                custom_model=args.model,
                extra_context=extra_context,
                normalize_audio=args.normalize_audio,
                separate_tracks=args.separate_tracks,
            )
        finally:
            # Só jobs longos avisam; reanálise de IA e ajuste de volume de um vídeo o usuário acompanha na tela.
            if args.mode in ("full", "normalize_batch") and not args.no_notify:
                notify_job_end(args.job_id, wait=True)
