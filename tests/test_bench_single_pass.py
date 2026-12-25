"""Testes unitarios da logica pura de scripts/bench_single_pass.py (sem FFmpeg/GPU)."""

from __future__ import annotations

import importlib.util
import sys
import threading
from pathlib import Path

import pytest

SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "bench_single_pass.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("bench_single_pass", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


bsp = _load_module()


class _FakeClock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now

    def advance(self, delta: float) -> None:
        self.now += delta


class _FakeExtractor:
    def __init__(
        self,
        mkv_path: Path,
        seg_dir: Path,
        segment_sec: int,
        norm_output_mkv: Path | None,
        clock: _FakeClock,
        wav_bytes: int = 1024 * 1024,
        norm_bytes: int = 2 * 1024 * 1024,
        fail_in_prebuffer: bool = False,
        stream_count: int = 6,
        total_dur: float = 600.0,
    ) -> None:
        self.mkv_path = mkv_path
        self.seg_dir = seg_dir
        self.segment_sec = segment_sec
        self.norm_output_mkv = norm_output_mkv
        self.clock = clock
        self.wav_bytes = wav_bytes
        self.norm_bytes = norm_bytes
        self.fail_in_prebuffer = fail_in_prebuffer
        self.stream_count = stream_count
        self.total_dur = total_dur
        self.done_event = threading.Event()
        self._polls = 0
        self.terminated = False

    def start(self) -> None:
        self.seg_dir.mkdir(parents=True, exist_ok=True)
        (self.seg_dir / "disc_0000.wav").write_bytes(b"a" * self.wav_bytes)
        if self.norm_output_mkv is not None:
            self.norm_output_mkv.write_bytes(b"b" * self.norm_bytes)

    def check_error(self) -> None:
        return None

    def check_stalled(self) -> None:
        return None

    def is_chunk_ready(self, idx: int) -> bool:
        self._polls += 1
        if idx == 0 and self._polls >= 2:
            return True
        return False

    def wait_for_prebuffer(self, min_chunks: int = 3) -> None:
        self.clock.advance(2.0)
        if self.fail_in_prebuffer:
            raise RuntimeError("falha simulada no pre-buffer")

    def wait_finished(self) -> None:
        self.clock.advance(5.0)
        self.done_event.set()

    def terminate(self) -> None:
        self.terminated = True


def test_parse_args_defaults_and_custom(tmp_path: Path):
    mkv = tmp_path / "video.mkv"
    temp = tmp_path / "tmp"
    args = bsp.parse_args(["--mkv", str(mkv), "--temp-dir", str(temp)])
    assert args.mkv == mkv
    assert args.temp_dir == temp
    assert args.norm_dir is None
    assert args.segment_sec == 300
    assert args.prebuffer_chunks == 3
    assert args.parsed_modes == ["no_norm", "single_pass"]
    assert args.keep_outputs is False

    custom = bsp.parse_args(
        [
            "--mkv",
            str(mkv),
            "--temp-dir",
            str(temp),
            "--norm-dir",
            str(tmp_path / "norm"),
            "--disk-label",
            "HD",
            "--segment-sec",
            "120",
            "--prebuffer-chunks",
            "2",
            "--modes",
            "single_pass,no_norm,single_pass",
            "--keep-outputs",
        ]
    )
    assert custom.norm_dir == tmp_path / "norm"
    assert custom.disk_label == "HD"
    assert custom.segment_sec == 120
    assert custom.prebuffer_chunks == 2
    assert custom.parsed_modes == ["single_pass", "no_norm"]
    assert custom.keep_outputs is True


def test_parse_args_rejects_invalid_mode_and_nonpositive_numbers(tmp_path: Path):
    mkv = tmp_path / "video.mkv"
    temp = tmp_path / "tmp"
    with pytest.raises(SystemExit):
        bsp.parse_args(["--mkv", str(mkv), "--temp-dir", str(temp), "--modes", "invalid"])
    with pytest.raises(SystemExit):
        bsp.parse_args(["--mkv", str(mkv), "--temp-dir", str(temp), "--segment-sec", "0"])
    with pytest.raises(SystemExit):
        bsp.parse_args(["--mkv", str(mkv), "--temp-dir", str(temp), "--prebuffer-chunks", "0"])


def test_run_mode_benchmark_metrics_and_cleanup(tmp_path: Path):
    mkv = tmp_path / "gravacao.mkv"
    mkv.write_bytes(b"x" * 1024)
    temp_dir = tmp_path / "temp"
    temp_dir.mkdir()
    sibling_temp = temp_dir / "keep_me.txt"
    sibling_temp.write_text("ok", encoding="utf-8")

    norm_dir = tmp_path / "norm"
    norm_dir.mkdir()
    sibling_norm = norm_dir / "keep_norm.mkv"
    sibling_norm.write_bytes(b"k")

    clock = _FakeClock()
    created: list[_FakeExtractor] = []

    def factory(**kwargs):
        ext = _FakeExtractor(clock=clock, wav_bytes=2 * 1024 * 1024, norm_bytes=4 * 1024 * 1024, **kwargs)
        created.append(ext)
        return ext

    def sleeper(dt: float) -> None:
        clock.advance(1.0)

    res, streams, dur = bsp.run_mode_benchmark(
        mkv_path=mkv,
        temp_dir=temp_dir,
        norm_dir=norm_dir,
        mode="single_pass",
        keep_outputs=False,
        extractor_factory=factory,
        clock=clock,
        sleeper=sleeper,
    )

    assert streams == 6
    assert dur == 600.0
    assert res.mode == "single_pass"
    assert res.t_first_chunk_s == pytest.approx(1.0)
    assert res.t_prebuffer_s == pytest.approx(3.0)
    assert res.t_total_s == pytest.approx(8.0)
    assert res.speed_x == pytest.approx(600.0 / 8.0)
    assert res.wav_bytes == 2 * 1024 * 1024
    assert res.norm_bytes == 4 * 1024 * 1024
    assert res.total_bytes == 6 * 1024 * 1024
    assert res.mb_per_s == pytest.approx(6.0 / 8.0)

    ext = created[0]
    assert ext.terminated is True
    assert ext.norm_output_mkv is not None and ext.norm_output_mkv.parent == norm_dir
    assert not ext.seg_dir.exists()
    assert not ext.norm_output_mkv.exists()
    assert sibling_temp.exists()
    assert sibling_norm.exists()


def test_run_mode_benchmark_keep_outputs_and_error_cleanup(tmp_path: Path):
    mkv = tmp_path / "gravacao.mkv"
    mkv.write_bytes(b"x" * 1024)
    temp_dir = tmp_path / "temp"
    norm_dir = tmp_path / "norm"
    clock = _FakeClock()
    created: list[_FakeExtractor] = []

    def keep_factory(**kwargs):
        ext = _FakeExtractor(clock=clock, **kwargs)
        created.append(ext)
        return ext

    bsp.run_mode_benchmark(
        mkv_path=mkv,
        temp_dir=temp_dir,
        norm_dir=norm_dir,
        mode="single_pass",
        keep_outputs=True,
        extractor_factory=keep_factory,
        clock=clock,
        sleeper=lambda dt: clock.advance(0.5),
    )
    assert created[0].seg_dir.exists()
    assert created[0].norm_output_mkv is not None and created[0].norm_output_mkv.exists()

    def fail_factory(**kwargs):
        ext = _FakeExtractor(clock=clock, fail_in_prebuffer=True, **kwargs)
        created.append(ext)
        return ext

    with pytest.raises(RuntimeError, match="falha simulada"):
        bsp.run_mode_benchmark(
            mkv_path=mkv,
            temp_dir=temp_dir,
            norm_dir=norm_dir,
            mode="single_pass",
            keep_outputs=False,
            extractor_factory=fail_factory,
            clock=clock,
            sleeper=lambda dt: clock.advance(0.5),
        )
    assert created[1].terminated is True
    assert not created[1].seg_dir.exists()
    assert created[1].norm_output_mkv is not None and not created[1].norm_output_mkv.exists()


def test_run_benchmark_default_norm_dir_and_markdown_format(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BANIDO_KEEP_ORIG_AUDIO_BACKUP", "0")
    mkv_dir = tmp_path / "obs"
    mkv_dir.mkdir()
    mkv = mkv_dir / "sessao.mkv"
    mkv.write_bytes(b"z" * 2048)
    temp_dir = tmp_path / "ssd_tmp"
    clock = _FakeClock()
    seen_norm_paths: list[Path | None] = []

    def factory(**kwargs):
        seen_norm_paths.append(kwargs["norm_output_mkv"])
        return _FakeExtractor(clock=clock, **kwargs)

    meta, results = bsp.run_benchmark(
        mkv_path=mkv,
        temp_dir=temp_dir,
        norm_dir=None,
        disk_label="HD",
        modes=["no_norm", "single_pass"],
        extractor_factory=factory,
        clock=clock,
        sleeper=lambda dt: clock.advance(0.5),
    )

    assert seen_norm_paths[0] is None
    assert seen_norm_paths[1] is not None and seen_norm_paths[1].parent == mkv_dir
    assert meta.norm_dir == str(mkv_dir)
    assert meta.disk_label == "HD"
    assert meta.keep_orig_audio_backup == "0"
    assert [r.mode for r in results] == ["no_norm", "single_pass"]

    report = bsp.format_markdown_report(meta, results)
    assert "| Modo | t_first_chunk_s | t_prebuffer_s | t_total_s |" in report
    assert "| `no_norm` |" in report
    assert "| `single_pass` |" in report
    assert "**disk_label:** `HD`" in report
    assert "**KEEP_ORIG_AUDIO_BACKUP:** `0`" in report
    assert "6 faixa(s) de audio" in report
