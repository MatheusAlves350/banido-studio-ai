"""Pipeline de transcrição: processa cada bloco e junta o resultado."""

import gc
import json
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

from app import config as app_config
from app.audio_pipeline import (
    SILENCE_DBFS,
    SegmentedAudioExtractor,
    analyze_audio_dynamics,
    analyze_segmented_hype,
    build_balanced_mix_array,
    compute_rms_100ms,
    extract_audio_tracks,
)
from app.config import HOST_SPEAKER_NAME, SEPARATE_TRACK_TRANSCRIPTION, WHISPER_LANGUAGE, WHISPER_MODEL_SIZE
from app.timecode import format_seconds_to_hhmmss
from app.transcription.audio_tracks import (
    _mic_segment_is_real,
    _track_has_speech,
    create_balanced_mix_audio,
    merge_track_segments,
)
from app.transcription.checkpoint import (
    append_whisper_chunk,
    load_final_transcription_checkpoint,
    load_whisper_checkpoint,
    save_final_transcription_checkpoint,
)
from app.transcription.chunking import (
    _find_chunk_boundaries,
    _find_tail_silence_split,
    _refine_whisper_segment,
)
from app.transcription.hallucination import (
    _is_hotwords_echo,
    WHISPER_HALLUCINATION_SILENCE_THRESHOLD,
)
from app.transcription.prompt import (
    build_whisper_hotwords,
    build_whisper_initial_prompt,
)
from app.transcription.runtime import (
    _log_memory_status,
    get_whisper_model,
    release_whisper_model,
)
from app.transcription.srt import (
    export_srt_file,
)
from app.transcription.voice_ipc import (
    has_eligible_discord_segments,
    run_voice_cluster_subprocess,
)


def _identify_discord_speakers(
    audio_path: Path,
    raw_segments: list[dict[str, Any]],
    exclude_host: bool,
    progress_callback: Callable[[str, float], None] | None = None,
    chunk_timeline: list[tuple[float, float, Path]] | None = None,
    hype_scores: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """
    Identifica e agrupa vozes do Discord pulando o SpeechBrain em gravações solo.
    Quando ISOLATE_VOICE_SUBPROCESS está ativo (padrão), roda num processo separado (issue #127).
    """
    if not has_eligible_discord_segments(raw_segments, HOST_SPEAKER_NAME):
        print(
            "[VOZES] Gravação solo / sem falas elegíveis no Discord (>= 0.45s); pulando carregamento do SpeechBrain.",
            flush=True,
        )
        return raw_segments, {}

    if progress_callback:
        progress_callback("Agrupando timbres de voz no Discord (SpeechBrain ECAPA-TDNN)...", 0.80)

    if app_config.ISOLATE_VOICE_SUBPROCESS:
        return run_voice_cluster_subprocess(
            audio_path,
            raw_segments,
            exclude_host=exclude_host,
            progress_callback=progress_callback,
            chunk_timeline=chunk_timeline,
            hype_scores=hype_scores,
        )

    from app.voice_bank import load_known_voice_profiles
    from app.voice_bank_clustering import cluster_and_identify_speakers

    known_profiles = load_known_voice_profiles(exclude_host=exclude_host)
    print(f"[VOZES] Perfis já conhecidos em vozes_amigos/: {list(known_profiles.keys()) or 'Nenhum ainda'}", flush=True)
    return cluster_and_identify_speakers(
        audio_path,
        raw_segments,
        known_profiles,
        progress_callback=progress_callback,
        chunk_timeline=chunk_timeline,
        hype_scores=hype_scores,
    )


def _transcribe_with_whisper(model: Any, audio: np.ndarray, initial_prompt: str, hotwords: str = "") -> tuple[Any, Any]:
    """Invoca model.transcribe com os parâmetros padrão de máxima qualidade do projeto."""
    return model.transcribe(
        audio,
        language=WHISPER_LANGUAGE,
        beam_size=5,
        best_of=5,
        vad_filter=True,
        vad_parameters=dict(min_silence_duration_ms=400, speech_pad_ms=250),
        word_timestamps=True,
        condition_on_previous_text=False,
        no_speech_threshold=0.6,
        hallucination_silence_threshold=WHISPER_HALLUCINATION_SILENCE_THRESHOLD,
        initial_prompt=initial_prompt,
        hotwords=hotwords or None,
    )


@dataclass
class _SegmentRecorder:
    """Acumula falas transcritas, formata prévias [FALA #...] e limita callbacks de progresso."""

    raw_segments: list[dict[str, Any]] = field(default_factory=list)
    host_count: int = 0
    discord_count: int = 0
    last_cb_wall: float = 0.0

    def record(
        self,
        segments: Sequence[dict[str, Any]],
        *,
        emit_log: bool = True,
        progress_callback: Callable[[str, float], None] | None = None,
        chunk_index: int = 0,
        total_chunks: int = 0,
        total_duration: float = 1.0,
        total_hhmmss: str = "",
        progress_base: float = 0.36,
        progress_span: float = 0.42,
    ) -> None:
        for seg_dict in segments:
            if seg_dict["speaker"] == HOST_SPEAKER_NAME:
                self.host_count += 1
            else:
                self.discord_count += 1
            self.raw_segments.append(seg_dict)

            if not emit_log and progress_callback is None:
                continue

            abs_start = seg_dict["start"]
            abs_end = seg_dict["end"]
            ts_cur = format_seconds_to_hhmmss(abs_end, mode="truncate")

            if emit_log:
                text_clean = seg_dict["text"]
                preview = text_clean if len(text_clean) <= 85 else text_clean[:82] + "..."
                print(
                    f"[FALA #{len(self.raw_segments):04d}] "
                    f"[{format_seconds_to_hhmmss(abs_start, mode='truncate')} -> {ts_cur}] "
                    f"[{seg_dict['speaker']}]: {preview}",
                    flush=True,
                )

            if progress_callback is not None:
                now_w = time.time()
                if (now_w - self.last_cb_wall) >= 1.5:
                    self.last_cb_wall = now_w
                    current_pct = progress_base + min(progress_span, (abs_end / total_duration) * progress_span)
                    progress_callback(
                        f"Transcrevendo bloco {chunk_index}/{total_chunks} [{ts_cur} / {total_hhmmss}] ({len(self.raw_segments)} falas)...",
                        current_pct,
                    )


def _log_whisper_summary(
    *,
    t_trans_start: float,
    total_duration: float,
    total_segments: int,
    host_count: int,
    discord_count: int,
) -> None:
    trans_elapsed = time.time() - t_trans_start
    speed_factor = total_duration / max(0.1, trans_elapsed)
    print(
        f"[WHISPER] Transcrição finalizada em {trans_elapsed:.1f}s ({speed_factor:.1f}x tempo real) | "
        f"Total: {total_segments} falas ({HOST_SPEAKER_NAME}: {host_count}, Discord: {discord_count})",
        flush=True,
    )


def _finalize_transcription_result(
    *,
    audio_source_path: Path,
    raw_segments: list[dict[str, Any]],
    has_isolated_mic: bool,
    hype_scores: list[dict[str, Any]],
    total_duration: float,
    mkv_sig: str,
    temp_dir: Path,
    output_srt_path: Path,
    progress_callback: Callable[[str, float], None] | None = None,
    chunk_timeline: list[tuple[float, float, Path]] | None = None,
    include_single_pass_norm_mkv: bool = False,
    single_pass_norm_mkv: str | None = None,
) -> dict[str, Any]:
    """Executa identificação de vozes, exportação SRT, checkpoint final e montagem do retorno."""
    enriched_segments, speaker_samples = _identify_discord_speakers(
        audio_source_path,
        raw_segments,
        exclude_host=has_isolated_mic,
        progress_callback=progress_callback,
        chunk_timeline=chunk_timeline,
        hype_scores=hype_scores,
    )
    print(
        f"[VOZES] Vozes detectadas no Discord nesta sessão: {list(speaker_samples.keys()) or 'Nenhuma fala longa no Discord'}",
        flush=True,
    )
    print(
        "[VOZES] Amostras vocais NÃO são salvas automaticamente — revise/ouça os trechos no painel antes de salvar.",
        flush=True,
    )

    if progress_callback:
        progress_callback("Exportando arquivo de legenda .SRT...", 0.88)

    export_srt_file(enriched_segments, output_srt_path)

    try:
        final_ckpt_path = save_final_transcription_checkpoint(
            temp_dir,
            mkv_sig=mkv_sig,
            duration=total_duration,
            segments=enriched_segments,
            hype_scores=hype_scores,
            speaker_samples=speaker_samples,
            has_isolated_mic=has_isolated_mic,
        )
        print(f"[CHECKPOINT] Checkpoint completo pós-SpeechBrain salvo em {final_ckpt_path.name}.", flush=True)
    except Exception as fck_save_err:
        print(f"[CHECKPOINT] Aviso ao salvar transcription_checkpoint: {fck_save_err}", flush=True)

    result: dict[str, Any] = {
        "duration": total_duration,
        "segments": enriched_segments,
        "hype_scores": hype_scores,
        "speaker_samples": speaker_samples,
        "has_isolated_mic": has_isolated_mic,
        "srt_path": str(output_srt_path),
    }
    if include_single_pass_norm_mkv:
        result["single_pass_norm_mkv"] = single_pass_norm_mkv
    return result


def _transcribe_block(
    model: Any,
    mix_chunk: np.ndarray,
    mic_work: np.ndarray | None,
    disc_work: np.ndarray,
    eff_offset_sec: float,
    block_dynamics: dict[str, Any],
    initial_prompt: str,
    separate_tracks: bool | None = None,
    track_status_cb: Callable[[str], None] | None = None,
    hotwords: str = "",
) -> list[dict[str, Any]]:
    """
    Transcreve um bloco. Com microfone isolado (e separate_tracks ativo) roda o Whisper
    uma vez por faixa (Anfitrião e Discord), preservando falas simultâneas; sem mic isolado
    (1 faixa ou 2 faixas duplicadas) mantém o mix único com classificação acústica.
    """

    def _run(audio: np.ndarray, forced: str | None) -> list[dict[str, Any]]:
        gen, _ = _transcribe_with_whisper(model, audio, initial_prompt, hotwords)
        out: list[dict[str, Any]] = []
        for s in gen:
            out.extend(
                _refine_whisper_segment(
                    s, eff_offset_sec, block_dynamics, use_local_dynamics=True, forced_speaker=forced
                )
            )
        return [seg for seg in out if not _is_hotwords_echo(seg["text"], hotwords)]

    use_separate = SEPARATE_TRACK_TRANSCRIPTION if separate_tracks is None else bool(separate_tracks)
    if not (
        use_separate and bool(block_dynamics.get("has_isolated_mic")) and mic_work is not None and len(mic_work) > 0
    ):
        return _run(mix_chunk, None)

    m_rms = block_dynamics["mic_rms"]
    d_rms = block_dynamics["discord_rms"]
    host_segs: list[dict[str, Any]] = []
    discord_segs: list[dict[str, Any]] = []
    ts_block = format_seconds_to_hhmmss(eff_offset_sec, mode="truncate")
    if _track_has_speech(m_rms):
        print(f"[WHISPER] [{ts_block}] Transcrevendo faixa isolada ({HOST_SPEAKER_NAME})...", flush=True)
        if track_status_cb:
            track_status_cb(f"faixa {HOST_SPEAKER_NAME}")
        host_segs = [
            seg
            for seg in _run(mic_work, HOST_SPEAKER_NAME)
            if _mic_segment_is_real(m_rms, seg["start"] - eff_offset_sec, seg["end"] - eff_offset_sec)
        ]
    else:
        print(f"[WHISPER] [{ts_block}] Faixa {HOST_SPEAKER_NAME} muda neste bloco; pulada.", flush=True)
    if _track_has_speech(d_rms):
        print(f"[WHISPER] [{ts_block}] Transcrevendo faixa Discord...", flush=True)
        if track_status_cb:
            track_status_cb("faixa Discord")
        discord_segs = _run(disc_work, "Discord")
    else:
        print(f"[WHISPER] [{ts_block}] Faixa Discord muda neste bloco; pulada.", flush=True)
    return merge_track_segments(host_segs, discord_segs)


def run_transcription_pipeline(
    mkv_path: Path,
    temp_dir: Path,
    output_srt_path: Path,
    progress_callback: Callable[[str, float], None] | None = None,
    manual_game: str = "",
    extra_context: str = "",
    norm_output_mkv: Path | None = None,
    separate_tracks: bool | None = None,
    source_info: dict[str, Any] | None = None,
    has_original_backup: bool = False,
) -> dict[str, Any]:
    temp_dir.mkdir(parents=True, exist_ok=True)
    stat = mkv_path.stat()
    mkv_sig = f"{mkv_path.name}|{stat.st_size}|{int(stat.st_mtime)}"
    extract_meta_path = temp_dir / "extract_meta.json"

    # 0. Verificar se transcrição + SpeechBrain já foram 100% concluídos em checkpoint anterior
    try:
        fck = load_final_transcription_checkpoint(temp_dir, mkv_sig=mkv_sig)
        if fck is not None:
            if not output_srt_path.exists():
                export_srt_file(fck["segments"], output_srt_path)
            print(
                f"[CHECKPOINT] Transcrição + SpeechBrain já concluídos no checkpoint "
                f"({len(fck['segments'])} falas, {len(fck.get('speaker_samples', {}))} vozes)! "
                f"Pulando direto para a análise da IA.",
                flush=True,
            )
            return {
                "duration": float(fck.get("duration", 0.0)),
                "segments": fck["segments"],
                "hype_scores": fck.get("hype_scores", []),
                "speaker_samples": fck.get("speaker_samples", {}),
                "has_isolated_mic": bool(fck.get("has_isolated_mic", True)),
                "srt_path": str(output_srt_path),
            }
    except Exception as fck_err:
        print(f"[CHECKPOINT] Aviso ao ler transcription_checkpoint ({fck_err}); continuando normalmente.", flush=True)

    mic_wav = temp_dir / "track2_mic.wav"
    discord_wav = temp_dir / "track3_discord.wav"
    soundpad_wav: Path | None = temp_dir / "track6_soundpad.wav"
    mix_wav = temp_dir / "balanced_mix.wav"

    # Se existir checkpoint no formato antigo (WAV único + balanced_mix.wav), mantém compatibilidade;
    # caso contrário, usa o Pipeline Paralelo no SSD (extração segmentada + pré-buffer de 15 min + Whisper simultâneo)!
    use_legacy_cache = False
    if extract_meta_path.exists() and mic_wav.exists() and discord_wav.exists():
        try:
            meta = json.loads(extract_meta_path.read_text(encoding="utf-8"))
            if meta.get("mkv_sig") == mkv_sig and meta.get("mode") != "segmented":
                use_legacy_cache = True
        except Exception:
            use_legacy_cache = False

    if not use_legacy_cache:
        return _run_parallel_segmented_pipeline(
            mkv_path=mkv_path,
            mkv_sig=mkv_sig,
            temp_dir=temp_dir,
            output_srt_path=output_srt_path,
            progress_callback=progress_callback,
            manual_game=manual_game,
            extra_context=extra_context,
            norm_output_mkv=norm_output_mkv,
            separate_tracks=separate_tracks,
            source_info=source_info,
            has_original_backup=has_original_backup,
        )

    # 1. Caminho legado (apenas para retomar checkpoints antigos já extraídos como WAV único)
    reused_extract = False
    has_isolated_mic = True
    stream_count = 6
    if extract_meta_path.exists() and mic_wav.exists() and discord_wav.exists():
        try:
            meta = json.loads(extract_meta_path.read_text(encoding="utf-8"))
            if meta.get("mkv_sig") == mkv_sig:
                has_isolated_mic = bool(meta.get("has_isolated_mic", True))
                stream_count = int(meta.get("stream_count", 6))
                reused_extract = True
                print("[CHECKPOINT] Reaproveitando faixas de áudio já extraídas anteriormente!", flush=True)
        except Exception:
            reused_extract = False

    if not reused_extract:
        tracks = extract_audio_tracks(mkv_path, temp_dir, progress_callback=progress_callback)
        mic_wav = tracks["mic"]
        discord_wav = tracks["discord"]
        soundpad_wav = tracks["soundpad"]
        has_isolated_mic = tracks.get("has_isolated_mic", True)
        stream_count = tracks.get("stream_count", 6)
        extract_meta_path.write_text(
            json.dumps({"mkv_sig": mkv_sig, "has_isolated_mic": has_isolated_mic, "stream_count": stream_count}),
            encoding="utf-8",
        )
    else:
        soundpad_wav = soundpad_wav if (soundpad_wav is not None and soundpad_wav.exists()) else None

    if progress_callback:
        progress_callback("Analisando telemetria de energia, risadas e Soundpad...", 0.26)

    # 2. Análise de dinâmica e hype
    dynamics = analyze_audio_dynamics(
        mic_wav, discord_wav, soundpad_wav, has_isolated_mic=has_isolated_mic, stream_count=stream_count
    )
    has_isolated_mic = dynamics.get("has_isolated_mic", has_isolated_mic)
    gc.collect()

    # 3. Criar mix balanceado para o Whisper (reaproveita se já existir do checkpoint)
    if not (reused_extract and mix_wav.exists()):
        if progress_callback:
            progress_callback("Preparando mixagem de alta nitidez para transcrição...", 0.30)
        create_balanced_mix_audio(mic_wav, discord_wav, mix_wav, has_isolated_mic=has_isolated_mic)
    else:
        print("[CHECKPOINT] Reaproveitando balanced_mix.wav existente!", flush=True)

    # 4. Transcrição com Whisper large-v3 Full em blocos de ~5 min (~80 MiB RAM/bloco) + checkpoint automático
    total_duration = max(1.0, dynamics["duration"])
    total_hhmmss = format_seconds_to_hhmmss(total_duration, mode="truncate")
    chunk_bounds, wav_sr = _find_chunk_boundaries(mix_wav, target_chunk_sec=300.0)
    num_chunks = len(chunk_bounds)

    # Tentar retomar checkpoint salvo se for o mesmo vídeo e mesma divisão de blocos
    raw_segments: list[dict[str, Any]] = []
    host_count = 0
    discord_count = 0
    start_chunk_idx = 1

    try:
        ck = load_whisper_checkpoint(
            temp_dir,
            mkv_sig=mkv_sig,
            mode="legacy",
            chunk_bounds=chunk_bounds,
            max_chunks=num_chunks,
        )
        if ck is not None:
            raw_segments = ck["raw_segments"]
            host_count = ck["host_count"]
            discord_count = ck["discord_count"]
            start_chunk_idx = ck["last_completed_chunk"] + 1
            print(
                f"[CHECKPOINT] Retomando transcrição do bloco {start_chunk_idx}/{num_chunks} "
                f"({len(raw_segments)} falas já preservadas)!",
                flush=True,
            )
    except Exception as ck_err:
        print(f"[CHECKPOINT] Aviso ao ler checkpoint ({ck_err}); iniciando do bloco 1.", flush=True)

    model = None
    if start_chunk_idx > num_chunks:
        print(
            f"[CHECKPOINT] Todos os {num_chunks} blocos já foram transcritos ({len(raw_segments)} falas)! "
            f"Pulando carregamento do Whisper e indo direto para a identificação de vozes.",
            flush=True,
        )
    else:
        if progress_callback:
            progress_callback(f"Carregando Whisper {WHISPER_MODEL_SIZE} (GPU/CPU)...", 0.34)

        _log_memory_status("[MEMÓRIA PRÉ-WHISPER]")

        model = get_whisper_model()
        initial_prompt = build_whisper_initial_prompt(manual_game=manual_game, extra_context=extra_context)
        hotwords = build_whisper_hotwords(manual_game=manual_game)
        print(f"[WHISPER] Prompt de contexto ativo: {initial_prompt}", flush=True)
        print(f"[WHISPER] Nomes e termos em destaque: {hotwords}", flush=True)

        print(
            f"[WHISPER] Iniciando transcrição Beam=5 (VAD + refinamento por palavra) | Duração: {total_hhmmss} | "
            f"{num_chunks} bloco(s) de ~5 min (~80 MiB RAM/bloco)",
            flush=True,
        )
        if progress_callback and start_chunk_idx == 1:
            progress_callback(f"Transcrevendo fala com Whisper large-v3 [00:00:00 / {total_hhmmss}]...", 0.36)

        t_trans_start = time.time()
        recorder = _SegmentRecorder(
            raw_segments=raw_segments,
            host_count=host_count,
            discord_count=discord_count,
        )

        for c_idx, (start_frame, end_frame) in enumerate(chunk_bounds, 1):
            if c_idx < start_chunk_idx:
                continue

            chunk_offset_sec = start_frame / float(wav_sr)
            chunk_end_sec = end_frame / float(wav_sr)
            if num_chunks > 1:
                print(
                    f"[WHISPER] Processando bloco {c_idx}/{num_chunks} "
                    f"[{format_seconds_to_hhmmss(chunk_offset_sec, mode='truncate')} -> {format_seconds_to_hhmmss(chunk_end_sec, mode='truncate')}]...",
                    flush=True,
                )

            with sf.SoundFile(str(mix_wav)) as f:
                f.seek(start_frame)
                chunk_audio = f.read(end_frame - start_frame, dtype="float32")
                if chunk_audio.ndim > 1:
                    chunk_audio = chunk_audio.mean(axis=1)

            segments_gen, info = _transcribe_with_whisper(model, chunk_audio, initial_prompt, hotwords)

            chunk_seg_start = len(recorder.raw_segments)
            for s in segments_gen:
                refined_segs = [
                    seg
                    for seg in _refine_whisper_segment(s, chunk_offset_sec, dynamics, use_local_dynamics=False)
                    if not _is_hotwords_echo(seg["text"], hotwords)
                ]
                recorder.record(
                    refined_segs,
                    progress_callback=progress_callback,
                    chunk_index=c_idx,
                    total_chunks=num_chunks,
                    total_duration=total_duration,
                    total_hhmmss=total_hhmmss,
                    progress_base=0.36,
                    progress_span=0.42,
                )

            # Liberar explicitamente gerador, features internas e buffer ANTES do próximo bloco!
            del segments_gen, info, chunk_audio
            gc.collect()

            # Salvar checkpoint após cada bloco concluído (protege vídeos de 3–8h contra falhas)
            try:
                append_whisper_chunk(
                    temp_dir,
                    mkv_sig=mkv_sig,
                    mode="legacy",
                    chunk_index=c_idx,
                    segments=recorder.raw_segments[chunk_seg_start:],
                    host_count=recorder.host_count,
                    discord_count=recorder.discord_count,
                    chunk_bounds=chunk_bounds,
                )
            except Exception:
                pass

        _log_whisper_summary(
            t_trans_start=t_trans_start,
            total_duration=total_duration,
            total_segments=len(recorder.raw_segments),
            host_count=recorder.host_count,
            discord_count=recorder.discord_count,
        )

    # Liberar Whisper da VRAM/RAM ANTES de importar PyTorch para o SpeechBrain
    if model is not None:
        del model
    release_whisper_model()
    gc.collect()
    _log_memory_status("[MEMÓRIA PÓS-WHISPER]")

    # 5-7. Agrupamento de vozes, exportação SRT e checkpoint final pós-SpeechBrain
    return _finalize_transcription_result(
        audio_source_path=discord_wav,
        raw_segments=raw_segments,
        has_isolated_mic=has_isolated_mic,
        hype_scores=dynamics["hype_scores"],
        total_duration=total_duration,
        mkv_sig=mkv_sig,
        temp_dir=temp_dir,
        output_srt_path=output_srt_path,
        progress_callback=progress_callback,
    )


def _run_parallel_segmented_pipeline(
    mkv_path: Path,
    mkv_sig: str,
    temp_dir: Path,
    output_srt_path: Path,
    progress_callback: Callable[[str, float], None] | None = None,
    segment_sec: int = 300,
    prebuffer_chunks: int = 3,
    manual_game: str = "",
    extra_context: str = "",
    norm_output_mkv: Path | None = None,
    separate_tracks: bool | None = None,
    source_info: dict[str, Any] | None = None,
    has_original_backup: bool = False,
) -> dict[str, Any]:
    """
    Pipeline Paralelo em Diretório Temporário (preferencialmente SSD separado do disco de gravações):
    1. FFmpeg extrai blocos de 5 min no diretório temporário configurado (~5x mais rápido em SSD!).
       Quando `norm_output_mkv` é informado, gera o MKV normalizado YouTube Gold na MESMA leitura (Passada Única!).
    2. Aguarda pré-buffer de segurança (3 blocos = 15 min de áudio fechados em disco).
    3. Aciona Whisper large-v3 Full (beam_size=5, 100% máxima qualidade) em paralelo enquanto
       o FFmpeg termina o restante do MKV em segundo plano, usando fronteira de silêncio
       (carryover) entre blocos para nunca cortar palavras ao meio!
    4. Calcula telemetria de hype e roda SpeechBrain em mini-lotes lendo bloco a bloco (~20 MB RAM).
    """
    seg_dir = temp_dir / "seg"
    seg_meta_path = temp_dir / "extract_meta.json"

    reused_seg_extract = False
    single_pass_norm_ready = False
    has_isolated_mic = True
    has_soundpad = False
    stream_count = 6
    total_duration = 0.0
    total_saved_chunks = 0

    if seg_meta_path.exists() and seg_dir.exists():
        try:
            meta = json.loads(seg_meta_path.read_text(encoding="utf-8"))
            if (
                meta.get("mkv_sig") == mkv_sig
                and meta.get("mode") == "segmented"
                and meta.get("extract_completed") is True
            ):
                disc_files = sorted(seg_dir.glob("disc_*.wav"))
                if disc_files and len(disc_files) == int(meta.get("num_chunks", 0)):
                    reused_seg_extract = True
                    has_isolated_mic = bool(meta.get("has_isolated_mic", True))
                    has_soundpad = bool(meta.get("has_soundpad", False))
                    stream_count = int(meta.get("stream_count", 6))
                    total_duration = float(meta.get("duration", 0.0))
                    total_saved_chunks = len(disc_files)
                    if norm_output_mkv and meta.get("single_pass_norm_completed") is True and norm_output_mkv.exists():
                        single_pass_norm_ready = True
                    print(
                        f"[CHECKPOINT] Reaproveitando {total_saved_chunks} bloco(s) de áudio já extraídos no SSD!",
                        flush=True,
                    )
        except Exception:
            reused_seg_extract = False

    extractor: SegmentedAudioExtractor | None = None
    model = None
    try:
        if not reused_seg_extract:
            src_streams = (
                int(source_info["audio_streams"])
                if isinstance(source_info, dict) and source_info.get("audio_streams") is not None
                else None
            )
            src_dur = (
                float(source_info["duration"])
                if isinstance(source_info, dict) and source_info.get("duration") is not None
                else None
            )
            extractor = SegmentedAudioExtractor(
                mkv_path,
                seg_dir,
                segment_sec=segment_sec,
                norm_output_mkv=norm_output_mkv,
                stream_count=src_streams,
                total_dur=src_dur,
                has_original_backup=has_original_backup,
            )
            has_isolated_mic = extractor.has_isolated_mic
            has_soundpad = extractor.has_soundpad
            stream_count = extractor.stream_count
            total_duration = max(1.0, extractor.total_dur)
            extractor.start()
            extractor.wait_for_prebuffer(min_chunks=prebuffer_chunks, progress_callback=progress_callback)

        total_duration = max(1.0, total_duration)
        total_hhmmss = format_seconds_to_hhmmss(total_duration, mode="truncate")
        est_num_chunks = (
            total_saved_chunks if reused_seg_extract else max(1, int(np.ceil(total_duration / float(segment_sec))))
        )

        # Retomar checkpoint de blocos Whisper já concluídos, se houver
        raw_segments: list[dict[str, Any]] = []
        host_count = 0
        discord_count = 0
        completed_chunks = 0
        saved_carryover_sec = 0.0

        try:
            ck = load_whisper_checkpoint(
                temp_dir,
                mkv_sig=mkv_sig,
                mode="segmented",
            )
            if ck is not None:
                raw_segments = ck["raw_segments"]
                host_count = ck["host_count"]
                discord_count = ck["discord_count"]
                completed_chunks = ck["completed_chunks"]
                saved_carryover_sec = ck["carryover_sec"]
                print(
                    f"[CHECKPOINT] Retomando transcrição segmentada a partir do bloco {completed_chunks + 1} "
                    f"({len(raw_segments)} falas já preservadas)!",
                    flush=True,
                )
        except Exception as ck_err:
            print(f"[CHECKPOINT] Aviso ao ler checkpoint ({ck_err}); iniciando do bloco 1.", flush=True)

        skip_whisper = reused_seg_extract and completed_chunks >= total_saved_chunks
        initial_prompt = build_whisper_initial_prompt(manual_game=manual_game, extra_context=extra_context)
        hotwords = build_whisper_hotwords(manual_game=manual_game)
        if skip_whisper:
            print(
                f"[CHECKPOINT] Todos os {total_saved_chunks} blocos já estão transcritos ({len(raw_segments)} falas)! "
                f"Pulando carregamento do Whisper e indo direto para a identificação de vozes.",
                flush=True,
            )
        else:
            if progress_callback:
                progress_callback(f"Carregando Whisper {WHISPER_MODEL_SIZE} (GPU/CPU)...", 0.32)
            _log_memory_status("[MEMÓRIA PRÉ-WHISPER]")
            model = get_whisper_model()
            print(f"[WHISPER] Prompt de contexto ativo: {initial_prompt}", flush=True)
            print(f"[WHISPER] Nomes e termos em destaque: {hotwords}", flush=True)
            print(
                f"[WHISPER] Pipeline paralelo ativo | Beam=5 (VAD + corte por silêncio + refinamento por palavra) | "
                f"Duração: {total_hhmmss} | ~{est_num_chunks} bloco(s) de {segment_sec // 60} min no SSD",
                flush=True,
            )
            if progress_callback and completed_chunks == 0:
                progress_callback(
                    f"Transcrevendo em paralelo com Whisper large-v3 [00:00:00 / {total_hhmmss}]...", 0.34
                )

        t_trans_start = time.time()
        recorder = _SegmentRecorder(
            raw_segments=raw_segments,
            host_count=host_count,
            discord_count=discord_count,
        )
        chunk_timeline: list[tuple[float, float, Path]] = []
        chunk_offset_sec = 0.0
        checked_2track_dup = False
        carryover_disc: np.ndarray | None = None
        carryover_mic: np.ndarray | None = None
        restored_carryover = False
        idx = 0

        while True:
            if reused_seg_extract:
                if idx >= total_saved_chunks:
                    break
            elif extractor is None or not extractor.wait_for_chunk(idx):
                break

            disc_p = seg_dir / f"disc_{idx:04d}.wav"
            mic_p = seg_dir / f"mic_{idx:04d}.wav"
            info_wav = sf.info(str(disc_p))
            wav_sr = info_wav.samplerate
            chunk_dur = info_wav.frames / float(wav_sr)
            chunk_end_sec = chunk_offset_sec + chunk_dur
            chunk_timeline.append((chunk_offset_sec, chunk_end_sec, disc_p))

            if idx < completed_chunks:
                chunk_offset_sec = chunk_end_sec
                idx += 1
                continue

            # Ao retomar de checkpoint com carryover salvo, recuperar a sobra final do bloco anterior no SSD
            if not restored_carryover and idx == completed_chunks and idx > 0 and saved_carryover_sec > 0.0:
                restored_carryover = True
                prev_disc_p = seg_dir / f"disc_{idx - 1:04d}.wav"
                prev_mic_p = seg_dir / f"mic_{idx - 1:04d}.wav"
                try:
                    if prev_disc_p.exists():
                        p_disc, p_sr = sf.read(str(prev_disc_p), dtype="float32")
                        if p_disc.ndim > 1:
                            p_disc = p_disc.mean(axis=1)
                        n_carry = min(len(p_disc), int(round(saved_carryover_sec * p_sr)))
                        if n_carry > 0:
                            carryover_disc = p_disc[-n_carry:]
                            if has_isolated_mic and prev_mic_p.exists():
                                p_mic, _ = sf.read(str(prev_mic_p), dtype="float32")
                                if p_mic.ndim > 1:
                                    p_mic = p_mic.mean(axis=1)
                                carryover_mic = (
                                    p_mic[-n_carry:] if len(p_mic) >= n_carry else np.zeros(n_carry, dtype=np.float32)
                                )
                except Exception:
                    carryover_disc = None
                    carryover_mic = None

            # Log de folga do FFmpeg paralelo em relação ao Whisper
            extra_buf_txt = ""
            if extractor is not None:
                if extractor.done_event.is_set():
                    extra_buf_txt = " | FFmpeg: 100% concluído"
                else:
                    ready_now = extractor.ready_chunk_count()
                    lead = max(0, ready_now - (idx + 1))
                    extra_buf_txt = f" | FFmpeg adiantado: +{lead} bloco(s) ({lead * segment_sec // 60} min de folga)"

            disc_audio, _ = sf.read(str(disc_p), dtype="float32")
            if disc_audio.ndim > 1:
                disc_audio = disc_audio.mean(axis=1)

            mic_audio = None
            if has_isolated_mic and mic_p.exists():
                mic_audio, _ = sf.read(str(mic_p), dtype="float32")
                if mic_audio.ndim > 1:
                    mic_audio = mic_audio.mean(axis=1)

            # Anexar sobra de silêncio (carryover) do bloco anterior para continuidade perfeita
            carry_dur = 0.0
            if carryover_disc is not None and len(carryover_disc) > 0:
                carry_dur = len(carryover_disc) / float(wav_sr)
                disc_audio = np.concatenate([carryover_disc, disc_audio])
                if mic_audio is not None:
                    c_mic = (
                        carryover_mic
                        if (carryover_mic is not None and len(carryover_mic) == len(carryover_disc))
                        else np.zeros(len(carryover_disc), dtype=np.float32)
                    )
                    mic_audio = np.concatenate([c_mic, mic_audio])
                carryover_disc = None
                carryover_mic = None

            eff_offset_sec = max(0.0, chunk_offset_sec - carry_dur)

            # Determinar se existe próximo bloco para decidir se buscamos ponto de silêncio na cauda
            if reused_seg_extract:
                has_next_chunk = (idx + 1) < total_saved_chunks
            elif extractor is not None and extractor.done_event.is_set():
                has_next_chunk = (seg_dir / f"disc_{idx + 1:04d}.wav").exists()
            else:
                has_next_chunk = chunk_dur >= (segment_sec * 0.85)

            full_mix = build_balanced_mix_array(mic_audio, disc_audio, has_isolated_mic=has_isolated_mic)
            split_sample = len(full_mix)
            if has_next_chunk:
                split_sample = _find_tail_silence_split(full_mix, sample_rate=wav_sr, tail_window_sec=18.0)

            if split_sample < len(disc_audio):
                carryover_disc = disc_audio[split_sample:].copy()
                disc_work = disc_audio[:split_sample]
                if mic_audio is not None:
                    carryover_mic = (
                        mic_audio[split_sample:].copy()
                        if split_sample < len(mic_audio)
                        else np.zeros(len(carryover_disc), dtype=np.float32)
                    )
                    mic_work = mic_audio[:split_sample]
                else:
                    carryover_mic = None
                    mic_work = None
                mix_chunk = full_mix[:split_sample]
                next_carry_sec = len(carryover_disc) / float(wav_sr)
            else:
                disc_work = disc_audio
                mic_work = mic_audio
                mix_chunk = full_mix
                next_carry_sec = 0.0

            eff_end_sec = eff_offset_sec + (len(mix_chunk) / float(wav_sr))
            carry_note = f" | corte silêncio (-{next_carry_sec:.1f}s)" if next_carry_sec > 0 else ""
            print(
                f"[WHISPER] Processando bloco {idx + 1}/{est_num_chunks} "
                f"[{format_seconds_to_hhmmss(eff_offset_sec, mode='truncate')} -> {format_seconds_to_hhmmss(eff_end_sec, mode='truncate')}]{carry_note}{extra_buf_txt}...",
                flush=True,
            )

            d_rms = compute_rms_100ms(disc_work, wav_sr)
            if mic_work is not None:
                m_rms = compute_rms_100ms(mic_work, wav_sr)
                # Proteção contra gravações antigas de 2 faixas com áudio duplicado
                if not checked_2track_dup and stream_count == 2 and len(m_rms) >= 20:
                    if float(np.std(m_rms)) > 0.1 and float(np.std(d_rms)) > 0.1:
                        checked_2track_dup = True
                        min_f = min(len(m_rms), len(d_rms))
                        corr = float(np.corrcoef(m_rms[:min_f], d_rms[:min_f])[0, 1])
                        if corr > 0.92:
                            print(
                                f"[TELEMETRIA] Gravação antiga com 2 faixas idênticas (correlação {corr:.2f}); "
                                f"isolamento físico de microfone desativado.",
                                flush=True,
                            )
                            has_isolated_mic = False
            else:
                m_rms = np.full_like(d_rms, SILENCE_DBFS)

            block_dynamics = {"has_isolated_mic": has_isolated_mic, "mic_rms": m_rms, "discord_rms": d_rms}

            from app.config import AUTO_PAUSE_ON_RECORDING, OBS_RECORDINGS_DIR, PAUSE_PROCESSES

            if AUTO_PAUSE_ON_RECORDING:
                from app.game_guard import wait_while_paused

                base_pause_pct = 0.34 + min(0.44, (eff_offset_sec / total_duration) * 0.44)
                pause_cb: Callable[[str], None] | None = None
                if progress_callback is not None:

                    def _make_pause_cb(cb: Callable[[str, float], None], pct: float) -> Callable[[str], None]:
                        return lambda msg: cb(msg, pct)

                    pause_cb = _make_pause_cb(progress_callback, base_pause_pct)
                wait_while_paused(
                    obs_dir=OBS_RECORDINGS_DIR,
                    resume_flag_path=temp_dir / "force_resume.flag",
                    exclude_path=mkv_path,
                    watched_processes=PAUSE_PROCESSES,
                    progress_cb=pause_cb,
                )

            def _track_cb(track_label: str, idx=idx, eff_offset_sec=eff_offset_sec):
                if progress_callback:
                    base_pct = 0.34 + min(0.44, (eff_offset_sec / total_duration) * 0.44)
                    progress_callback(
                        f"Transcrevendo bloco {idx + 1}/{est_num_chunks} ({track_label}) [{format_seconds_to_hhmmss(eff_offset_sec, mode='truncate')} / {total_hhmmss}]...",
                        base_pct,
                    )

            block_segs = _transcribe_block(
                model,
                mix_chunk,
                mic_work,
                disc_work,
                eff_offset_sec,
                block_dynamics,
                initial_prompt,
                separate_tracks=separate_tracks,
                track_status_cb=_track_cb,
                hotwords=hotwords,
            )

            recorder.record(
                block_segs,
                progress_callback=progress_callback,
                chunk_index=idx + 1,
                total_chunks=est_num_chunks,
                total_duration=total_duration,
                total_hhmmss=total_hhmmss,
                progress_base=0.34,
                progress_span=0.44,
            )

            chunk_segments = list(block_segs)
            del (
                block_segs,
                full_mix,
                mix_chunk,
                disc_audio,
                mic_audio,
                disc_work,
                mic_work,
                m_rms,
                d_rms,
                block_dynamics,
            )
            gc.collect()

            completed_chunks = idx + 1
            try:
                append_whisper_chunk(
                    temp_dir,
                    mkv_sig=mkv_sig,
                    mode="segmented",
                    chunk_index=completed_chunks,
                    segments=chunk_segments,
                    host_count=recorder.host_count,
                    discord_count=recorder.discord_count,
                    carryover_sec=next_carry_sec,
                )
            except Exception:
                pass
            del chunk_segments

            chunk_offset_sec = chunk_end_sec
            idx += 1

        # Caso o vídeo tenha terminado exatamente num múltiplo de 300s e ainda haja sobra no carryover, transcrevê-la
        if not skip_whisper and model is not None and carryover_disc is not None and len(carryover_disc) >= 1600:
            wav_sr = 16000
            carry_dur = len(carryover_disc) / float(wav_sr)
            eff_offset_sec = max(0.0, chunk_offset_sec - carry_dur)
            d_rms = compute_rms_100ms(carryover_disc, wav_sr)
            m_rms = (
                compute_rms_100ms(carryover_mic, wav_sr)
                if carryover_mic is not None
                else np.full_like(d_rms, SILENCE_DBFS)
            )
            block_dynamics = {"has_isolated_mic": has_isolated_mic, "mic_rms": m_rms, "discord_rms": d_rms}
            mix_tail = build_balanced_mix_array(carryover_mic, carryover_disc, has_isolated_mic=has_isolated_mic)
            tail_segs = _transcribe_block(
                model,
                mix_tail,
                carryover_mic,
                carryover_disc,
                eff_offset_sec,
                block_dynamics,
                initial_prompt,
                separate_tracks=separate_tracks,
            )
            recorder.record(tail_segs, emit_log=False)
            carryover_disc = None
            carryover_mic = None

        # Garantir término limpo do FFmpeg e salvar metadados completos da extração
        if extractor is not None:
            extractor.wait_finished()
            single_pass_norm_ready = bool(norm_output_mkv and extractor.returncode == 0 and norm_output_mkv.exists())
            actual_duration = max(chunk_offset_sec, total_duration)
            seg_meta_path.write_text(
                json.dumps(
                    {
                        "mkv_sig": mkv_sig,
                        "mode": "segmented",
                        "extract_completed": True,
                        "single_pass_norm_completed": single_pass_norm_ready,
                        "has_isolated_mic": has_isolated_mic,
                        "has_soundpad": has_soundpad,
                        "stream_count": stream_count,
                        "num_chunks": len(chunk_timeline),
                        "duration": actual_duration,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            total_duration = actual_duration
        else:
            total_duration = max(chunk_offset_sec, total_duration)

        if not skip_whisper:
            _log_whisper_summary(
                t_trans_start=t_trans_start,
                total_duration=total_duration,
                total_segments=len(recorder.raw_segments),
                host_count=recorder.host_count,
                discord_count=recorder.discord_count,
            )
    finally:
        if extractor is not None and not extractor.done_event.is_set():
            extractor.terminate()
        if model is not None:
            del model
        release_whisper_model()
        gc.collect()

    _log_memory_status("[MEMÓRIA PÓS-WHISPER]")

    # Calcular telemetria global de hype lendo os blocos direto do SSD (~3-5s para 10h, ~20 MB RAM)
    if progress_callback:
        progress_callback("Analisando telemetria de energia, risadas e Soundpad no SSD...", 0.79)
    hype_scores = analyze_segmented_hype(
        seg_dir=seg_dir,
        num_chunks=len(chunk_timeline),
        chunk_offsets=[t[0] for t in chunk_timeline],
        has_isolated_mic=has_isolated_mic,
        has_soundpad=has_soundpad,
    )
    gc.collect()

    # Identificação de vozes, exportação SRT e checkpoint final pós-SpeechBrain
    return _finalize_transcription_result(
        audio_source_path=seg_dir,
        raw_segments=raw_segments,
        has_isolated_mic=has_isolated_mic,
        hype_scores=hype_scores,
        total_duration=total_duration,
        mkv_sig=mkv_sig,
        temp_dir=temp_dir,
        output_srt_path=output_srt_path,
        progress_callback=progress_callback,
        chunk_timeline=chunk_timeline,
        include_single_pass_norm_mkv=True,
        single_pass_norm_mkv=str(norm_output_mkv) if single_pass_norm_ready else None,
    )
