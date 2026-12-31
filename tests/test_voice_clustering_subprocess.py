"""Testes do subprocesso isolado de reconhecimento de vozes (issue #127)."""

import io
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from app import config as app_config
from app import voice_bank as vb
from app import voice_bank_clustering as vbc
from app.transcription import pipeline, voice_ipc


def _write_fake_voice_bank_package(root: Path, body: str) -> None:
    pkg = root / "app"
    pkg.mkdir(parents=True, exist_ok=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "voice_bank.py").write_text(body, encoding="utf-8")


def test_has_eligible_discord_segments_filters_host_and_short_blips():
    assert voice_ipc.has_eligible_discord_segments([], "Host") is False
    assert (
        voice_ipc.has_eligible_discord_segments(
            [
                {"start": 0.0, "end": 5.0, "speaker": "Host", "text": "solo"},
                {"start": 5.0, "end": 10.0, "speaker": " host ", "text": "case"},
            ],
            "Host",
        )
        is False
    )
    assert (
        voice_ipc.has_eligible_discord_segments(
            [{"start": 1.0, "end": 1.30, "speaker": "Discord", "text": "uh"}],
            "Host",
        )
        is False
    )
    assert (
        voice_ipc.has_eligible_discord_segments(
            [
                {"start": 1.0, "end": "invalido", "speaker": "Discord", "text": "x"},
                {"start": 2.0, "end": 2.6, "speaker": "Discord", "text": "oi gente"},
            ],
            "Host",
        )
        is True
    )


def test_subprocess_roundtrip_single_and_segmented_streams_progress_and_cleans_ipc(tmp_path, monkeypatch, capsys):
    fake_root = tmp_path / "fake_proj"
    captured_input = tmp_path / "captured_input.json"
    fake_ipc_parent = tmp_path / "ipc_parent"
    fake_ipc_parent.mkdir()
    monkeypatch.setenv("TMPDIR", str(fake_ipc_parent))
    monkeypatch.setenv("TEMP", str(fake_ipc_parent))
    monkeypatch.setenv("TMP", str(fake_ipc_parent))
    monkeypatch.setattr(voice_ipc.tempfile, "tempdir", str(fake_ipc_parent))

    script = f"""
import argparse, json, os, sys
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--mode", required=True)
parser.add_argument("--input-json", required=True)
parser.add_argument("--output-json", required=True)
args = parser.parse_args()
assert args.mode == "cluster"

raw = Path(args.input_json).read_text(encoding="utf-8")
payload = json.loads(raw)
Path({str(captured_input)!r}).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

print("[VOZES] Diagnóstico do subprocesso ativo", flush=True)
print("BANIDO_PROGRESS:" + json.dumps({{"msg": "Lendo blocos...", "pct": 0.82}}, ensure_ascii=False), flush=True)
print("BANIDO_PROGRESS:nao_json", flush=True)

segs = payload["segments"]
for seg in segs:
    if seg.get("speaker") == "Discord":
        seg["speaker"] = "Voz_1"
        seg["cluster_tag"] = "Voz_1"
        seg["speaker_confidence"] = 0.81

out = {{
    "segments": segs,
    "speaker_samples": {{
        "Voz_1": {{"start": 0.0, "end": 2.5, "duration": 2.5, "text": "salve", "known": False, "avg_confidence": 0.81, "segment_count": 1}}
    }},
}}
out_p = Path(args.output_json)
tmp_p = out_p.with_name(out_p.name + ".tmp")
tmp_p.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
os.replace(str(tmp_p), str(out_p))
"""
    _write_fake_voice_bank_package(fake_root, script)
    monkeypatch.setattr(voice_ipc, "PROJECT_ROOT", fake_root)
    monkeypatch.setattr(voice_ipc, "VENV_PYTHON", Path(sys.executable))

    progress_events: list[tuple[str, float]] = []
    raw_segments = [
        {"start": 0.0, "end": 2.5, "speaker": "Discord", "text": "salve"},
        {"start": 3.0, "end": 4.5, "speaker": "Host", "text": "fala"},
    ]

    # Caminho WAV único (chunk_timeline=None, hype_scores=None)
    enriched, samples = voice_ipc.run_voice_cluster_subprocess(
        tmp_path / "track3_discord.wav",
        raw_segments,
        exclude_host=True,
        progress_callback=lambda m, p: progress_events.append((m, p)),
    )
    assert enriched[0]["speaker"] == "Voz_1"
    assert enriched[1]["speaker"] == "Host"
    assert samples["Voz_1"]["avg_confidence"] == 0.81
    assert progress_events == [("Lendo blocos...", 0.82)]

    out_txt = capsys.readouterr().out
    assert "[VOZES] Diagnóstico do subprocesso ativo" in out_txt
    assert '"pct": 0.82' not in out_txt
    assert "BANIDO_PROGRESS:nao_json" in out_txt

    payload_single = json.loads(captured_input.read_text(encoding="utf-8"))
    assert payload_single["exclude_host"] is True
    assert payload_single["chunk_timeline"] is None
    assert payload_single["hype_scores"] is None
    assert list(fake_ipc_parent.glob("banido_cluster_ipc_*")) == []

    # Caminho segmentado (com chunk_timeline e hype_scores)
    chunk_wav = tmp_path / "seg" / "disc_0000.wav"
    hype = [{"start": 0.0, "end": 5.0, "score": 80, "soundpad": False, "is_chaos": True}]
    enriched_seg, _ = voice_ipc.run_voice_cluster_subprocess(
        tmp_path / "seg",
        raw_segments,
        exclude_host=False,
        chunk_timeline=[(0.0, 300.0, chunk_wav)],
        hype_scores=hype,
    )
    assert enriched_seg[0]["speaker"] == "Voz_1"
    payload_seg = json.loads(captured_input.read_text(encoding="utf-8"))
    assert payload_seg["exclude_host"] is False
    assert payload_seg["chunk_timeline"] == [[0.0, 300.0, str(chunk_wav)]]
    assert payload_seg["hype_scores"] == hype
    assert list(fake_ipc_parent.glob("banido_cluster_ipc_*")) == []


def test_subprocess_crash_0xc0000409_preserves_raw_segments_and_cleans_ipc(tmp_path, monkeypatch, capsys):
    fake_ipc_parent = tmp_path / "ipc_crash"
    fake_ipc_parent.mkdir()
    monkeypatch.setattr(voice_ipc.tempfile, "tempdir", str(fake_ipc_parent))

    class _FakeProc:
        def __init__(self, *args, **kwargs):
            self.stdout = io.StringIO("[VOZES] Carregando SpeechBrain...\n")
            self.stderr = io.StringIO("Fatal native error: stack buffer overrun\n")
            self.returncode = -1073740791  # 0xC0000409

        def wait(self, timeout=None):
            return self.returncode

        def poll(self):
            return self.returncode

        def kill(self):
            pass

    monkeypatch.setattr(voice_ipc.subprocess, "Popen", _FakeProc)

    raw = [{"start": 0.0, "end": 2.0, "speaker": "Discord", "text": "nao pode perder"}]
    enriched, samples = voice_ipc.run_voice_cluster_subprocess(tmp_path / "disc.wav", raw, exclude_host=True)

    assert enriched is raw
    assert enriched[0]["speaker"] == "Discord"
    assert samples == {}
    out_txt = capsys.readouterr().out
    assert "0xC0000409" in out_txt
    assert "stack buffer overrun" in out_txt
    assert list(fake_ipc_parent.glob("banido_cluster_ipc_*")) == []


def test_subprocess_timeout_kills_process_and_falls_back(tmp_path, monkeypatch, capsys):
    fake_root = tmp_path / "fake_timeout"
    fake_ipc_parent = tmp_path / "ipc_timeout"
    fake_ipc_parent.mkdir()
    monkeypatch.setattr(voice_ipc.tempfile, "tempdir", str(fake_ipc_parent))

    script = """
import sys, time
print("[VOZES] Travado simulando timeout", flush=True)
print("stderr de diagnostico", file=sys.stderr, flush=True)
time.sleep(30)
"""
    _write_fake_voice_bank_package(fake_root, script)
    monkeypatch.setattr(voice_ipc, "PROJECT_ROOT", fake_root)
    monkeypatch.setattr(voice_ipc, "VENV_PYTHON", Path(sys.executable))

    raw = [{"start": 0.0, "end": 3.0, "speaker": "Discord", "text": "preservado"}]
    enriched, samples = voice_ipc.run_voice_cluster_subprocess(
        tmp_path / "disc.wav", raw, exclude_host=True, timeout_sec=0.35
    )

    assert enriched is raw
    assert samples == {}
    out_txt = capsys.readouterr().out
    assert "excedeu o limite" in out_txt
    assert "stderr de diagnostico" in out_txt
    assert list(fake_ipc_parent.glob("banido_cluster_ipc_*")) == []


def test_subprocess_missing_or_invalid_output_json_falls_back(tmp_path, monkeypatch, capsys):
    fake_root = tmp_path / "fake_bad_json"
    script = """
import argparse
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--mode", required=True)
parser.add_argument("--input-json", required=True)
parser.add_argument("--output-json", required=True)
args = parser.parse_args()
if "missing" in args.input_json or Path(args.input_json).read_text(encoding="utf-8").find("MISSING") != -1:
    raise SystemExit(0)
Path(args.output_json).write_text("{json quebrado", encoding="utf-8")
"""
    _write_fake_voice_bank_package(fake_root, script)
    monkeypatch.setattr(voice_ipc, "PROJECT_ROOT", fake_root)
    monkeypatch.setattr(voice_ipc, "VENV_PYTHON", Path(sys.executable))

    raw_missing = [{"start": 0.0, "end": 1.5, "speaker": "Discord", "text": "MISSING"}]
    res_m, samples_m = voice_ipc.run_voice_cluster_subprocess(tmp_path / "disc.wav", raw_missing, True)
    assert res_m is raw_missing and samples_m == {}
    assert "sem gerar o arquivo JSON" in capsys.readouterr().out

    raw_bad = [{"start": 0.0, "end": 1.5, "speaker": "Discord", "text": "CORRUPT"}]
    res_b, samples_b = voice_ipc.run_voice_cluster_subprocess(tmp_path / "disc.wav", raw_bad, True)
    assert res_b is raw_bad and samples_b == {}
    assert "falha no subprocesso isolado" in capsys.readouterr().out


def test_pipeline_solo_skips_subprocess_and_flag_zero_runs_in_process(tmp_path, monkeypatch, capsys):
    calls: list[str] = []

    def _fake_subprocess(audio_path, raw_segments, exclude_host, **kwargs):
        calls.append("subprocess")
        return [{"start": 0.0, "end": 2.0, "speaker": "Voz_Sub", "text": "oi"}], {"Voz_Sub": {}}

    def _fake_load(exclude_host=False):
        calls.append(f"load:{exclude_host}")
        return {"Joao": np.ones(4, dtype=np.float32)}

    def _fake_cluster(audio_path, segs, profiles, **kwargs):
        calls.append(f"cluster:{sorted(profiles.keys())}")
        return [{"start": 0.0, "end": 2.0, "speaker": "Joao", "text": "oi"}], {"Joao": {}}

    monkeypatch.setattr(pipeline, "run_voice_cluster_subprocess", _fake_subprocess)
    monkeypatch.setattr(vb, "load_known_voice_profiles", _fake_load)
    monkeypatch.setattr(vbc, "cluster_and_identify_speakers", _fake_cluster)

    # 1) Gravação solo: não chama subprocesso nem in-process
    solo_segs = [{"start": 0.0, "end": 5.0, "speaker": app_config.HOST_SPEAKER_NAME, "text": "sozinho"}]
    monkeypatch.setattr(app_config, "ISOLATE_VOICE_SUBPROCESS", True)
    out_solo, samples_solo = pipeline._identify_discord_speakers(tmp_path / "d.wav", solo_segs, exclude_host=True)
    assert out_solo is solo_segs and samples_solo == {}
    assert calls == []
    assert "Gravação solo" in capsys.readouterr().out

    # 2) Flag = "1": usa subprocesso isolado
    disc_segs = [{"start": 0.0, "end": 2.0, "speaker": "Discord", "text": "oi"}]
    out_sub, samples_sub = pipeline._identify_discord_speakers(tmp_path / "d.wav", disc_segs, exclude_host=True)
    assert out_sub[0]["speaker"] == "Voz_Sub" and "Voz_Sub" in samples_sub
    assert calls == ["subprocess"]

    # 3) Flag = "0": cai para in-process com import preguiçoso
    calls.clear()
    monkeypatch.setattr(app_config, "ISOLATE_VOICE_SUBPROCESS", False)
    out_inp, samples_inp = pipeline._identify_discord_speakers(tmp_path / "d.wav", disc_segs, exclude_host=True)
    assert out_inp[0]["speaker"] == "Joao" and "Joao" in samples_inp
    assert calls == ["load:True", "cluster:['Joao']"]


def test_voice_bank_cli_cluster_mode_converts_timeline_and_writes_atomically(tmp_path, monkeypatch, capsys):
    in_json = tmp_path / "input.json"
    out_json = tmp_path / "nested" / "output.json"
    chunk_p = tmp_path / "seg" / "disc_0000.wav"
    hype = [{"start": 0.0, "end": 5.0, "score": 77, "soundpad": True, "is_chaos": False}]
    in_json.write_text(
        json.dumps(
            {
                "audio_path": str(tmp_path / "seg"),
                "segments": [{"start": 0.0, "end": 2.0, "speaker": "Discord", "text": "oi"}],
                "exclude_host": True,
                "chunk_timeline": [[0.0, 300.0, str(chunk_p)]],
                "hype_scores": hype,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    seen: dict[str, Any] = {}

    def _fake_load(exclude_host=False):
        seen["exclude_host"] = exclude_host
        return {"Pedro": np.zeros(3, dtype=np.float32)}

    def _fake_cluster(
        audio_path: Path,
        segments: list[dict[str, Any]],
        known_profiles: dict[str, np.ndarray],
        progress_callback=None,
        chunk_timeline: list[tuple[float, float, Path]] | None = None,
        hype_scores=None,
    ):
        seen["audio_path"] = audio_path
        seen["known_keys"] = sorted(known_profiles.keys())
        seen["chunk_timeline"] = chunk_timeline
        seen["hype_scores"] = hype_scores
        if progress_callback:
            progress_callback("Analisando voz...", 0.85)
        segments[0]["speaker"] = "Pedro"
        return segments, {"Pedro": {"known": True, "segment_count": 1}}

    monkeypatch.setattr(vb, "load_known_voice_profiles", _fake_load)
    monkeypatch.setattr(vbc, "cluster_and_identify_speakers", _fake_cluster)
    monkeypatch.setattr(
        sys,
        "argv",
        ["voice_bank", "--mode", "cluster", "--input-json", str(in_json), "--output-json", str(out_json)],
    )

    vb._cli_main()

    assert seen["exclude_host"] is True
    assert seen["audio_path"] == tmp_path / "seg"
    assert seen["known_keys"] == ["Pedro"]
    assert seen["chunk_timeline"] == [(0.0, 300.0, chunk_p)]
    assert seen["hype_scores"] == hype

    assert out_json.is_file()
    assert not out_json.with_name(f"{out_json.name}.tmp").exists()
    data = json.loads(out_json.read_text(encoding="utf-8"))
    assert data["segments"][0]["speaker"] == "Pedro"
    assert data["speaker_samples"] == {"Pedro": {"known": True, "segment_count": 1}}

    stdout_txt = capsys.readouterr().out
    assert 'BANIDO_PROGRESS:{"msg": "Analisando voz...", "pct": 0.85}' in stdout_txt

    # Sem --input-json / --output-json deve falhar
    monkeypatch.setattr(sys, "argv", ["voice_bank", "--mode", "cluster"])
    with pytest.raises(SystemExit):
        vb._cli_main()


def test_pipeline_both_paths_delegate_to_identify_discord_speakers(tmp_path, monkeypatch):
    # Verifica tanto o caminho legado (run_transcription_pipeline com cache WAV único)
    # quanto _run_parallel_segmented_pipeline chamando _identify_discord_speakers.
    import soundfile as sf

    mkv = tmp_path / "video.mkv"
    mkv.write_bytes(b"fake")
    stat = mkv.stat()
    mkv_sig = f"{mkv.name}|{stat.st_size}|{int(stat.st_mtime)}"

    def _fake_whisper_model():
        class _DummyModel:
            pass

        return _DummyModel()

    monkeypatch.setattr(pipeline, "release_whisper_model", lambda: None)
    monkeypatch.setattr(pipeline, "_log_memory_status", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "export_srt_file", lambda segs, path: Path(path).write_text("srt", encoding="utf-8"))
    monkeypatch.setattr(pipeline, "get_whisper_model", _fake_whisper_model)

    # --- Caminho legado ---
    legacy_dir = tmp_path / "legacy"
    legacy_dir.mkdir()
    sr = 16000
    sf.write(str(legacy_dir / "track2_mic.wav"), np.zeros(sr, dtype="float32"), sr)
    sf.write(str(legacy_dir / "track3_discord.wav"), np.zeros(sr, dtype="float32"), sr)
    sf.write(str(legacy_dir / "balanced_mix.wav"), np.zeros(sr, dtype="float32"), sr)
    (legacy_dir / "extract_meta.json").write_text(
        json.dumps({"mkv_sig": mkv_sig, "has_isolated_mic": True, "stream_count": 6}),
        encoding="utf-8",
    )
    (legacy_dir / "whisper_checkpoint.json").write_text(
        json.dumps(
            {
                "mkv_sig": mkv_sig,
                "chunk_bounds": [[0, sr]],
                "last_completed_chunk": 1,
                "raw_segments": [{"start": 0.0, "end": 1.0, "speaker": "Discord", "text": "a"}],
                "host_count": 0,
                "discord_count": 1,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        pipeline,
        "analyze_audio_dynamics",
        lambda *a, **k: {"duration": 1.0, "has_isolated_mic": True, "hype_scores": [{"start": 0.0, "score": 10}]},
    )

    seen_calls: list[dict[str, Any]] = []

    def _spy_identify(
        audio_path, raw_segments, exclude_host, progress_callback=None, chunk_timeline=None, hype_scores=None
    ):
        seen_calls.append(
            {
                "audio_path": audio_path,
                "exclude_host": exclude_host,
                "chunk_timeline": chunk_timeline,
                "hype_scores": hype_scores,
            }
        )
        return raw_segments, {"Amigo": {"known": False}}

    monkeypatch.setattr(pipeline, "_identify_discord_speakers", _spy_identify)

    res_legacy = pipeline.run_transcription_pipeline(mkv, legacy_dir, tmp_path / "legacy.srt")
    assert res_legacy["speaker_samples"] == {"Amigo": {"known": False}}
    assert seen_calls[0]["audio_path"] == legacy_dir / "track3_discord.wav"
    assert seen_calls[0]["exclude_host"] is True
    assert seen_calls[0]["chunk_timeline"] is None
    assert seen_calls[0]["hype_scores"] == [{"start": 0.0, "score": 10}]

    # --- Caminho segmentado paralelo ---
    seg_work = tmp_path / "seg_work"
    seg_dir = seg_work / "seg"
    seg_dir.mkdir(parents=True)
    disc_0 = seg_dir / "disc_0000.wav"
    sf.write(str(disc_0), np.zeros(sr, dtype="float32"), sr)
    (seg_work / "extract_meta.json").write_text(
        json.dumps(
            {
                "mkv_sig": mkv_sig,
                "mode": "segmented",
                "extract_completed": True,
                "has_isolated_mic": True,
                "has_soundpad": False,
                "stream_count": 6,
                "num_chunks": 1,
                "duration": 1.0,
            }
        ),
        encoding="utf-8",
    )
    (seg_work / "whisper_checkpoint.json").write_text(
        json.dumps(
            {
                "mkv_sig": mkv_sig,
                "mode": "segmented",
                "completed_chunks": 1,
                "carryover_sec": 0.0,
                "raw_segments": [{"start": 0.0, "end": 1.0, "speaker": "Discord", "text": "b"}],
                "host_count": 0,
                "discord_count": 1,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        pipeline,
        "analyze_segmented_hype",
        lambda **k: [{"start": 0.0, "score": 42}],
    )

    seen_calls.clear()
    res_seg = pipeline.run_transcription_pipeline(mkv, seg_work, tmp_path / "seg.srt")
    assert res_seg["speaker_samples"] == {"Amigo": {"known": False}}
    assert seen_calls[0]["audio_path"] == seg_dir
    assert seen_calls[0]["exclude_host"] is True
    assert seen_calls[0]["chunk_timeline"] == [(0.0, 1.0, disc_0)]
    assert seen_calls[0]["hype_scores"] == [{"start": 0.0, "score": 42}]


def test_build_worker_env_configura_utf8(monkeypatch):
    from app import worker_control as wc

    monkeypatch.delenv("PYTHONIOENCODING", raising=False)
    monkeypatch.delenv("PYTHONUTF8", raising=False)

    env = wc._build_worker_env()
    assert env["PYTHONIOENCODING"] == "utf-8"
    assert env["PYTHONUTF8"] == "1"
    assert str(wc.PROJECT_ROOT) in env["PYTHONPATH"]


def test_cli_main_reconfigura_stdout_stderr_utf8_e_preserva_acentos(monkeypatch):
    from app import voice_bank_samples as vbs
    from app.transcription import runtime as rt

    cuda_calls: list[str] = []
    monkeypatch.setattr(rt, "_register_cuda_dll_dirs", lambda: cuda_calls.append("called"))
    monkeypatch.setattr(
        vbs,
        "rebuild_voice_bank_from_folders",
        lambda friend_name=None: {
            "rebuilt_friends": [friend_name or "João Pedro", "Ação José"],
            "skipped_friends": [],
            "details": [],
        },
    )

    class _ReconfigurableStream(io.StringIO):
        def __init__(self) -> None:
            super().__init__()
            self.reconfigure_calls: list[tuple[str | None, str | None]] = []

        def reconfigure(self, *, encoding: str | None = None, errors: str | None = None) -> None:
            self.reconfigure_calls.append((encoding, errors))

    fake_out = _ReconfigurableStream()
    fake_err = _ReconfigurableStream()
    monkeypatch.setattr(sys, "stdout", fake_out)
    monkeypatch.setattr(sys, "stderr", fake_err)
    monkeypatch.setattr(sys, "argv", ["voice_bank", "--mode", "rebuild", "--friend-name", "João Pedro"])

    vb._cli_main()

    assert fake_out.reconfigure_calls == [("utf-8", "replace")]
    assert fake_err.reconfigure_calls == [("utf-8", "replace")]
    assert cuda_calls == ["called"]

    lines = [line for line in fake_out.getvalue().splitlines() if line.startswith("BANIDO_HARVEST_JSON:")]
    assert len(lines) == 1
    payload = json.loads(lines[0].split("BANIDO_HARVEST_JSON:", 1)[1])
    assert payload["rebuilt_friends"] == ["João Pedro", "Ação José"]

    # Streams sem método reconfigure (como io.StringIO) não devem falhar
    plain_out = io.StringIO()
    plain_err = io.StringIO()
    monkeypatch.setattr(sys, "stdout", plain_out)
    monkeypatch.setattr(sys, "stderr", plain_err)
    vb._cli_main()
    assert "João Pedro" in plain_out.getvalue()


def test_voice_bank_registra_cuda_dll_dirs_antes_de_importar_torch_e_speechbrain(tmp_path, monkeypatch):
    import builtins
    import types
    from app.transcription import runtime as rt

    events: list[str] = []
    monkeypatch.setattr(rt, "_register_cuda_dll_dirs", lambda: events.append("register_cuda"))

    fake_torch = types.ModuleType("torch")
    fake_torch.cuda = types.SimpleNamespace(is_available=lambda: False)  # type: ignore[attr-defined]

    fake_sb_speaker = types.ModuleType("speechbrain.inference.speaker")

    class _FakeEncoderClassifier:
        @staticmethod
        def from_hparams(**kwargs):
            events.append(f"from_hparams:{kwargs.get('run_opts', {}).get('device')}")
            return "fake_classifier"

    fake_sb_speaker.EncoderClassifier = _FakeEncoderClassifier  # type: ignore[attr-defined]

    fake_sb_fetching = types.ModuleType("speechbrain.utils.fetching")
    fake_sb_fetching.LocalStrategy = types.SimpleNamespace(COPY="copy")  # type: ignore[attr-defined]

    real_import = builtins.__import__

    def _spy_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "torch":
            events.append("import:torch")
            return fake_torch
        if name == "speechbrain.inference.speaker":
            events.append("import:speechbrain.inference.speaker")
            return fake_sb_speaker
        if name == "speechbrain.utils.fetching":
            events.append("import:speechbrain.utils.fetching")
            return fake_sb_fetching
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", _spy_import)

    assert vb._get_device_str() == "cpu"
    assert events == ["register_cuda", "import:torch"]

    events.clear()
    monkeypatch.setattr(vb, "_classifier", None)
    monkeypatch.setattr(vb, "MODELS_DIR", tmp_path / "models")

    clf = vb.get_classifier()
    assert clf == "fake_classifier"
    assert events.index("register_cuda") < events.index("import:speechbrain.inference.speaker")
    assert events.index("register_cuda") < events.index("import:torch")


def test_register_cuda_dll_dirs_evita_duplicacao_de_handles_no_windows(tmp_path, monkeypatch):
    from app.transcription import runtime as rt

    torch_lib = tmp_path / "Lib" / "site-packages" / "torch" / "lib"
    nvidia_bin = tmp_path / "Lib" / "site-packages" / "nvidia" / "cudnn" / "bin"
    torch_lib.mkdir(parents=True)
    nvidia_bin.mkdir(parents=True)

    added_dirs: list[str] = []
    monkeypatch.setattr(rt, "Path", type(tmp_path))
    monkeypatch.setattr(rt.os, "name", "nt")
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    monkeypatch.setattr(rt, "_DLL_DIR_HANDLES", [])
    monkeypatch.setattr(rt, "_REGISTERED_DLL_DIRS", set())
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(
        rt.os,
        "add_dll_directory",
        lambda path: added_dirs.append(path) or f"handle:{path}",
        raising=False,
    )

    rt._register_cuda_dll_dirs()
    rt._register_cuda_dll_dirs()

    assert added_dirs == [str(torch_lib), str(nvidia_bin)]
    assert len(rt._DLL_DIR_HANDLES) == 2
