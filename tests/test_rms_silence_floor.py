"""Testes de regressão para o piso de silêncio (-120 dBFS) nos fallbacks de RMS."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import soundfile as sf

from app import audio_pipeline
from app.audio_pipeline import analyze_audio_dynamics, compute_rms_100ms, is_host_speaking
from app.transcription import pipeline
from app.transcription.audio_tracks import _mic_segment_is_real

EXPECTED_SILENCE_DBFS = -120.0


def _fake_whisper_segment(start: float, end: float, text: str) -> SimpleNamespace:
    return SimpleNamespace(start=start, end=end, text=text, words=[])


def test_compute_rms_100ms_retorna_piso_silencio_para_audio_vazio_ou_curto():
    empty_rms = compute_rms_100ms(np.array([], dtype=np.float32), sample_rate=16000)
    short_50ms = compute_rms_100ms(np.zeros(800, dtype=np.float32), sample_rate=16000)

    assert empty_rms.dtype == np.float32
    assert short_50ms.dtype == np.float32
    assert np.array_equal(empty_rms, np.array([EXPECTED_SILENCE_DBFS], dtype=np.float32))
    assert np.array_equal(short_50ms, np.array([EXPECTED_SILENCE_DBFS], dtype=np.float32))


def test_analyze_audio_dynamics_retorna_piso_silencio_para_wav_curto(tmp_path: Path):
    sr = 16000
    mic_wav = tmp_path / "mic.wav"
    disc_wav = tmp_path / "disc.wav"
    short_audio = np.zeros(800, dtype=np.float32)  # 50 ms (< 100 ms)
    sf.write(str(mic_wav), short_audio, sr)
    sf.write(str(disc_wav), short_audio, sr)

    dynamics = analyze_audio_dynamics(mic_wav, disc_wav, has_isolated_mic=True, sample_rate=sr)

    assert dynamics["mic_rms"].dtype == np.float32
    assert dynamics["discord_rms"].dtype == np.float32
    assert np.array_equal(dynamics["mic_rms"], np.array([EXPECTED_SILENCE_DBFS], dtype=np.float32))
    assert np.array_equal(dynamics["discord_rms"], np.array([EXPECTED_SILENCE_DBFS], dtype=np.float32))
    assert not _mic_segment_is_real(dynamics["mic_rms"], 0.0, 0.05)
    assert not is_host_speaking(0.0, 0.05, dynamics)


def test_filtros_de_microfone_rejeitam_silencio_curto_e_faixa_ausente():
    short_mic_rms = compute_rms_100ms(np.zeros(800, dtype=np.float32), sample_rate=16000)
    assert not _mic_segment_is_real(short_mic_rms, 0.0, 0.05)
    assert not is_host_speaking(
        0.0,
        0.05,
        {
            "has_isolated_mic": True,
            "mic_rms": short_mic_rms,
            "discord_rms": np.array([-23.0], dtype=np.float32),
        },
    )

    silence_floor = getattr(audio_pipeline, "SILENCE_DBFS", EXPECTED_SILENCE_DBFS)
    assert silence_floor == EXPECTED_SILENCE_DBFS
    d_rms = np.full(20, -23.0, dtype=np.float32)
    m_rms = np.full_like(d_rms, silence_floor)
    assert not _mic_segment_is_real(m_rms, 0.0, 2.0)
    assert not is_host_speaking(
        0.0,
        2.0,
        {"has_isolated_mic": True, "mic_rms": m_rms, "discord_rms": d_rms},
    )


def test_transcribe_block_sem_mic_work_preserva_discord(monkeypatch):
    sr = 16000
    t = np.linspace(0.0, 2.0, sr * 2, endpoint=False, dtype=np.float32)
    disc_work = (0.1 * np.sin(2.0 * np.pi * 440.0 * t)).astype(np.float32)
    d_rms = compute_rms_100ms(disc_work, sr)
    silence_floor = getattr(audio_pipeline, "SILENCE_DBFS", EXPECTED_SILENCE_DBFS)
    m_rms = np.full_like(d_rms, silence_floor)
    block_dynamics = {"has_isolated_mic": True, "mic_rms": m_rms, "discord_rms": d_rms}

    monkeypatch.setattr(
        pipeline,
        "_transcribe_with_whisper",
        lambda model, audio, initial_prompt, hotwords="": (
            [_fake_whisper_segment(0.2, 1.5, "fala exclusiva do amigo")],
            None,
        ),
    )

    segs = pipeline._transcribe_block(
        model=object(),
        mix_chunk=disc_work,
        mic_work=None,
        disc_work=disc_work,
        eff_offset_sec=0.0,
        block_dynamics=block_dynamics,
        initial_prompt="",
        separate_tracks=True,
    )

    assert len(segs) == 1
    assert segs[0]["speaker"] == "Discord"


def test_pipeline_segmentado_e_sobra_sem_mic_usam_piso_silencio_e_preservam_discord(tmp_path: Path, monkeypatch):
    mkv = tmp_path / "gravacao.mkv"
    mkv.write_bytes(b"fake-mkv-content")
    sr = 16000
    t = np.linspace(0.0, 2.0, sr * 2, endpoint=False, dtype=np.float32)
    disc_audio = (0.1 * np.sin(2.0 * np.pi * 440.0 * t)).astype(np.float32)

    work_dir = tmp_path / "work"
    seg_dir = work_dir / "seg"
    seg_dir.mkdir(parents=True)
    # Cria apenas disc_0000.wav (sem mic_0000.wav) com has_isolated_mic=True
    sf.write(str(seg_dir / "disc_0000.wav"), disc_audio, sr)

    class _FakeExtractor:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self.stream_count = 6
            self.has_isolated_mic = True
            self.has_soundpad = False
            self.total_dur = 2.0
            self.returncode = 0
            self.done_event = threading.Event()

        def start(self) -> None:
            pass

        def wait_for_prebuffer(self, *args: Any, **kwargs: Any) -> None:
            pass

        def wait_for_chunk(self, idx: int) -> bool:
            return idx == 0

        def ready_chunk_count(self) -> int:
            return 1

        def wait_finished(self) -> None:
            self.done_event.set()

        def terminate(self) -> None:
            self.done_event.set()

    monkeypatch.setattr(pipeline, "SegmentedAudioExtractor", _FakeExtractor)
    monkeypatch.setattr(pipeline, "release_whisper_model", lambda: None)
    monkeypatch.setattr(pipeline, "_log_memory_status", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "export_srt_file", lambda segs, path: Path(path).write_text("srt", encoding="utf-8"))
    monkeypatch.setattr(pipeline, "get_whisper_model", lambda: object())
    monkeypatch.setattr(pipeline, "analyze_segmented_hype", lambda **k: [])
    monkeypatch.setattr(
        pipeline,
        "_identify_discord_speakers",
        lambda audio_path, raw_segments, **k: (raw_segments, {}),
    )
    # Força sobra de 0.5s (8000 >= 1600 amostras) com carryover_mic=None
    monkeypatch.setattr(pipeline, "_find_tail_silence_split", lambda audio, **k: int(sr * 1.5))
    monkeypatch.setattr(
        pipeline,
        "_transcribe_with_whisper",
        lambda model, audio, initial_prompt, hotwords="": (
            [_fake_whisper_segment(0.1, min(0.4, len(audio) / float(sr)), "fala do amigo no discord")],
            None,
        ),
    )

    captured_m_rms: list[np.ndarray] = []
    real_transcribe_block = pipeline._transcribe_block

    def _spy_transcribe_block(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        block_dynamics = args[5]
        captured_m_rms.append(block_dynamics["mic_rms"].copy())
        return real_transcribe_block(*args, **kwargs)

    monkeypatch.setattr(pipeline, "_transcribe_block", _spy_transcribe_block)

    stat = mkv.stat()
    mkv_sig = f"{mkv.name}|{stat.st_size}|{int(stat.st_mtime)}"
    res = pipeline._run_parallel_segmented_pipeline(
        mkv_path=mkv,
        mkv_sig=mkv_sig,
        temp_dir=work_dir,
        output_srt_path=tmp_path / "out.srt",
        segment_sec=2,
        prebuffer_chunks=1,
        separate_tracks=True,
    )

    # 1ª chamada: bloco principal (mic_work=None); 2ª chamada: sobra final (carryover_mic=None)
    assert len(captured_m_rms) == 2
    for m_rms in captured_m_rms:
        assert m_rms.dtype == np.float32
        assert np.all(m_rms == EXPECTED_SILENCE_DBFS)

    assert len(res["segments"]) == 2
    assert all(seg["speaker"] == "Discord" for seg in res["segments"])
    assert res["has_isolated_mic"] is True

    seg_meta = json.loads((work_dir / "extract_meta.json").read_text(encoding="utf-8"))
    assert seg_meta["has_isolated_mic"] is True
