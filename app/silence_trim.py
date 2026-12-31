"""Remoção opcional de pausas de silêncio na exportação de cortes via FFmpeg silencedetect.

Mantém toda a lógica de detecção, cálculo de intervalos ativos com margem de fala,
concatenação lossless (-c:v copy) e recodificação exata (libx264 -crf 16) isolada
de ``app/lossless_media.py`` para reduzir acoplamento e preservar o fluxo padrão.
"""

from __future__ import annotations

import math
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app import config as _app_config
from app.audio_pipeline import YOUTUBE_GOLD_FILTER_MULTI, YOUTUBE_GOLD_FILTER_SINGLE
from app.clip_verify import verify_clip
from app.win_subproc import run_silent

DEFAULT_SILENCE_NOISE_DB = -35.0
DEFAULT_SILENCE_MIN_DURATION = 1.0
DEFAULT_SILENCE_MARGIN_SEC = 0.2

_MIN_EFFECTIVE_REMOVAL_SEC = 0.1
_MIN_ACTIVE_SEGMENT_SEC = 0.05

_SILENCE_START_RE = re.compile(r"silence_start:\s*([-+]?\d+(?:\.\d+)?)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*([-+]?\d+(?:\.\d+)?)")


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def parse_silencedetect_output(stderr_text: str, total_duration: float) -> list[tuple[float, float]]:
    """Extrai intervalos ``(inicio, fim)`` em segundos a partir da saída do FFmpeg ``silencedetect``.

    Se um ``silence_start`` permanecer aberto até o final do trecho, fecha o intervalo
    em ``total_duration``. Valores são limitados a ``[0.0, total_duration]`` e intervalos
    sobrepostos são mesclados em ordem cronológica.
    """
    dur = max(0.0, float(total_duration))
    if dur <= 0.0 or not stderr_text:
        return []

    raw_intervals: list[tuple[float, float]] = []
    pending_start: float | None = None

    for line in stderr_text.splitlines():
        m_start = _SILENCE_START_RE.search(line)
        if m_start:
            try:
                val = float(m_start.group(1))
            except ValueError:
                continue
            if math.isfinite(val):
                pending_start = _clamp(val, 0.0, dur)
            continue

        m_end = _SILENCE_END_RE.search(line)
        if m_end:
            try:
                end_val = float(m_end.group(1))
            except ValueError:
                continue
            if not math.isfinite(end_val):
                continue
            end_clamped = _clamp(end_val, 0.0, dur)
            start_clamped = pending_start if pending_start is not None else 0.0
            pending_start = None
            if end_clamped > start_clamped:
                raw_intervals.append((start_clamped, end_clamped))

    if pending_start is not None and dur > pending_start:
        raw_intervals.append((pending_start, dur))

    if not raw_intervals:
        return []

    raw_intervals.sort(key=lambda pair: (pair[0], pair[1]))
    merged: list[tuple[float, float]] = [raw_intervals[0]]
    for s, e in raw_intervals[1:]:
        prev_s, prev_e = merged[-1]
        if s <= prev_e:
            merged[-1] = (prev_s, max(prev_e, e))
        else:
            merged.append((s, e))
    return merged


def compute_active_segments(
    silences: list[tuple[float, float]],
    total_duration: float,
    *,
    min_duration: float = DEFAULT_SILENCE_MIN_DURATION,
    margin_sec: float = DEFAULT_SILENCE_MARGIN_SEC,
) -> tuple[list[tuple[float, float]], int]:
    """Converte pausas silenciosas em segmentos ativos com margem de fala e mesclagem.

    Retorna ``(active_segments, pauses_removed)``:
    - Se nenhuma pausa atingir ``min_duration``, retorna ``([(0.0, total_duration)], 0)``.
    - Se o trecho inteiro for silêncio (nenhum segmento ativo), retorna ``([], len(qualified))``
      para que o chamador faça fallback seguro para o recorte contínuo.
    - Aplica ``margin_sec`` antes e depois de cada segmento ativo e mescla sobreposições.
    """
    dur = max(0.0, float(total_duration))
    if dur <= 0.0:
        return [], 0

    min_dur = max(0.0, float(min_duration))
    margin = max(0.0, float(margin_sec))

    # Normaliza, ordena e mescla silêncios qualificados
    qualified: list[tuple[float, float]] = []
    for raw_s, raw_e in silences:
        if not (math.isfinite(raw_s) and math.isfinite(raw_e)):
            continue
        s = _clamp(float(raw_s), 0.0, dur)
        e = _clamp(float(raw_e), 0.0, dur)
        if e - s >= min_dur:
            qualified.append((s, e))

    if not qualified:
        return [(0.0, dur)], 0

    qualified.sort(key=lambda pair: (pair[0], pair[1]))
    merged_silences: list[tuple[float, float]] = [qualified[0]]
    for s, e in qualified[1:]:
        prev_s, prev_e = merged_silences[-1]
        if s <= prev_e:
            merged_silences[-1] = (prev_s, max(prev_e, e))
        else:
            merged_silences.append((s, e))

    # Complemento dos silêncios = segmentos ativos brutos
    raw_active: list[tuple[float, float]] = []
    cursor = 0.0
    for s, e in merged_silences:
        if s - cursor >= _MIN_ACTIVE_SEGMENT_SEC:
            raw_active.append((cursor, s))
        cursor = max(cursor, e)
    if dur - cursor >= _MIN_ACTIVE_SEGMENT_SEC:
        raw_active.append((cursor, dur))

    if not raw_active:
        return [], len(merged_silences)

    # Aplica margem de fala antes e depois de cada segmento ativo e mescla sobreposições
    padded: list[tuple[float, float]] = [
        (_clamp(s - margin, 0.0, dur), _clamp(e + margin, 0.0, dur)) for s, e in raw_active
    ]
    merged_active: list[tuple[float, float]] = [padded[0]]
    for s, e in padded[1:]:
        prev_s, prev_e = merged_active[-1]
        if s <= prev_e:
            merged_active[-1] = (prev_s, max(prev_e, e))
        else:
            merged_active.append((s, e))

    active_total = sum(e - s for s, e in merged_active)
    if dur - active_total < _MIN_EFFECTIVE_REMOVAL_SEC:
        return [(0.0, dur)], 0

    # Conta quantas lacunas efetivas foram cortadas (início, meio e fim)
    pauses_removed = 0
    if merged_active[0][0] >= _MIN_ACTIVE_SEGMENT_SEC:
        pauses_removed += 1
    pauses_removed += max(0, len(merged_active) - 1)
    if dur - merged_active[-1][1] >= _MIN_ACTIVE_SEGMENT_SEC:
        pauses_removed += 1

    return merged_active, pauses_removed


def detect_silences_ffmpeg(
    mkv_path: Path,
    start_sec: float,
    duration: float,
    *,
    noise_db: float = DEFAULT_SILENCE_NOISE_DB,
    min_duration: float = DEFAULT_SILENCE_MIN_DURATION,
    timeout: int | None = None,
) -> list[tuple[float, float]]:
    """Executa FFmpeg ``silencedetect`` sobre a Faixa 1 (``0:a:0``) no intervalo pedido."""
    dur = max(0.0, float(duration))
    if dur <= 0.0:
        return []

    detect_timeout = timeout if timeout is not None else max(120, int(dur * 4))
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-nostats",
        "-ss",
        f"{max(0.0, float(start_sec)):.3f}",
        "-t",
        f"{dur:.3f}",
        "-i",
        str(mkv_path),
        "-map",
        "0:a:0",
        "-vn",
        "-af",
        f"asetpts=PTS-STARTPTS,silencedetect=noise={float(noise_db):.1f}dB:d={float(min_duration):.2f}",
        "-f",
        "null",
        "-",
    ]
    res = run_silent(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        timeout=detect_timeout,
    )
    stderr_text = res.stderr if isinstance(res.stderr, str) else (res.stderr or b"").decode("utf-8", errors="replace")
    return parse_silencedetect_output(stderr_text, dur)


def _escape_concat_path(path: Path) -> str:
    """Formata caminho seguro para diretiva ``file '...'`` do demuxer concat do FFmpeg."""
    normalized = str(path.resolve()).replace("\\", "/")
    return normalized.replace("'", "'\\''")


def _build_lossless_segment_cmd(
    mkv_path: Path,
    seg_start_abs: float,
    seg_dur: float,
    seg_output_path: Path,
    *,
    container: str,
    stream_count: int,
    already_normalized: bool,
    boost_discord: bool,
    effective_keep_all: bool,
    primary_audio_codec: str,
    primary_audio_channels: int,
) -> list[str]:
    """Monta comando FFmpeg para extrair um subtrecho ativo com ``-c:v copy``."""
    cmd: list[str] = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{seg_start_abs:.3f}",
        "-i",
        str(mkv_path),
        "-t",
        f"{seg_dur:.3f}",
    ]

    if already_normalized or not boost_discord:
        mp4_audio_needs_transcode = container == "mp4" and (primary_audio_codec != "aac" or primary_audio_channels > 2)
        audio_codec_args = (
            ["-c:a:0", "aac", "-b:a:0", "320k", "-ar:a:0", "48000", "-ac:a:0", "2"]
            if mp4_audio_needs_transcode
            else ["-c:a", "copy"]
        )
        cmd.extend(
            [
                "-map",
                "0:v:0",
                "-map",
                "0:a" if effective_keep_all else "0:a:0",
                "-c:v",
                "copy",
                *audio_codec_args,
                "-avoid_negative_ts",
                "make_zero",
                str(seg_output_path),
            ]
        )
        return cmd

    audio_filter = YOUTUBE_GOLD_FILTER_MULTI if stream_count >= 3 else YOUTUBE_GOLD_FILTER_SINGLE
    cmd.extend(
        [
            "-filter_complex",
            audio_filter,
            "-map",
            "0:v:0",
            "-map",
            "[aout]",
        ]
    )
    if effective_keep_all and stream_count > 1:
        for a_idx in range(1, stream_count):
            cmd.extend(["-map", f"0:a:{a_idx}"])
    cmd.extend(
        [
            "-c:v",
            "copy",
            "-c:a:0",
            "aac",
            "-b:a:0",
            "320k",
            "-ar:a:0",
            "48000",
            "-ac:a:0",
            "2",
        ]
    )
    if effective_keep_all and stream_count > 1:
        for a_idx in range(1, stream_count):
            cmd.extend([f"-c:a:{a_idx}", "copy"])
    cmd.extend(["-avoid_negative_ts", "make_zero", str(seg_output_path)])
    return cmd


def build_reencode_trim_filter_complex(
    active_segments: list[tuple[float, float]],
    *,
    video_filter: str | None = None,
    apply_boost: bool = False,
    stream_count: int = 1,
    effective_keep_all: bool = False,
) -> tuple[str, list[str]]:
    """Monta grafo ``filter_complex`` com ``trim``/``atrim`` e ``concat`` para corte exato ou 9:16.

    Retorna ``(filter_complex_str, output_maps)`` onde ``output_maps`` lista ``[vout]`` e
    os rótulos de áudio na ordem de mapeamento.
    """
    n_seg = len(active_segments)
    num_out_audio = max(1, stream_count) if effective_keep_all else 1
    parts: list[str] = []

    # 1. Preparação da base de vídeo com PTS iniciando em 0
    if video_filter:
        adapted_v = video_filter.replace("[0:v:0]", "[v_norm]").replace("[vout]", "[v_base]")
        parts.append("[0:v:0]setpts=PTS-STARTPTS[v_norm]")
        parts.append(adapted_v)
    else:
        parts.append("[0:v:0]setpts=PTS-STARTPTS[v_base]")

    # 2. Preparação da Faixa 1 de áudio (com ou sem normalização YouTube Gold)
    if apply_boost:
        audio_filter = YOUTUBE_GOLD_FILTER_MULTI if stream_count >= 3 else YOUTUBE_GOLD_FILTER_SINGLE
        parts.append(audio_filter.replace("[aout]", "[a0_boost]"))
        parts.append("[a0_boost]asetpts=PTS-STARTPTS[a0_base]")
    else:
        parts.append("[0:a:0]asetpts=PTS-STARTPTS[a0_base]")

    # 3. Faixas auxiliares quando keep_all_tracks está ativo em MKV
    for a_idx in range(1, num_out_audio):
        parts.append(f"[0:a:{a_idx}]asetpts=PTS-STARTPTS[a{a_idx}_base]")

    if n_seg == 1:
        seg_s, seg_e = active_segments[0]
        parts.append(f"[v_base]trim=start={seg_s:.3f}:end={seg_e:.3f},setpts=PTS-STARTPTS[vout]")
        audio_maps: list[str] = []
        for a_idx in range(num_out_audio):
            label = f"[aout{a_idx}]"
            parts.append(f"[a{a_idx}_base]atrim=start={seg_s:.3f}:end={seg_e:.3f},asetpts=PTS-STARTPTS{label}")
            audio_maps.append(label)
        return ";".join(parts), ["[vout]", *audio_maps]

    # 4. Split + trim/atrim para múltiplos segmentos ativos + concat
    v_splits = "".join(f"[v_in_{i}]" for i in range(n_seg))
    parts.append(f"[v_base]split={n_seg}{v_splits}")

    for a_idx in range(num_out_audio):
        a_splits = "".join(f"[a{a_idx}_in_{i}]" for i in range(n_seg))
        parts.append(f"[a{a_idx}_base]asplit={n_seg}{a_splits}")

    concat_inputs: list[str] = []
    for i, (seg_s, seg_e) in enumerate(active_segments):
        parts.append(f"[v_in_{i}]trim=start={seg_s:.3f}:end={seg_e:.3f},setpts=PTS-STARTPTS[v_seg_{i}]")
        concat_inputs.append(f"[v_seg_{i}]")
        for a_idx in range(num_out_audio):
            parts.append(
                f"[a{a_idx}_in_{i}]atrim=start={seg_s:.3f}:end={seg_e:.3f},asetpts=PTS-STARTPTS[a{a_idx}_seg_{i}]"
            )
            concat_inputs.append(f"[a{a_idx}_seg_{i}]")

    audio_maps = [f"[aout{a_idx}]" for a_idx in range(num_out_audio)]
    concat_outputs = "[vout]" + "".join(audio_maps)
    parts.append(f"{''.join(concat_inputs)}concat=n={n_seg}:v=1:a={num_out_audio}{concat_outputs}")
    return ";".join(parts), ["[vout]", *audio_maps]


def _make_fallback_result(
    fallback_exporter: Callable[..., dict[str, Any]],
    *,
    notice: str,
    mkv_path: Path,
    start_sec: float,
    end_sec: float,
    clip_title: str,
    boost_discord: bool,
    keep_all_tracks: bool,
    exact_cut: bool,
    orientation: str,
    container: str,
    vertical_layout: str,
    cam_corner: str,
    name_pattern: str,
    group_by_source: bool,
    source_info: dict[str, Any] | None,
) -> dict[str, Any]:
    res = fallback_exporter(
        mkv_path,
        start_sec,
        end_sec,
        clip_title,
        boost_discord=boost_discord,
        keep_all_tracks=keep_all_tracks,
        exact_cut=exact_cut,
        orientation=orientation,
        container=container,
        vertical_layout=vertical_layout,
        cam_corner=cam_corner,
        name_pattern=name_pattern,
        group_by_source=group_by_source,
        source_info=source_info,
        remove_silence=False,
    )
    if res.get("success"):
        res["remove_silence"] = True
        res["silence_removed_sec"] = 0.0
        res["silence_pauses_removed"] = 0
        res["silence_fallback"] = True
        res["silence_notice"] = notice
    return res


def export_highlight_with_silence_trim(
    *,
    mkv_path: Path,
    start_sec: float,
    end_sec: float,
    clip_title: str,
    boost_discord: bool = True,
    keep_all_tracks: bool = False,
    exact_cut: bool = False,
    orientation: str = "16_9",
    container: str = "mkv",
    vertical_layout: str = "center_crop",
    cam_corner: str = "top_left",
    name_pattern: str = "padrao",
    group_by_source: bool = False,
    source_info: dict[str, Any] | None = None,
    silence_noise_db: float = DEFAULT_SILENCE_NOISE_DB,
    silence_min_duration: float = DEFAULT_SILENCE_MIN_DURATION,
    silence_margin_sec: float = DEFAULT_SILENCE_MARGIN_SEC,
    fallback_exporter: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Exporta um corte removendo pausas de silêncio detectadas via FFmpeg ``silencedetect``."""
    from app import lossless_media as lm

    orientation = orientation if orientation in lm.VALID_ORIENTATIONS else "16_9"
    container = container if container in lm.VALID_CONTAINERS else "mkv"
    vertical_layout = vertical_layout if vertical_layout in lm.VALID_VERTICAL_LAYOUTS else "center_crop"
    cam_corner = cam_corner if cam_corner in lm.VALID_CAM_CORNERS else "top_left"
    name_pattern = name_pattern if name_pattern in lm.VALID_NAME_PATTERNS else "padrao"
    exporter = fallback_exporter if fallback_exporter is not None else lm.export_lossless_highlight

    dur = max(1.0, float(end_sec) - float(start_sec))
    start_sec = max(0.0, float(start_sec))

    already_normalized = False
    source_duration = 0.0
    primary_audio_codec = ""
    primary_audio_channels = 0
    resolved_info = source_info
    try:
        info = source_info if source_info is not None else lm.inspect_mkv_audio_norm(mkv_path)
        resolved_info = info
        stream_count = int(info.get("audio_streams") or 1)
        already_normalized = bool(info.get("is_normalized", False))
        source_duration = float(info.get("duration") or 0.0)
        codecs = info.get("audio_codecs") or []
        channels = info.get("audio_channels") or []
        if codecs:
            primary_audio_codec = str(codecs[0]).lower()
        if channels:
            primary_audio_channels = int(channels[0] or 0)
    except Exception:
        stream_count = 1

    effective_dur = dur
    if source_duration > 0:
        effective_dur = max(1.0, min(start_sec + dur, source_duration) - start_sec)

    try:
        silences = detect_silences_ffmpeg(
            mkv_path,
            start_sec,
            effective_dur,
            noise_db=silence_noise_db,
            min_duration=silence_min_duration,
        )
    except subprocess.TimeoutExpired:
        return {"success": False, "error": "FFmpeg excedeu o tempo limite ao analisar pausas de silêncio."}
    except subprocess.CalledProcessError as e:
        err_raw = e.stderr if isinstance(e.stderr, str) else (e.stderr or b"").decode("utf-8", errors="ignore")
        return {"success": False, "error": err_raw[-500:] or "Erro ao detectar silêncios no corte."}
    except FileNotFoundError:
        return {"success": False, "error": "FFmpeg não encontrado. Abra o Diagnóstico para conferir a instalação."}

    active_segments, pauses_removed = compute_active_segments(
        silences,
        effective_dur,
        min_duration=silence_min_duration,
        margin_sec=silence_margin_sec,
    )

    if not active_segments:
        return _make_fallback_result(
            exporter,
            notice="O trecho inteiro pareceu silencioso; exportado sem alterações por segurança.",
            mkv_path=mkv_path,
            start_sec=start_sec,
            end_sec=end_sec,
            clip_title=clip_title,
            boost_discord=boost_discord,
            keep_all_tracks=keep_all_tracks,
            exact_cut=exact_cut,
            orientation=orientation,
            container=container,
            vertical_layout=vertical_layout,
            cam_corner=cam_corner,
            name_pattern=name_pattern,
            group_by_source=group_by_source,
            source_info=resolved_info,
        )

    if pauses_removed == 0:
        return _make_fallback_result(
            exporter,
            notice="Nenhuma pausa longa encontrada; exportado sem alterações.",
            mkv_path=mkv_path,
            start_sec=start_sec,
            end_sec=end_sec,
            clip_title=clip_title,
            boost_discord=boost_discord,
            keep_all_tracks=keep_all_tracks,
            exact_cut=exact_cut,
            orientation=orientation,
            container=container,
            vertical_layout=vertical_layout,
            cam_corner=cam_corner,
            name_pattern=name_pattern,
            group_by_source=group_by_source,
            source_info=resolved_info,
        )

    output_clip_path = lm.build_clip_output_path(
        mkv_path,
        clip_title,
        start_sec=start_sec,
        container=container,
        name_pattern=name_pattern,
        group_by_source=bool(group_by_source),
    )

    effective_keep_all = bool(keep_all_tracks) and container == "mkv"
    reencode_video = (orientation == "9_16") or bool(exact_cut)
    effective_exact_cut = reencode_video
    mp4_flags = ["-movflags", "+faststart"] if container == "mp4" else []
    active_duration = round(sum(e - s for s, e in active_segments), 2)
    silence_removed_sec = max(0.0, round(effective_dur - active_duration, 2))
    export_timeout = max(300, int(effective_dur * 10))

    work_dir: Path | None = None
    try:
        if reencode_video:
            video_filter = (
                lm.build_vertical_video_filter(
                    vertical_layout=vertical_layout,
                    cam_corner=cam_corner,
                    target_w=lm._VERTICAL_TARGET_SIZE[0],
                    target_h=lm._VERTICAL_TARGET_SIZE[1],
                )
                if orientation == "9_16"
                else None
            )
            apply_boost = (not already_normalized) and bool(boost_discord)
            filter_complex, out_maps = build_reencode_trim_filter_complex(
                active_segments,
                video_filter=video_filter,
                apply_boost=apply_boost,
                stream_count=stream_count,
                effective_keep_all=effective_keep_all,
            )
            seek_args = [
                "-ss",
                f"{max(0.0, start_sec - 4.0):.3f}",
                "-i",
                str(mkv_path),
                "-ss",
                f"{min(4.0, start_sec):.3f}",
                "-t",
                f"{effective_dur:.3f}",
            ]
            cmd: list[str] = ["ffmpeg", "-y", *seek_args, "-filter_complex", filter_complex]
            for m in out_maps:
                cmd.extend(["-map", m])
            cmd.extend(
                [
                    "-c:v",
                    "libx264",
                    "-preset",
                    "fast",
                    "-crf",
                    "16",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a:0",
                    "aac",
                    "-b:a:0",
                    "320k",
                    "-ar:a:0",
                    "48000",
                    "-ac:a:0",
                    "2",
                ]
            )
            if effective_keep_all and stream_count > 1:
                for a_idx in range(1, stream_count):
                    cmd.extend([f"-c:a:{a_idx}", "aac", f"-b:a:{a_idx}", "192k"])
            cmd.extend(["-avoid_negative_ts", "make_zero", *mp4_flags, str(output_clip_path)])
            run_silent(cmd, capture_output=True, check=True, timeout=export_timeout)
        else:
            temp_root = Path(_app_config.TEMP_DIR)
            temp_root.mkdir(parents=True, exist_ok=True)
            work_dir = Path(tempfile.mkdtemp(prefix="silence_trim_", dir=str(temp_root)))
            ext = ".mp4" if container == "mp4" else ".mkv"
            seg_paths: list[Path] = []
            for idx, (seg_s, seg_e) in enumerate(active_segments):
                seg_path = work_dir / f"seg_{idx:03d}{ext}"
                seg_cmd = _build_lossless_segment_cmd(
                    mkv_path,
                    start_sec + seg_s,
                    max(0.05, seg_e - seg_s),
                    seg_path,
                    container=container,
                    stream_count=stream_count,
                    already_normalized=already_normalized,
                    boost_discord=boost_discord,
                    effective_keep_all=effective_keep_all,
                    primary_audio_codec=primary_audio_codec,
                    primary_audio_channels=primary_audio_channels,
                )
                run_silent(seg_cmd, capture_output=True, check=True, timeout=export_timeout)
                seg_paths.append(seg_path)

            concat_list_path = work_dir / "concat_list.txt"
            concat_lines = [f"file '{_escape_concat_path(p)}'" for p in seg_paths]
            concat_list_path.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

            concat_cmd = [
                "ffmpeg",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list_path),
                "-map",
                "0:v:0",
                "-map",
                "0:a" if effective_keep_all else "0:a:0",
                "-c",
                "copy",
                "-avoid_negative_ts",
                "make_zero",
                *mp4_flags,
                str(output_clip_path),
            ]
            run_silent(concat_cmd, capture_output=True, check=True, timeout=export_timeout)

        expected_tracks = max(1, stream_count) if effective_keep_all else 1
        expected_dims = lm._VERTICAL_TARGET_SIZE if orientation == "9_16" else None
        try:
            verification = verify_clip(
                output_clip_path,
                active_duration,
                expected_tracks,
                expected_dimensions=expected_dims,
            )
        except Exception as e:
            verification = {"status": "warn", "message": f"Não foi possível conferir o corte automaticamente: {e}"}

        return {
            "success": True,
            "clip_path": str(output_clip_path),
            "filename": output_clip_path.name,
            "duration": active_duration,
            "original_duration": round(effective_dur, 2),
            "exact_cut": effective_exact_cut,
            "orientation": orientation,
            "container": container,
            "vertical_layout": vertical_layout,
            "cam_corner": cam_corner,
            "verification": verification,
            "remove_silence": True,
            "silence_removed_sec": silence_removed_sec,
            "silence_pauses_removed": pauses_removed,
            "silence_fallback": False,
        }
    except subprocess.TimeoutExpired:
        try:
            output_clip_path.unlink(missing_ok=True)
        except Exception:
            pass
        return {"success": False, "error": f"FFmpeg excedeu o tempo limite ({export_timeout}s) ao exportar o corte."}
    except subprocess.CalledProcessError as e:
        try:
            output_clip_path.unlink(missing_ok=True)
        except Exception:
            pass
        err_raw = e.stderr if isinstance(e.stderr, str) else (e.stderr or b"").decode("utf-8", errors="ignore")
        return {"success": False, "error": err_raw[-500:] or "Erro ao exportar corte sem silêncios."}
    except FileNotFoundError:
        return {"success": False, "error": "FFmpeg não encontrado. Abra o Diagnóstico para conferir a instalação."}
    finally:
        if work_dir is not None:
            shutil.rmtree(work_dir, ignore_errors=True)
