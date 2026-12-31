"""Testes unitários, de integração e de regressão para checkpoints JSONL do Whisper."""

import json
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

from app.transcription import pipeline
from app.transcription.checkpoint import (
    FINAL_TRANSCRIPTION_CHECKPOINT,
    WHISPER_CHECKPOINT_JSONL,
    WHISPER_CHECKPOINT_LEGACY_JSON,
    append_whisper_chunk,
    cleanup_whisper_checkpoints,
    load_final_transcription_checkpoint,
    load_whisper_checkpoint,
    save_final_transcription_checkpoint,
)


def _sample_seg(idx: int, speaker: str = "Discord") -> dict[str, Any]:
    start = round(idx * 2.4, 2)
    return {
        "start": start,
        "end": round(start + 1.8, 2),
        "speaker": speaker,
        "text": f"Fala de teste número {idx} com acentuação: ação, coração, você!",
    }


def test_segmented_roundtrip_and_carryover(tmp_path: Path):
    sig = "live.mkv|1048576|1700000000"
    seg1 = [_sample_seg(1, "Anfitrião"), _sample_seg(2, "Discord")]
    seg2 = [_sample_seg(3, "Discord")]

    append_whisper_chunk(
        tmp_path,
        mkv_sig=sig,
        mode="segmented",
        chunk_index=1,
        segments=seg1,
        host_count=1,
        discord_count=1,
        carryover_sec=3.25,
    )
    append_whisper_chunk(
        tmp_path,
        mkv_sig=sig,
        mode="segmented",
        chunk_index=2,
        segments=seg2,
        host_count=1,
        discord_count=2,
        carryover_sec=1.75,
    )

    loaded = load_whisper_checkpoint(tmp_path, mkv_sig=sig, mode="segmented")
    assert loaded is not None
    assert loaded["completed_chunks"] == 2
    assert loaded["carryover_sec"] == 1.75
    assert loaded["host_count"] == 1
    assert loaded["discord_count"] == 2
    assert loaded["raw_segments"] == seg1 + seg2
    assert loaded["migrated_from_legacy"] is False


def test_legacy_roundtrip_and_chunk_bounds(tmp_path: Path):
    sig = "old.mkv|500000|1700000001"
    bounds = [(0, 4800000), (4800000, 9600000), (9600000, 12000000)]
    seg1 = [_sample_seg(1, "Anfitrião")]
    seg2 = [_sample_seg(2, "Discord"), _sample_seg(3, "Discord")]

    append_whisper_chunk(
        tmp_path,
        mkv_sig=sig,
        mode="legacy",
        chunk_index=1,
        segments=seg1,
        host_count=1,
        discord_count=0,
        chunk_bounds=bounds,
    )
    append_whisper_chunk(
        tmp_path,
        mkv_sig=sig,
        mode="legacy",
        chunk_index=2,
        segments=seg2,
        host_count=1,
        discord_count=2,
        chunk_bounds=bounds,
    )

    loaded = load_whisper_checkpoint(
        tmp_path,
        mkv_sig=sig,
        mode="legacy",
        chunk_bounds=bounds,
        max_chunks=len(bounds),
    )
    assert loaded is not None
    assert loaded["last_completed_chunk"] == 2
    assert loaded["host_count"] == 1
    assert loaded["discord_count"] == 2
    assert loaded["raw_segments"] == seg1 + seg2

    # chunk_bounds incompatível deve reiniciar do bloco 1
    mismatched = load_whisper_checkpoint(
        tmp_path,
        mkv_sig=sig,
        mode="legacy",
        chunk_bounds=[(0, 4800000), (4800000, 9000000)],
        max_chunks=2,
    )
    assert mismatched is None


def test_migrate_legacy_json_segmented_and_second_crash_safety(tmp_path: Path):
    sig = "video.mkv|9999|1700000002"
    legacy_segs = [_sample_seg(1, "Anfitrião"), _sample_seg(2, "Discord")]
    legacy_path = tmp_path / WHISPER_CHECKPOINT_LEGACY_JSON
    jsonl_path = tmp_path / WHISPER_CHECKPOINT_JSONL

    legacy_path.write_text(
        json.dumps(
            {
                "mkv_sig": sig,
                "mode": "segmented",
                "completed_chunks": 2,
                "carryover_sec": 4.5,
                "raw_segments": legacy_segs,
                "host_count": 1,
                "discord_count": 1,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # 1ª retomada: lê do legado e inicializa whisper_checkpoint.jsonl atomicamente
    first_load = load_whisper_checkpoint(tmp_path, mkv_sig=sig, mode="segmented")
    assert first_load is not None
    assert first_load["migrated_from_legacy"] is True
    assert first_load["completed_chunks"] == 2
    assert first_load["carryover_sec"] == 4.5
    assert first_load["raw_segments"] == legacy_segs
    assert jsonl_path.exists()
    assert legacy_path.exists()  # só é removido no próximo append

    # 2ª retomada (simulando nova queda antes do próximo append): carrega do jsonl sem perder nada
    second_load = load_whisper_checkpoint(tmp_path, mkv_sig=sig, mode="segmented")
    assert second_load is not None
    assert second_load["migrated_from_legacy"] is False
    assert second_load["completed_chunks"] == 2
    assert second_load["raw_segments"] == legacy_segs

    # Próximo append anexa o bloco 3 e remove whisper_checkpoint.json legado
    seg3 = [_sample_seg(3, "Discord")]
    append_whisper_chunk(
        tmp_path,
        mkv_sig=sig,
        mode="segmented",
        chunk_index=3,
        segments=seg3,
        host_count=1,
        discord_count=2,
        carryover_sec=0.5,
    )
    assert not legacy_path.exists()

    third_load = load_whisper_checkpoint(tmp_path, mkv_sig=sig, mode="segmented")
    assert third_load is not None
    assert third_load["completed_chunks"] == 3
    assert third_load["carryover_sec"] == 0.5
    assert third_load["raw_segments"] == legacy_segs + seg3


def test_truncated_trailing_line_recovery_and_subsequent_append(tmp_path: Path):
    sig = "crash.mkv|4242|1700000003"
    seg1 = [_sample_seg(1, "Anfitrião")]
    seg2 = [_sample_seg(2, "Discord")]

    jsonl_path = append_whisper_chunk(
        tmp_path,
        mkv_sig=sig,
        mode="segmented",
        chunk_index=1,
        segments=seg1,
        host_count=1,
        discord_count=0,
        carryover_sec=1.2,
    )
    append_whisper_chunk(
        tmp_path,
        mkv_sig=sig,
        mode="segmented",
        chunk_index=2,
        segments=seg2,
        host_count=1,
        discord_count=1,
        carryover_sec=2.3,
    )
    valid_size = jsonl_path.stat().st_size

    # Simular queda no meio do append do chunk 3
    with open(jsonl_path, "ab") as fh:
        fh.write(b'{"type": "chunk", "completed_chunks": 3, "segments": [{"start": 10.0, "text": "cortad')

    assert jsonl_path.stat().st_size > valid_size

    recovered = load_whisper_checkpoint(tmp_path, mkv_sig=sig, mode="segmented")
    assert recovered is not None
    assert recovered["completed_chunks"] == 2
    assert recovered["carryover_sec"] == 2.3
    assert recovered["raw_segments"] == seg1 + seg2
    assert jsonl_path.stat().st_size == valid_size

    # Novo append após truncamento deve manter o arquivo totalmente analisável
    seg3 = [_sample_seg(3, "Anfitrião")]
    append_whisper_chunk(
        tmp_path,
        mkv_sig=sig,
        mode="segmented",
        chunk_index=3,
        segments=seg3,
        host_count=2,
        discord_count=1,
        carryover_sec=0.0,
    )
    reloaded = load_whisper_checkpoint(tmp_path, mkv_sig=sig, mode="segmented")
    assert reloaded is not None
    assert reloaded["completed_chunks"] == 3
    assert reloaded["raw_segments"] == seg1 + seg2 + seg3


def test_corrupted_header_or_middle_line_resets_cleanly(tmp_path: Path):
    sig = "corrupt.mkv|1234|1700000004"
    jsonl_path = tmp_path / WHISPER_CHECKPOINT_JSONL

    # 1. Cabeçalho corrompido
    jsonl_path.write_text("{header quebrado\n", encoding="utf-8")
    assert load_whisper_checkpoint(tmp_path, mkv_sig=sig, mode="segmented") is None
    assert not jsonl_path.exists()

    # 2. Linha intermediária corrompida (cabeçalho válido, linha 2 quebrada, linha 3 válida)
    lines = [
        json.dumps({"type": "header", "mkv_sig": sig, "mode": "segmented"}),
        '{"type": "chunk", "completed_chunks": 1, "segments": [BROKEN',
        json.dumps(
            {
                "type": "chunk",
                "completed_chunks": 2,
                "carryover_sec": 0.0,
                "host_count": 1,
                "discord_count": 0,
                "segments": [_sample_seg(2)],
            }
        ),
    ]
    jsonl_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert load_whisper_checkpoint(tmp_path, mkv_sig=sig, mode="segmented") is None
    assert not jsonl_path.exists()

    # Novo append a partir do bloco 1 cria cabeçalho limpo
    seg1 = [_sample_seg(1)]
    append_whisper_chunk(
        tmp_path,
        mkv_sig=sig,
        mode="segmented",
        chunk_index=1,
        segments=seg1,
        host_count=0,
        discord_count=1,
    )
    loaded = load_whisper_checkpoint(tmp_path, mkv_sig=sig, mode="segmented")
    assert loaded is not None
    assert loaded["completed_chunks"] == 1
    assert loaded["raw_segments"] == seg1


def test_mismatched_mkv_sig_restarts_and_overwrites(tmp_path: Path):
    old_sig = "video_a.mkv|100|1"
    new_sig = "video_b.mkv|200|2"

    append_whisper_chunk(
        tmp_path,
        mkv_sig=old_sig,
        mode="segmented",
        chunk_index=1,
        segments=[_sample_seg(1)],
        host_count=0,
        discord_count=1,
    )

    assert load_whisper_checkpoint(tmp_path, mkv_sig=new_sig, mode="segmented") is None

    new_seg = [_sample_seg(99)]
    append_whisper_chunk(
        tmp_path,
        mkv_sig=new_sig,
        mode="segmented",
        chunk_index=1,
        segments=new_seg,
        host_count=0,
        discord_count=1,
    )
    loaded = load_whisper_checkpoint(tmp_path, mkv_sig=new_sig, mode="segmented")
    assert loaded is not None
    assert loaded["raw_segments"] == new_seg


def test_duplicate_chunk_ignored_and_empty_chunk_advances_progress(tmp_path: Path):
    sig = "silent.mkv|777|1700000005"
    seg1 = [_sample_seg(1, "Anfitrião")]

    append_whisper_chunk(
        tmp_path,
        mkv_sig=sig,
        mode="segmented",
        chunk_index=1,
        segments=seg1,
        host_count=1,
        discord_count=0,
        carryover_sec=1.0,
    )
    # Chunk 2 silencioso (sem segmentos), mas avança completed_chunks e carryover_sec
    append_whisper_chunk(
        tmp_path,
        mkv_sig=sig,
        mode="segmented",
        chunk_index=2,
        segments=[],
        host_count=1,
        discord_count=0,
        carryover_sec=2.5,
    )
    # Duplicata / índice não monotônico (chunk 2 repetido e chunk 1 antigo)
    append_whisper_chunk(
        tmp_path,
        mkv_sig=sig,
        mode="segmented",
        chunk_index=2,
        segments=[_sample_seg(999, "Discord")],
        host_count=99,
        discord_count=99,
        carryover_sec=9.9,
    )

    loaded = load_whisper_checkpoint(tmp_path, mkv_sig=sig, mode="segmented")
    assert loaded is not None
    assert loaded["completed_chunks"] == 2
    assert loaded["carryover_sec"] == 2.5
    assert loaded["host_count"] == 1
    assert loaded["discord_count"] == 0
    assert loaded["raw_segments"] == seg1


def test_cleanup_whisper_checkpoints_preserves_final_checkpoint(tmp_path: Path):
    final_ckpt = tmp_path / "transcription_checkpoint.json"
    final_ckpt.write_text('{"ok": true}', encoding="utf-8")

    for name in (
        WHISPER_CHECKPOINT_JSONL,
        WHISPER_CHECKPOINT_JSONL + ".tmp",
        WHISPER_CHECKPOINT_LEGACY_JSON,
        "whisper_checkpoint.tmp",
    ):
        (tmp_path / name).write_text("temp", encoding="utf-8")

    cleanup_whisper_checkpoints(tmp_path)

    assert final_ckpt.exists()
    assert not (tmp_path / WHISPER_CHECKPOINT_JSONL).exists()
    assert not (tmp_path / (WHISPER_CHECKPOINT_JSONL + ".tmp")).exists()
    assert not (tmp_path / WHISPER_CHECKPOINT_LEGACY_JSON).exists()
    assert not (tmp_path / "whisper_checkpoint.tmp").exists()


def test_pipeline_segmented_and_legacy_cleanup_after_final_checkpoint(tmp_path: Path, monkeypatch):
    mkv = tmp_path / "partida.mkv"
    mkv.write_bytes(b"fake-mkv-content")
    stat = mkv.stat()
    mkv_sig = f"{mkv.name}|{stat.st_size}|{int(stat.st_mtime)}"
    sr = 16000

    monkeypatch.setattr(pipeline, "release_whisper_model", lambda: None)
    monkeypatch.setattr(pipeline, "_log_memory_status", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "export_srt_file", lambda segs, path: Path(path).write_text("srt", encoding="utf-8"))
    monkeypatch.setattr(pipeline, "get_whisper_model", lambda: object())
    monkeypatch.setattr(
        pipeline,
        "_identify_discord_speakers",
        lambda audio_path, raw_segments, **k: (raw_segments, {}),
    )

    # 1. Caminho segmentado com 2 blocos, retomando a partir do bloco 1 com carryover
    seg_work = tmp_path / "seg_work"
    seg_dir = seg_work / "seg"
    seg_dir.mkdir(parents=True)
    sf.write(str(seg_dir / "disc_0000.wav"), np.zeros(sr * 2, dtype="float32"), sr)
    sf.write(str(seg_dir / "disc_0001.wav"), np.zeros(sr * 2, dtype="float32"), sr)
    (seg_work / "extract_meta.json").write_text(
        json.dumps(
            {
                "mkv_sig": mkv_sig,
                "mode": "segmented",
                "extract_completed": True,
                "has_isolated_mic": False,
                "has_soundpad": False,
                "stream_count": 1,
                "num_chunks": 2,
                "duration": 4.0,
            }
        ),
        encoding="utf-8",
    )
    append_whisper_chunk(
        seg_work,
        mkv_sig=mkv_sig,
        mode="segmented",
        chunk_index=1,
        segments=[{"start": 0.2, "end": 1.0, "speaker": "Discord", "text": "bloco 1"}],
        host_count=0,
        discord_count=1,
        carryover_sec=0.5,
    )

    seen_offsets: list[float] = []

    def _fake_transcribe_block(model, mix_chunk, mic_work, disc_work, eff_offset_sec, *a, **k):
        seen_offsets.append(eff_offset_sec)
        return [{"start": eff_offset_sec + 0.1, "end": eff_offset_sec + 0.8, "speaker": "Discord", "text": "bloco 2"}]

    monkeypatch.setattr(pipeline, "_transcribe_block", _fake_transcribe_block)
    monkeypatch.setattr(pipeline, "analyze_segmented_hype", lambda **k: [])

    res_seg = pipeline.run_transcription_pipeline(mkv, seg_work, tmp_path / "seg.srt")
    # Bloco 0 terminou em 2.0s com carryover 0.5s -> eff_offset_sec do bloco 1 deve ser 1.5s
    assert seen_offsets == [1.5]
    assert [s["text"] for s in res_seg["segments"]] == ["bloco 1", "bloco 2"]
    assert (seg_work / "transcription_checkpoint.json").exists()
    assert not (seg_work / WHISPER_CHECKPOINT_JSONL).exists()
    assert not (seg_work / WHISPER_CHECKPOINT_LEGACY_JSON).exists()

    # 2. Caminho legado com 2 blocos, retomando do bloco 1 e gravando o bloco 2
    legacy_dir = tmp_path / "legacy_work"
    legacy_dir.mkdir()
    sf.write(str(legacy_dir / "track2_mic.wav"), np.zeros(sr * 2, dtype="float32"), sr)
    sf.write(str(legacy_dir / "track3_discord.wav"), np.zeros(sr * 2, dtype="float32"), sr)
    sf.write(str(legacy_dir / "balanced_mix.wav"), np.zeros(sr * 2, dtype="float32"), sr)
    (legacy_dir / "extract_meta.json").write_text(
        json.dumps({"mkv_sig": mkv_sig, "has_isolated_mic": True, "stream_count": 6}),
        encoding="utf-8",
    )
    bounds = [(0, sr), (sr, sr * 2)]
    monkeypatch.setattr(pipeline, "_find_chunk_boundaries", lambda *a, **k: (bounds, sr))
    monkeypatch.setattr(
        pipeline,
        "analyze_audio_dynamics",
        lambda *a, **k: {"duration": 2.0, "has_isolated_mic": True, "hype_scores": []},
    )
    append_whisper_chunk(
        legacy_dir,
        mkv_sig=mkv_sig,
        mode="legacy",
        chunk_index=1,
        segments=[{"start": 0.1, "end": 0.9, "speaker": "Discord", "text": "legado 1"}],
        host_count=0,
        discord_count=1,
        chunk_bounds=bounds,
    )

    class _LegacyModel:
        def transcribe(self, *a, **k):
            return [object()], None

    monkeypatch.setattr(pipeline, "get_whisper_model", lambda: _LegacyModel())
    monkeypatch.setattr(
        pipeline,
        "_refine_whisper_segment",
        lambda s, offset, *a, **k: [
            {"start": offset + 0.1, "end": offset + 0.8, "speaker": "Discord", "text": "legado 2"}
        ],
    )

    res_legacy = pipeline.run_transcription_pipeline(mkv, legacy_dir, tmp_path / "legacy.srt")
    assert [s["text"] for s in res_legacy["segments"]] == ["legado 1", "legado 2"]
    assert (legacy_dir / "transcription_checkpoint.json").exists()
    assert not (legacy_dir / WHISPER_CHECKPOINT_JSONL).exists()
    assert not (legacy_dir / WHISPER_CHECKPOINT_LEGACY_JSON).exists()


def test_linear_bytes_regression_96_chunks_125_segments(tmp_path: Path):
    """96 blocos (8h) x 125 segmentos deve gravar bytes O(S) (< 2.5 MiB), nunca O(C^2) (~75 MiB)."""
    sig = "8h_stream.mkv|10737418240|1700000099"
    num_chunks = 96
    segs_per_chunk = 125
    total_written_bytes = 0
    host_count = 0
    discord_count = 0
    prev_size = 0

    for c_idx in range(1, num_chunks + 1):
        chunk_segs = []
        for j in range(segs_per_chunk):
            global_idx = (c_idx - 1) * segs_per_chunk + j
            speaker = "Anfitrião" if global_idx % 2 == 0 else "Discord"
            if speaker == "Anfitrião":
                host_count += 1
            else:
                discord_count += 1
            chunk_segs.append(_sample_seg(global_idx, speaker))

        jsonl_path = append_whisper_chunk(
            tmp_path,
            mkv_sig=sig,
            mode="segmented",
            chunk_index=c_idx,
            segments=chunk_segs,
            host_count=host_count,
            discord_count=discord_count,
            carryover_sec=1.5,
        )
        cur_size = jsonl_path.stat().st_size
        delta = cur_size - prev_size
        assert delta > 0
        total_written_bytes += delta
        prev_size = cur_size

    # Escrita linear deve ficar bem abaixo de 2.5 MiB (tipicamente ~1.5-2.0 MiB vs ~75 MiB quadrático)
    assert total_written_bytes < int(2.5 * 1024 * 1024)
    assert (tmp_path / WHISPER_CHECKPOINT_JSONL).stat().st_size == total_written_bytes

    loaded = load_whisper_checkpoint(tmp_path, mkv_sig=sig, mode="segmented")
    assert loaded is not None
    assert loaded["completed_chunks"] == num_chunks
    assert len(loaded["raw_segments"]) == num_chunks * segs_per_chunk
    assert loaded["host_count"] == host_count
    assert loaded["discord_count"] == discord_count


def test_linha_corrompida_no_meio_preserva_os_blocos_anteriores(tmp_path: Path):
    comum = {"mkv_sig": "disco.mkv|1|1", "mode": "segmented", "host_count": 0, "discord_count": 0}
    for i in (1, 2):
        append_whisper_chunk(tmp_path, chunk_index=i, segments=[_sample_seg(i)], **comum)
    with open(tmp_path / WHISPER_CHECKPOINT_JSONL, "a", encoding="utf-8") as fh:
        fh.write('{"type": "chunk", "completed_ch')  # disco encheu no meio do bloco 3
    append_whisper_chunk(tmp_path, chunk_index=4, segments=[_sample_seg(4)], **comum)

    lido = load_whisper_checkpoint(tmp_path, mkv_sig="disco.mkv|1|1", mode="segmented")

    assert lido is not None
    assert lido["completed_chunks"] == 2
    assert lido["raw_segments"] == [_sample_seg(1), _sample_seg(2)]


def test_final_transcription_checkpoint_roundtrip_and_cleanup(tmp_path: Path):
    sig = "final.mkv|2048|1700000100"
    segs = [_sample_seg(1, "Anfitrião"), _sample_seg(2, "Discord")]
    hype = [{"start": 0.0, "score": 77}]
    samples = {"Amigo 1": {"known": False, "segment_count": 1}}

    append_whisper_chunk(
        tmp_path,
        mkv_sig=sig,
        mode="segmented",
        chunk_index=1,
        segments=segs,
        host_count=1,
        discord_count=1,
    )
    assert (tmp_path / WHISPER_CHECKPOINT_JSONL).exists()

    saved_path = save_final_transcription_checkpoint(
        tmp_path,
        mkv_sig=sig,
        duration=12.5,
        segments=segs,
        hype_scores=hype,
        speaker_samples=samples,
        has_isolated_mic=True,
    )
    assert saved_path == tmp_path / FINAL_TRANSCRIPTION_CHECKPOINT
    assert saved_path.exists()
    assert not (tmp_path / WHISPER_CHECKPOINT_JSONL).exists()
    assert not saved_path.with_suffix(".tmp").exists()

    loaded = load_final_transcription_checkpoint(tmp_path, mkv_sig=sig)
    assert loaded == {
        "mkv_sig": sig,
        "duration": 12.5,
        "segments": segs,
        "hype_scores": hype,
        "speaker_samples": samples,
        "has_isolated_mic": True,
    }
    assert load_final_transcription_checkpoint(tmp_path, mkv_sig="outro.mkv|1|1") is None


def test_pipeline_legacy_and_segmented_parity(tmp_path: Path, monkeypatch, capsys):
    """Garante que os fluxos legado e segmentado usam os mesmos parâmetros do Whisper,
    o mesmo esquema de checkpoint final e os mesmos passos de finalização."""
    mkv = tmp_path / "paridade.mkv"
    mkv.write_bytes(b"fake-mkv-parity")
    stat = mkv.stat()
    mkv_sig = f"{mkv.name}|{stat.st_size}|{int(stat.st_mtime)}"
    sr = 16000
    hype_payload = [{"start": 0.0, "score": 55}]
    samples_payload = {"Amigo 1": {"known": False, "segment_count": 1}}
    long_text = "A" * 95

    monkeypatch.setattr(pipeline, "release_whisper_model", lambda: None)
    monkeypatch.setattr(pipeline, "_log_memory_status", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "build_whisper_initial_prompt", lambda **k: "prompt-paridade")

    def _run_both(mode: str) -> dict[str, Any]:
        work_dir = tmp_path / f"work_{mode}"
        srt_path = tmp_path / f"{mode}.srt"
        transcribe_kwargs: list[dict[str, Any]] = []
        steps: list[str] = []
        progress_events: list[tuple[str, float]] = []

        class _RecordingWhisper:
            def transcribe(self, audio, **kwargs):
                transcribe_kwargs.append(kwargs)
                return [object(), object(), object()], None

        wall_clock = iter([10.0, 10.2, 10.6, 12.0, 13.0, 15.0])
        monkeypatch.setattr(pipeline.time, "time", lambda: next(wall_clock, 20.0))
        monkeypatch.setattr(pipeline, "get_whisper_model", lambda: _RecordingWhisper())

        seg_iter = iter(
            [
                [{"start": 0.2, "end": 1.0, "speaker": "Anfitrião", "text": long_text}],
                [{"start": 1.0, "end": 1.4, "speaker": "Discord", "text": "fala throttled"}],
                [{"start": 1.5, "end": 1.9, "speaker": "Discord", "text": "fala curta"}],
            ]
        )
        monkeypatch.setattr(pipeline, "_refine_whisper_segment", lambda *a, **k: next(seg_iter))

        def _spy_identify(
            audio_path, raw_segments, exclude_host, progress_callback=None, chunk_timeline=None, hype_scores=None
        ):
            steps.append("identify")
            return raw_segments, samples_payload

        def _spy_export(segs, path):
            steps.append("export_srt")
            Path(path).write_text(f"srt:{len(segs)}", encoding="utf-8")

        monkeypatch.setattr(pipeline, "_identify_discord_speakers", _spy_identify)
        monkeypatch.setattr(pipeline, "export_srt_file", _spy_export)

        if mode == "legacy":
            work_dir.mkdir()
            sf.write(str(work_dir / "track2_mic.wav"), np.zeros(sr * 2, dtype="float32"), sr)
            sf.write(str(work_dir / "track3_discord.wav"), np.zeros(sr * 2, dtype="float32"), sr)
            sf.write(str(work_dir / "balanced_mix.wav"), np.zeros(sr * 2, dtype="float32"), sr)
            (work_dir / "extract_meta.json").write_text(
                json.dumps({"mkv_sig": mkv_sig, "has_isolated_mic": False, "stream_count": 1}),
                encoding="utf-8",
            )
            monkeypatch.setattr(pipeline, "_find_chunk_boundaries", lambda *a, **k: ([(0, sr * 2)], sr))
            monkeypatch.setattr(
                pipeline,
                "analyze_audio_dynamics",
                lambda *a, **k: {"duration": 2.0, "has_isolated_mic": False, "hype_scores": hype_payload},
            )
        else:
            seg_dir = work_dir / "seg"
            seg_dir.mkdir(parents=True)
            sf.write(str(seg_dir / "disc_0000.wav"), np.zeros(sr * 2, dtype="float32"), sr)
            (work_dir / "extract_meta.json").write_text(
                json.dumps(
                    {
                        "mkv_sig": mkv_sig,
                        "mode": "segmented",
                        "extract_completed": True,
                        "has_isolated_mic": False,
                        "has_soundpad": False,
                        "stream_count": 1,
                        "num_chunks": 1,
                        "duration": 2.0,
                    }
                ),
                encoding="utf-8",
            )
            monkeypatch.setattr(pipeline, "analyze_segmented_hype", lambda **k: hype_payload)

        capsys.readouterr()
        res = pipeline.run_transcription_pipeline(
            mkv,
            work_dir,
            srt_path,
            progress_callback=lambda msg, pct: progress_events.append((msg, pct)),
        )
        out = capsys.readouterr().out
        ckpt_data = json.loads((work_dir / FINAL_TRANSCRIPTION_CHECKPOINT).read_text(encoding="utf-8"))
        return {
            "res": res,
            "kwargs": transcribe_kwargs,
            "steps": steps,
            "progress": progress_events,
            "out": out,
            "ckpt": ckpt_data,
            "work_dir": work_dir,
        }

    legacy = _run_both("legacy")
    segmented = _run_both("segmented")

    # 1. Mesmos 10 argumentos nomeados para model.transcribe
    assert len(legacy["kwargs"]) == 1
    assert len(segmented["kwargs"]) == 1
    assert legacy["kwargs"][0] == segmented["kwargs"][0]

    # 2. Mesmo esquema e conteúdo de transcription_checkpoint.json + limpeza de intermediários
    assert legacy["ckpt"] == segmented["ckpt"]
    assert not (legacy["work_dir"] / WHISPER_CHECKPOINT_JSONL).exists()
    assert not (segmented["work_dir"] / WHISPER_CHECKPOINT_JSONL).exists()

    # 3. Mesmos passos de finalização, logs [FALA #...], [WHISPER], [VOZES] e callback 0.88
    assert legacy["steps"] == ["identify", "export_srt"]
    assert segmented["steps"] == ["identify", "export_srt"]
    for run in (legacy, segmented):
        assert f"[FALA #0001] [00:00:00 -> 00:00:01] [Anfitrião]: {'A' * 82}..." in run["out"]
        assert "[FALA #0002] [00:00:01 -> 00:00:01] [Discord]: fala throttled" in run["out"]
        assert "[FALA #0003] [00:00:01 -> 00:00:01] [Discord]: fala curta" in run["out"]
        assert "[WHISPER] Transcrição finalizada em" in run["out"]
        assert "[VOZES] Vozes detectadas no Discord nesta sessão: ['Amigo 1']" in run["out"]
        assert ("Exportando arquivo de legenda .SRT...", 0.88) in run["progress"]

    # 4. Intervalo mínimo de 1,5s no callback de progresso + faixas preservadas (0.36/0.42 vs 0.34/0.44)
    legacy_block_cbs = [(m, p) for m, p in legacy["progress"] if m.startswith("Transcrevendo bloco")]
    seg_block_cbs = [(m, p) for m, p in segmented["progress"] if m.startswith("Transcrevendo bloco")]
    assert len(legacy_block_cbs) == 2
    assert len(seg_block_cbs) == 2
    assert "(1 falas)" in legacy_block_cbs[0][0] and "(3 falas)" in legacy_block_cbs[1][0]
    assert "(1 falas)" in seg_block_cbs[0][0] and "(3 falas)" in seg_block_cbs[1][0]
    assert abs(legacy_block_cbs[0][1] - (0.36 + (1.0 / 2.0) * 0.42)) < 1e-6
    assert abs(seg_block_cbs[0][1] - (0.34 + (1.0 / 2.0) * 0.44)) < 1e-6

    # 5. single_pass_norm_mkv presente apenas no fluxo segmentado
    assert "single_pass_norm_mkv" not in legacy["res"]
    assert segmented["res"]["single_pass_norm_mkv"] is None


def test_final_checkpoint_save_error_warns_and_returns_result(tmp_path: Path, monkeypatch, capsys):
    mkv = tmp_path / "erro_ckpt.mkv"
    mkv.write_bytes(b"fake")
    stat = mkv.stat()
    mkv_sig = f"{mkv.name}|{stat.st_size}|{int(stat.st_mtime)}"
    sr = 16000

    seg_work = tmp_path / "seg_work"
    seg_dir = seg_work / "seg"
    seg_dir.mkdir(parents=True)
    sf.write(str(seg_dir / "disc_0000.wav"), np.zeros(sr, dtype="float32"), sr)
    (seg_work / "extract_meta.json").write_text(
        json.dumps(
            {
                "mkv_sig": mkv_sig,
                "mode": "segmented",
                "extract_completed": True,
                "has_isolated_mic": False,
                "has_soundpad": False,
                "stream_count": 1,
                "num_chunks": 1,
                "duration": 1.0,
            }
        ),
        encoding="utf-8",
    )
    append_whisper_chunk(
        seg_work,
        mkv_sig=mkv_sig,
        mode="segmented",
        chunk_index=1,
        segments=[{"start": 0.0, "end": 0.9, "speaker": "Discord", "text": "ok"}],
        host_count=0,
        discord_count=1,
    )

    monkeypatch.setattr(pipeline, "release_whisper_model", lambda: None)
    monkeypatch.setattr(pipeline, "_log_memory_status", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "analyze_segmented_hype", lambda **k: [])
    monkeypatch.setattr(
        pipeline, "_identify_discord_speakers", lambda audio_path, raw_segments, **k: (raw_segments, {})
    )
    monkeypatch.setattr(pipeline, "export_srt_file", lambda segs, path: Path(path).write_text("srt", encoding="utf-8"))

    def _boom(*a, **k):
        raise OSError("disco cheio")

    monkeypatch.setattr(pipeline, "save_final_transcription_checkpoint", _boom)

    res = pipeline.run_transcription_pipeline(mkv, seg_work, tmp_path / "erro.srt")
    assert res["segments"] == [{"start": 0.0, "end": 0.9, "speaker": "Discord", "text": "ok"}]
    assert "Aviso ao salvar transcription_checkpoint: disco cheio" in capsys.readouterr().out
