#!/usr/bin/env python3
"""Benchmark local (sem GPU) do custo da passada unica de normalizacao (issue #12).

Compara os modos ``no_norm`` (apenas extracao de blocos WAV) e ``single_pass``
(extracao de blocos WAV + remux MKV YouTube Gold na mesma leitura do FFmpeg)
usando ``app.audio_pipeline.SegmentedAudioExtractor`` diretamente.

Exemplos de uso:
    python scripts/bench_single_pass.py --mkv /caminho/video.mkv --temp-dir /ssd/tmp --disk-label HD
    python scripts/bench_single_pass.py --mkv /caminho/video.mkv --temp-dir /ssd/tmp \\
        --norm-dir /ssd/norm_tmp --disk-label HD --modes no_norm,single_pass
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, List, Optional, Sequence, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

VALID_MODES = ("no_norm", "single_pass")


@dataclass
class BenchMeta:
    os_label: str
    mkv_name: str
    mkv_size_gb: float
    duration_s: float
    stream_count: int
    disk_label: str
    temp_dir: str
    norm_dir: str
    segment_sec: int
    prebuffer_chunks: int
    keep_orig_audio_backup: str


@dataclass
class ModeResult:
    mode: str
    t_first_chunk_s: float
    t_prebuffer_s: float
    t_total_s: float
    speed_x: float
    wav_bytes: int
    norm_bytes: int
    total_bytes: int
    mb_per_s: float


def parse_modes(raw: str) -> List[str]:
    """Valida e normaliza a lista de modos separada por virgula."""
    modes = [item.strip() for item in (raw or "").split(",") if item.strip()]
    if not modes:
        raise ValueError("Informe ao menos um modo em --modes (no_norm, single_pass).")
    invalid = [m for m in modes if m not in VALID_MODES]
    if invalid:
        valid_str = ", ".join(VALID_MODES)
        raise ValueError(f"Modo(s) invalido(s): {', '.join(invalid)}. Use: {valid_str}.")
    deduped: List[str] = []
    for mode in modes:
        if mode not in deduped:
            deduped.append(mode)
    return deduped


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Mede o custo da passada unica de normalizacao (issue #12) sem usar GPU."
    )
    parser.add_argument("--mkv", type=Path, required=True, help="Caminho do arquivo .mkv de entrada.")
    parser.add_argument(
        "--temp-dir",
        type=Path,
        required=True,
        help="Pasta temporaria onde os blocos WAV serao gravados (idealmente SSD).",
    )
    parser.add_argument(
        "--norm-dir",
        type=Path,
        default=None,
        help="Pasta do MKV temporario normalizado (padrao: mesma pasta do --mkv).",
    )
    parser.add_argument(
        "--disk-label",
        type=str,
        default="",
        help="Rotulo do disco do MKV de entrada (ex.: HD, SSD).",
    )
    parser.add_argument(
        "--segment-sec",
        type=int,
        default=300,
        help="Duracao de cada bloco em segundos (padrao: 300).",
    )
    parser.add_argument(
        "--prebuffer-chunks",
        type=int,
        default=3,
        help="Quantidade de blocos aguardados no pre-buffer (padrao: 3).",
    )
    parser.add_argument(
        "--modes",
        type=str,
        default="no_norm,single_pass",
        help="Modos separados por virgula: no_norm,single_pass (padrao: ambos).",
    )
    parser.add_argument(
        "--keep-outputs",
        action="store_true",
        help="Mantem os WAVs e o MKV temporario ao final (padrao: apaga em finally).",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=0.1,
        help="Intervalo de polling (s) ao aguardar o primeiro bloco (padrao: 0.1).",
    )
    args = parser.parse_args(argv)
    if args.segment_sec <= 0:
        parser.error("--segment-sec deve ser maior que zero.")
    if args.prebuffer_chunks <= 0:
        parser.error("--prebuffer-chunks deve ser maior que zero.")
    if args.poll_interval <= 0:
        parser.error("--poll-interval deve ser maior que zero.")
    try:
        args.parsed_modes = parse_modes(args.modes)
    except ValueError as exc:
        parser.error(str(exc))
    return args


def _default_extractor_factory(
    mkv_path: Path,
    seg_dir: Path,
    segment_sec: int,
    norm_output_mkv: Optional[Path],
) -> Any:
    from app.audio_pipeline import SegmentedAudioExtractor

    return SegmentedAudioExtractor(
        mkv_path=mkv_path,
        seg_dir=seg_dir,
        segment_sec=segment_sec,
        norm_output_mkv=norm_output_mkv,
    )


def _fmt_duration(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    return f"{hrs:02d}:{mins:02d}:{secs:02d}"


def _sum_wav_bytes(seg_dir: Path) -> int:
    total = 0
    if not seg_dir.exists():
        return 0
    for wav_file in seg_dir.glob("*.wav"):
        try:
            if wav_file.is_file():
                total += wav_file.stat().st_size
        except OSError:
            pass
    return total


def _resolve_keep_orig_backup_flag() -> str:
    raw = os.getenv("BANIDO_KEEP_ORIG_AUDIO_BACKUP")
    if raw is not None and raw.strip() != "":
        return "0" if raw.strip().lower() in ("0", "false", "no", "nao", "não") else "1"
    return "1"


def run_mode_benchmark(
    mkv_path: Path,
    temp_dir: Path,
    norm_dir: Path,
    mode: str,
    segment_sec: int = 300,
    prebuffer_chunks: int = 3,
    keep_outputs: bool = False,
    poll_interval: float = 0.1,
    extractor_factory: Optional[Callable[..., Any]] = None,
    clock: Callable[[], float] = time.perf_counter,
    sleeper: Callable[[float], None] = time.sleep,
) -> Tuple[ModeResult, int, float]:
    """Executa um unico modo e devolve ``(ModeResult, stream_count, total_dur)``."""
    if mode not in VALID_MODES:
        raise ValueError(f"Modo invalido: {mode}")

    factory = extractor_factory or _default_extractor_factory
    run_id = uuid.uuid4().hex[:8]
    run_dir = temp_dir / f"bench_{mode}_{run_id}"
    seg_dir = run_dir / "segments"
    norm_mkv: Optional[Path] = None
    if mode == "single_pass":
        norm_dir.mkdir(parents=True, exist_ok=True)
        norm_mkv = norm_dir / f".{mkv_path.stem}.bench_{mode}_{run_id}.audio_norm_tmp.mkv"

    run_dir.mkdir(parents=True, exist_ok=True)
    ext: Any = None
    try:
        ext = factory(
            mkv_path=mkv_path,
            seg_dir=seg_dir,
            segment_sec=segment_sec,
            norm_output_mkv=norm_mkv,
        )
        stream_count = int(ext.stream_count)
        total_dur = float(ext.total_dur)

        t0 = clock()
        ext.start()

        while True:
            ext.check_error()
            if ext.is_chunk_ready(0) or ext.done_event.is_set():
                break
            ext.check_stalled()
            sleeper(poll_interval)
        t_first_chunk_s = max(0.0, clock() - t0)

        ext.wait_for_prebuffer(min_chunks=prebuffer_chunks)
        t_prebuffer_s = max(t_first_chunk_s, clock() - t0)

        ext.wait_finished()
        t_total_s = max(t_prebuffer_s, clock() - t0)

        wav_bytes = _sum_wav_bytes(seg_dir)
        norm_bytes = norm_mkv.stat().st_size if (norm_mkv is not None and norm_mkv.exists()) else 0
        total_bytes = wav_bytes + norm_bytes
        denom = max(t_total_s, 1e-6)
        speed_x = total_dur / denom
        mb_per_s = (total_bytes / (1024.0 * 1024.0)) / denom

        result = ModeResult(
            mode=mode,
            t_first_chunk_s=t_first_chunk_s,
            t_prebuffer_s=t_prebuffer_s,
            t_total_s=t_total_s,
            speed_x=speed_x,
            wav_bytes=wav_bytes,
            norm_bytes=norm_bytes,
            total_bytes=total_bytes,
            mb_per_s=mb_per_s,
        )
        return result, stream_count, total_dur
    finally:
        if ext is not None:
            try:
                ext.terminate()
            except Exception:
                pass
        if not keep_outputs:
            shutil.rmtree(run_dir, ignore_errors=True)
            if norm_mkv is not None and norm_mkv.exists():
                try:
                    norm_mkv.unlink()
                except OSError:
                    pass


def run_benchmark(
    mkv_path: Path,
    temp_dir: Path,
    norm_dir: Optional[Path] = None,
    disk_label: str = "",
    segment_sec: int = 300,
    prebuffer_chunks: int = 3,
    modes: Sequence[str] = VALID_MODES,
    keep_outputs: bool = False,
    poll_interval: float = 0.1,
    extractor_factory: Optional[Callable[..., Any]] = None,
    clock: Callable[[], float] = time.perf_counter,
    sleeper: Callable[[float], None] = time.sleep,
) -> Tuple[BenchMeta, List[ModeResult]]:
    """Executa todos os modos configurados e coleta metadados para o relatorio."""
    if not mkv_path.is_file():
        raise FileNotFoundError(f"Arquivo MKV nao encontrado: {mkv_path}")

    resolved_norm_dir = norm_dir if norm_dir is not None else mkv_path.parent
    results: List[ModeResult] = []
    stream_count = 0
    total_dur = 0.0

    for mode in modes:
        res, stream_count, total_dur = run_mode_benchmark(
            mkv_path=mkv_path,
            temp_dir=temp_dir,
            norm_dir=resolved_norm_dir,
            mode=mode,
            segment_sec=segment_sec,
            prebuffer_chunks=prebuffer_chunks,
            keep_outputs=keep_outputs,
            poll_interval=poll_interval,
            extractor_factory=extractor_factory,
            clock=clock,
            sleeper=sleeper,
        )
        results.append(res)

    size_gb = mkv_path.stat().st_size / (1024.0 ** 3)
    meta = BenchMeta(
        os_label=f"{platform.system()} {platform.release()}".strip(),
        mkv_name=mkv_path.name,
        mkv_size_gb=size_gb,
        duration_s=total_dur,
        stream_count=stream_count,
        disk_label=disk_label or "nao informado",
        temp_dir=str(temp_dir),
        norm_dir=str(resolved_norm_dir),
        segment_sec=segment_sec,
        prebuffer_chunks=prebuffer_chunks,
        keep_orig_audio_backup=_resolve_keep_orig_backup_flag(),
    )
    return meta, results


def format_markdown_report(meta: BenchMeta, results: Sequence[ModeResult]) -> str:
    """Formata metadados e resultados como Markdown pronto para colar na issue #12."""
    lines = [
        "### Benchmark de Passada Unica (issue #12)",
        "",
        f"- **SO:** `{meta.os_label}`",
        f"- **MKV:** `{meta.mkv_name}` ({meta.mkv_size_gb:.2f} GB, {_fmt_duration(meta.duration_s)}, "
        f"{meta.stream_count} faixa(s) de audio)",
        f"- **disk_label:** `{meta.disk_label}`",
        f"- **temp_dir:** `{meta.temp_dir}`",
        f"- **norm_dir:** `{meta.norm_dir}`",
        f"- **segment_sec / prebuffer_chunks:** `{meta.segment_sec}s` / `{meta.prebuffer_chunks}`",
        f"- **KEEP_ORIG_AUDIO_BACKUP:** `{meta.keep_orig_audio_backup}`",
        "",
        "| Modo | t_first_chunk_s | t_prebuffer_s | t_total_s | Velocidade | WAV (MB) | Norm MKV (MB) | Total (MB) | Taxa media (MB/s) |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in results:
        wav_mb = r.wav_bytes / (1024.0 * 1024.0)
        norm_mb = r.norm_bytes / (1024.0 * 1024.0)
        total_mb = r.total_bytes / (1024.0 * 1024.0)
        lines.append(
            f"| `{r.mode}` | {r.t_first_chunk_s:.2f} | {r.t_prebuffer_s:.2f} | {r.t_total_s:.2f} "
            f"| {r.speed_x:.2f}x | {wav_mb:.1f} | {norm_mb:.1f} | {total_mb:.1f} | {r.mb_per_s:.2f} |"
        )
    lines.extend([
        "",
        "> Dica: ao comparar resultados, anote a ordem de execucao e se o cache de disco estava frio ou quente.",
    ])
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    meta, results = run_benchmark(
        mkv_path=args.mkv,
        temp_dir=args.temp_dir,
        norm_dir=args.norm_dir,
        disk_label=args.disk_label,
        segment_sec=args.segment_sec,
        prebuffer_chunks=args.prebuffer_chunks,
        modes=args.parsed_modes,
        keep_outputs=args.keep_outputs,
        poll_interval=args.poll_interval,
    )
    print(format_markdown_report(meta, results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
