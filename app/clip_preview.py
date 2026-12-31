"""C1: prévia leve (proxy) de um trecho do vídeo para o usuário conferir o corte antes de exportar.

Analogia: é provar a roupa antes de comprar. O arquivo original é só lido; a prévia é uma cópia
pequena (360p) gerada sob demanda em ``TEMP_DIR/previews`` e apagada automaticamente quando o
limite de espaço da pasta é atingido (``security.prune_directory``).
"""

import array
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from app.lossless_media import build_vertical_video_filter
from app.win_fs import safe_replace_windows
from app.win_subproc import run_silent

MAX_PREVIEW_SEC = 120.0  # trecho máximo por prévia
MIN_PREVIEW_SEC = 2.0
PREVIEW_HEIGHT = 360
PREVIEW_VERTICAL_WIDTH = 204
WAVEFORM_SAMPLE_RATE = 8000
WAVEFORM_DEFAULT_BINS = 240
WAVEFORM_MIN_BINS = 32
WAVEFORM_MAX_BINS = 600


def clamp_waveform_bins(bins: int) -> int:
    """Limita a quantidade de barras da forma de onda a um intervalo seguro e leve."""
    return max(WAVEFORM_MIN_BINS, min(WAVEFORM_MAX_BINS, int(bins)))


def clamp_window(start: float, end: float, total_duration: float = 0.0):
    """Normaliza o trecho pedido: início >= 0, duração entre 2 s e 120 s, fim dentro do vídeo."""
    s = max(0.0, float(start))
    e = float(end)
    if total_duration and total_duration > 0:
        s = min(s, max(0.0, total_duration - MIN_PREVIEW_SEC))
        e = min(e, total_duration)
    e = max(s + MIN_PREVIEW_SEC, min(s + MAX_PREVIEW_SEC, e))
    return s, e


def build_preview_proxy(
    mkv_path: Path,
    start: float,
    end: float,
    out_mp4: Path,
    orientation: str = "16_9",
    vertical_layout: str = "center_crop",
    cam_corner: str = "top_left",
) -> bool:
    """Gera um MP4 pequeno do trecho [start, end]. Lê o original sem alterá-lo."""
    if not Path(mkv_path).exists():
        return False
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_mp4.with_suffix(".part.mp4")
    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-ss",
        f"{start:.2f}",
        "-t",
        f"{end - start:.2f}",
        "-i",
        str(mkv_path),
    ]
    if orientation == "9_16":
        vfilter = build_vertical_video_filter(
            vertical_layout=vertical_layout,
            cam_corner=cam_corner,
            target_w=PREVIEW_VERTICAL_WIDTH,
            target_h=PREVIEW_HEIGHT,
        )
        cmd.extend(["-filter_complex", vfilter, "-map", "[vout]", "-map", "0:a:0?"])
    else:
        cmd.extend(["-map", "0:v:0", "-map", "0:a:0?", "-vf", f"scale=-2:{PREVIEW_HEIGHT}"])
    cmd.extend(
        [
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "30",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "96k",
            "-ac",
            "2",
            "-movflags",
            "+faststart",
            "-f",
            "mp4",
            str(tmp),
        ]
    )
    try:
        run_silent(cmd, capture_output=True, check=True, timeout=600)
        safe_replace_windows(tmp, out_mp4)
        return out_mp4.stat().st_size > 1000
    except (OSError, subprocess.SubprocessError):
        return False
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _pcm_to_peaks(raw_pcm: bytes, bins: int) -> list[float]:
    """Agrega amostras PCM s16le mono em ``bins`` picos normalizados entre 0 e 1."""
    sample_count = len(raw_pcm) // 2
    if sample_count <= 0 or bins <= 0:
        return []
    samples = array.array("h")
    samples.frombytes(raw_pcm[: sample_count * 2])
    if sys.byteorder == "big":
        samples.byteswap()

    raw_peaks: list[int] = []
    for idx in range(bins):
        lo = (idx * sample_count) // bins
        hi = ((idx + 1) * sample_count) // bins
        if hi <= lo:
            hi = min(sample_count, lo + 1)
        chunk = samples[lo:hi]
        if not chunk:
            raw_peaks.append(0)
            continue
        peak = max(abs(min(chunk)), abs(max(chunk)))
        raw_peaks.append(peak)

    global_max = max(raw_peaks) if raw_peaks else 0
    if global_max <= 0:
        return [0.0] * bins
    return [round(p / global_max, 4) for p in raw_peaks]


def _write_waveform_json(out_json: Path, payload: dict[str, Any]) -> None:
    out_json.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_json.with_suffix(".part.json")
    try:
        tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
        safe_replace_windows(tmp, out_json)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def build_preview_waveform(
    mkv_path: Path,
    start: float,
    end: float,
    out_json: Path,
    bins: int = WAVEFORM_DEFAULT_BINS,
) -> dict[str, Any] | None:
    """Extrai picos normalizados de amplitude do trecho [start, end] sem alterar o MKV original."""
    if not Path(mkv_path).exists():
        return None
    safe_bins = clamp_waveform_bins(bins)
    duration = max(0.0, float(end) - float(start))
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-ss",
        f"{start:.2f}",
        "-t",
        f"{duration:.2f}",
        "-i",
        str(mkv_path),
        "-vn",
        "-sn",
        "-dn",
        "-map",
        "0:a:0?",
        "-ac",
        "1",
        "-ar",
        str(WAVEFORM_SAMPLE_RATE),
        "-f",
        "s16le",
        "pipe:1",
    ]
    try:
        res = run_silent(cmd, capture_output=True, check=False, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None

    raw_pcm = res.stdout or b""
    stderr_text = (res.stderr or b"").decode("utf-8", errors="replace").lower()
    no_audio_msg = (
        "does not contain any stream" in stderr_text or "matches no streams" in stderr_text or "no audio" in stderr_text
    )

    if res.returncode != 0 and not no_audio_msg:
        return None

    if len(raw_pcm) < 2:
        payload: dict[str, Any] = {
            "start": round(float(start), 3),
            "end": round(float(end), 3),
            "bins": safe_bins,
            "peaks": [],
            "has_audio": False,
        }
    else:
        payload = {
            "start": round(float(start), 3),
            "end": round(float(end), 3),
            "bins": safe_bins,
            "peaks": _pcm_to_peaks(raw_pcm, safe_bins),
            "has_audio": True,
        }

    try:
        _write_waveform_json(out_json, payload)
    except OSError:
        return None
    return payload
