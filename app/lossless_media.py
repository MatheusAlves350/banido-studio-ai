import os
import re
import json
import time
import shutil
import tempfile
import subprocess
from pathlib import Path
from typing import Any
from collections.abc import Callable
from xml.sax.saxutils import escape as xml_escape
from app import config as _app_config
from app import friendly_errors
from app.clip_verify import verify_clip
from app.config import CLIPS_DIR
from app.audio_pipeline import (
    YOUTUBE_AUDIO_NORM_TAG,
    YOUTUBE_GOLD_FILTER_MULTI,
    YOUTUBE_GOLD_FILTER_SINGLE,
    build_youtube_gold_mkv_output_args,
    get_audio_stream_count_and_duration,
    read_stderr_tail,
    run_ffmpeg_with_progress,
)
from app.timecode import format_seconds_to_hhmmss, parse_timestamp_to_seconds
from app.win_fs import (
    WINDOWS_MAX_PATH_LEN,
    build_short_temp_path,
    is_windows_lock_error,
    safe_rename_windows,
    safe_replace_windows,
    safe_unlink_windows,
)
from app.win_subproc import run_silent

# Limite seguro de caminho no Windows (< 260 caracteres) com margem para sufixos temporários
# (ex.: ".<stem>.strip_backup_tmp.mkv", ".<stem>.audio_norm_tmp.mkv") e colisão " (99)".
_MAX_TEMP_SUFFIX_RESERVE = len(".") + len(".strip_backup_tmp.mkv") + len(" (99)")


def select_audio_norm_filter(audio_streams: int) -> str:
    """Escolhe o filtro FFmpeg de normalização para gravações multi-faixa (>=3) ou simples (1-2)."""
    return YOUTUBE_GOLD_FILTER_MULTI if audio_streams >= 3 else YOUTUBE_GOLD_FILTER_SINGLE


def inspect_mkv_audio_norm(mkv_path: Path) -> dict[str, Any]:
    """
    Inspeciona streams de vídeo/áudio, duração e verifica se o MKV já recebeu
    a normalização YouTube Gold (tag BANIDO_AUDIO_NORM no container ou Faixa 1).
    """
    cmd = ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(mkv_path)]
    res = run_silent(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        timeout=30,
    )
    data = json.loads(res.stdout or "{}")
    streams = data.get("streams", [])
    fmt = data.get("format", {})
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
    video_streams = [s for s in streams if s.get("codec_type") == "video"]
    duration = float(fmt.get("duration", 0.0) or 0.0)

    fmt_tags = {str(k).upper(): str(v) for k, v in (fmt.get("tags") or {}).items()}
    norm_tag = fmt_tags.get("BANIDO_AUDIO_NORM", "")
    if not norm_tag and audio_streams:
        a0_tags = {str(k).upper(): str(v) for k, v in (audio_streams[0].get("tags") or {}).items()}
        norm_tag = a0_tags.get("BANIDO_AUDIO_NORM", "")
        if not norm_tag and "youtube gold" in a0_tags.get("TITLE", "").lower():
            norm_tag = YOUTUBE_AUDIO_NORM_TAG

    original_backup_idx = None
    for idx_a, a_st in enumerate(audio_streams):
        a_tags = {str(k).upper(): str(v) for k, v in (a_st.get("tags") or {}).items()}
        if a_tags.get("BANIDO_ORIGINAL_MIX") or "original mix backup" in a_tags.get("TITLE", "").lower():
            original_backup_idx = idx_a
            break

    audio_codecs = [str(s.get("codec_name") or "").lower() for s in audio_streams]
    audio_channels = [int(s.get("channels") or 0) for s in audio_streams]

    return {
        "audio_streams": len(audio_streams),
        "video_streams": len(video_streams),
        "duration": duration,
        "is_normalized": bool(norm_tag),
        "norm_tag": norm_tag,
        "has_original_backup": original_backup_idx is not None,
        "original_backup_index": original_backup_idx,
        "audio_codecs": audio_codecs,
        "audio_channels": audio_channels,
    }


def _parse_ffprobe_rate(raw_rate: Any) -> tuple[float, int, int] | None:
    """Converte string racional do ffprobe (ex.: '60000/1001', '60/1', '30') em (fps, num, den)."""
    text = str(raw_rate or "").strip()
    if not text or text in ("0/0", "0/1", "N/A"):
        return None
    if "/" in text:
        num_s, _, den_s = text.partition("/")
        try:
            num = int(num_s)
            den = int(den_s)
        except ValueError:
            return None
        if num <= 0 or den <= 0:
            return None
        fps = num / den
        if fps <= 0.0 or fps > 1000.0:
            return None
        return (fps, num, den)
    try:
        fps = float(text)
    except ValueError:
        return None
    if fps <= 0.0 or fps > 1000.0:
        return None
    rounded = int(round(fps))
    if abs(fps - rounded) < 1e-3 and rounded > 0:
        return (float(rounded), rounded, 1)
    return (fps, int(round(fps * 1000)), 1000)


def probe_media_for_nle(mkv_path: Path, fallback_duration: float = 0.0) -> dict[str, Any]:
    """Sonda taxa de quadros, resolução, duração e áudio via ffprobe para exportação NLE.

    Retorna um fallback seguro de 30 fps (1920x1080) caso o ffprobe falhe ou os
    metadados estejam ausentes.
    """
    safe_duration = max(0.0, float(fallback_duration or 0.0))
    defaults: dict[str, Any] = {
        "fps": 30.0,
        "fps_num": 30,
        "fps_den": 1,
        "width": 1920,
        "height": 1080,
        "duration": safe_duration,
        "audio_tracks": 1,
        "audio_sample_rate": 48000,
        "audio_channels": 2,
    }
    try:
        cmd = [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(mkv_path),
        ]
        res = run_silent(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
            timeout=30,
        )
        data = json.loads(res.stdout or "{}")
    except Exception:
        return defaults

    streams = data.get("streams") or []
    fmt = data.get("format") or {}
    video_streams = [s for s in streams if isinstance(s, dict) and s.get("codec_type") == "video"]
    audio_streams = [s for s in streams if isinstance(s, dict) and s.get("codec_type") == "audio"]

    result = dict(defaults)
    try:
        fmt_dur = float(fmt.get("duration") or 0.0)
        if fmt_dur > 0.0:
            result["duration"] = fmt_dur
    except (TypeError, ValueError):
        pass

    if video_streams:
        v0 = video_streams[0]
        parsed_rate = _parse_ffprobe_rate(v0.get("avg_frame_rate")) or _parse_ffprobe_rate(v0.get("r_frame_rate"))
        if parsed_rate is not None:
            fps, num, den = parsed_rate
            result["fps"] = round(fps, 3)
            result["fps_num"] = num
            result["fps_den"] = den
        try:
            width = int(v0.get("width") or 0)
            height = int(v0.get("height") or 0)
            if width > 0 and height > 0:
                result["width"] = width
                result["height"] = height
        except (TypeError, ValueError):
            pass
        if result["duration"] <= 0.0:
            try:
                v_dur = float(v0.get("duration") or 0.0)
                if v_dur > 0.0:
                    result["duration"] = v_dur
            except (TypeError, ValueError):
                pass

    if audio_streams:
        result["audio_tracks"] = len(audio_streams)
        a0 = audio_streams[0]
        try:
            sr = int(a0.get("sample_rate") or 0)
            if sr > 0:
                result["audio_sample_rate"] = sr
        except (TypeError, ValueError):
            pass
        try:
            ch = int(a0.get("channels") or 0)
            if ch > 0:
                result["audio_channels"] = ch
        except (TypeError, ValueError):
            pass
    else:
        result["audio_tracks"] = 0

    return result


_WINDOWS_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}
)


def sanitize_filename(name: str, max_len: int = 120) -> str:
    clean = re.sub(r'[\x00-\x1f\\/*?:"<>|]', "", str(name or ""))
    # Substituir colchetes [] por hífen conforme padrão YouTube / Windows
    clean = re.sub(r"^\[\s*([^\[\]]+?)\s*\]\s*[-–—:]?\s*", r"\1 - ", clean)
    clean = re.sub(r"\[\s*([^\[\]]+?)\s*\]", r"\1", clean)
    clean = clean.replace("[", "-").replace("]", "-")
    clean = re.sub(r"\s*-\s*-\s*", " - ", clean)
    clean = re.sub(r"\s+", " ", clean).strip(" -").rstrip(" .-")
    clean = clean[:max_len].rstrip(" .-")
    if not clean:
        return "video"
    head = clean.split(".", 1)[0].rstrip(" ").upper()
    if head in _WINDOWS_RESERVED_NAMES:
        clean = f"_{clean}"[:max_len].rstrip(" .-") or "_video"
    return clean


def _unique_path(path: Path) -> Path:
    """Evita sobrescrita silenciosa acrescentando sufixo ' (2)', ' (3)', ... caso o arquivo já exista."""
    if not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix
    parent = path.parent
    counter = 2
    while True:
        cand = parent / f"{stem} ({counter}){suffix}"
        if not cand.exists():
            return cand
        counter += 1


def _truncate_stem_for_windows_max_path(
    parent_dir: Path,
    prefix_date: str,
    clean_title: str,
    fallback_stem: str,
) -> str:
    """Limita o stem final para manter caminho final e temporários derivados abaixo de 260 chars."""
    parent_len = len(str(parent_dir).rstrip("\\/"))
    obs_len = len(str(_app_config.OBS_RECORDINGS_DIR).rstrip("\\/"))
    effective_dir_len = max(parent_len, obs_len)
    max_stem_len = WINDOWS_MAX_PATH_LEN - effective_dir_len - 1 - _MAX_TEMP_SUFFIX_RESERVE
    if max_stem_len < 1:
        # Se apenas OBS_RECORDINGS_DIR for extremo, ainda garante limite para parent_dir.
        max_stem_len = max(1, WINDOWS_MAX_PATH_LEN - parent_len - 1 - _MAX_TEMP_SUFFIX_RESERVE)

    if prefix_date:
        if clean_title:
            avail_title = max_stem_len - len(prefix_date) - 3  # " - "
            if avail_title > 0:
                trimmed_title = clean_title[:avail_title].rstrip(" .-")
                stem = f"{prefix_date} - {trimmed_title}" if trimmed_title else prefix_date[:max_stem_len].rstrip(" .-")
            else:
                stem = prefix_date[:max_stem_len].rstrip(" .-")
        else:
            stem = prefix_date[:max_stem_len].rstrip(" .-")
    else:
        raw_stem = clean_title or fallback_stem
        stem = raw_stem[:max_stem_len].rstrip(" .-")

    if not stem:
        stem = "video"[:max_stem_len]

    head = stem.split(".", 1)[0].rstrip(" ").upper()
    if head in _WINDOWS_RESERVED_NAMES:
        stem = f"_{stem}"[:max_stem_len].rstrip(" .-") or ("_" if max_stem_len == 1 else "_v"[:max_stem_len])

    return stem


def rename_mkv_and_srt(original_mkv_path: Path, title: str, game_name: str = "") -> dict[str, Any]:
    if not original_mkv_path.exists():
        detail, info = friendly_errors.format_friendly_error(
            f"Arquivo MKV não encontrado: {original_mkv_path}",
            fallback_code="video_ausente",
        )
        return {"success": False, "error": detail, "error_info": info}

    parent_dir = original_mkv_path.parent
    base_name = original_mkv_path.stem

    match_date = re.match(r"^(\d{4}-\d{2}-\d{2}\s+\d{2}-\d{2}-\d{2})", base_name)
    prefix_date = match_date.group(1) if match_date else ""

    clean_title = sanitize_filename(title)
    clean_game = sanitize_filename(game_name) if game_name else ""
    if clean_game and clean_game.lower() not in clean_title.lower():
        clean_title = f"{clean_game} - {clean_title}"

    new_stem = _truncate_stem_for_windows_max_path(parent_dir, prefix_date, clean_title, base_name)

    ext = original_mkv_path.suffix or ".mkv"
    new_mkv_path = parent_dir / f"{new_stem}{ext}"
    if new_mkv_path != original_mkv_path and new_mkv_path.exists():
        new_mkv_path = _unique_path(new_mkv_path)

    try:
        if original_mkv_path != new_mkv_path:
            safe_rename_windows(original_mkv_path, new_mkv_path)
            print(f"Vídeo renomeado para: {new_mkv_path.name}")
    except Exception as e:
        detail, info = friendly_errors.format_friendly_error(e, fallback_code="falha_gravacao_arquivo")
        print(f"[MEDIA] Erro ao renomear vídeo: {info['technical']}", flush=True)
        return {"success": False, "error": detail, "error_info": info}

    old_srt = original_mkv_path.with_suffix(".srt")
    new_srt = new_mkv_path.with_suffix(".srt")
    if old_srt.exists() and old_srt != new_srt:
        try:
            if new_srt.exists():
                new_srt = _unique_path(new_srt)
            safe_rename_windows(old_srt, new_srt)
            print(f"Legenda renomeada para: {new_srt.name}")
        except Exception as e:
            print(f"Aviso: não foi possível renomear SRT: {e}")

    return {
        "success": True,
        "old_name": original_mkv_path.name,
        "new_name": new_mkv_path.name,
        "new_path": str(new_mkv_path),
        "srt_path": str(new_srt) if new_srt.exists() else None,
    }


VALID_ORIENTATIONS = ("16_9", "9_16")
VALID_CONTAINERS = ("mkv", "mp4")
VALID_VERTICAL_LAYOUTS = ("center_crop", "blur_pad", "split_screen")
VALID_CAM_CORNERS = ("top_left", "top_right", "bottom_left", "bottom_right")
VALID_NAME_PATTERNS = ("padrao", "titulo_primeiro", "titulo_tempo")

_VERTICAL_TARGET_SIZE = (1080, 1920)
_CLIP_COLLISION_RESERVE = len(" (99)")


def _has_usable_filename_chars(raw: str) -> bool:
    return bool(re.sub(r'[\x00-\x1f\\/*?:"<>|.\-\s]+', "", raw))


def build_clip_output_path(
    mkv_path: Path,
    clip_title: str,
    *,
    start_sec: float = 0.0,
    container: str = "mkv",
    name_pattern: str = "padrao",
    group_by_source: bool = False,
    clips_dir: Path | None = None,
) -> Path:
    """Monta o caminho de saída seguro de um corte dentro de CLIPS_DIR."""
    base_dir = clips_dir if clips_dir is not None else CLIPS_DIR
    base_dir.mkdir(parents=True, exist_ok=True)
    base_root = base_dir.resolve()

    safe_container = container if container in VALID_CONTAINERS else "mkv"
    ext = ".mp4" if safe_container == "mp4" else ".mkv"
    pattern = name_pattern if name_pattern in VALID_NAME_PATTERNS else "padrao"

    target_dir = base_dir
    if group_by_source:
        base_len = len(str(base_dir).rstrip("\\/"))
        max_folder_len = min(
            60,
            max(8, WINDOWS_MAX_PATH_LEN - base_len - 1 - 1 - len(ext) - _CLIP_COLLISION_RESERVE - 24),
        )
        raw_stem = str(mkv_path.stem or "")
        if _has_usable_filename_chars(raw_stem):
            folder_name = sanitize_filename(raw_stem, max_len=max_folder_len) or "Gravacao"
        else:
            folder_name = "Gravacao"
        candidate_dir = base_dir / folder_name
        resolved_dir = candidate_dir.resolve()
        if resolved_dir == base_root or not resolved_dir.is_relative_to(base_root):
            raise ValueError("Subpasta de saída fora da pasta de cortes permitida.")
        candidate_dir.mkdir(parents=True, exist_ok=True)
        target_dir = candidate_dir

    raw_title = str(clip_title or "").strip()
    if raw_title and _has_usable_filename_chars(raw_title):
        clean_clip_name = sanitize_filename(raw_title, max_len=80) or "Corte"
    else:
        clean_clip_name = "Corte"

    # Evitar estouro do limite MAX_PATH (260 chars) no Windows usando prefixo compacto do vídeo
    match_date = re.match(r"^(\d{4}-\d{2}-\d{2}\s+\d{2}-\d{2}-\d{2})", mkv_path.stem)
    source_prefix = match_date.group(1) if match_date else sanitize_filename(mkv_path.stem, max_len=45)

    if pattern == "titulo_primeiro":
        raw_file_stem = f"{clean_clip_name} - {source_prefix}"
    elif pattern == "titulo_tempo":
        start_tag = format_seconds_to_hhmmss(max(0.0, float(start_sec))).replace(":", "-")
        raw_file_stem = f"{clean_clip_name} ({start_tag})"
    else:
        raw_file_stem = f"{source_prefix} - Corte - {clean_clip_name}"

    target_dir_len = len(str(target_dir).rstrip("\\/"))
    max_stem_len = max(1, WINDOWS_MAX_PATH_LEN - target_dir_len - 1 - len(ext) - _CLIP_COLLISION_RESERVE)
    stem = raw_file_stem[:max_stem_len].rstrip(" .-")
    if not stem:
        stem = "Corte"[:max_stem_len]

    head = stem.split(".", 1)[0].rstrip(" ").upper()
    if head in _WINDOWS_RESERVED_NAMES:
        stem = f"_{stem}"[:max_stem_len].rstrip(" .-") or ("_" if max_stem_len == 1 else "_c"[:max_stem_len])

    candidate = target_dir / f"{stem}{ext}"
    resolved_candidate = candidate.resolve()
    if resolved_candidate == base_root or not resolved_candidate.is_relative_to(base_root):
        raise ValueError("Caminho de saída do corte fora da pasta de cortes permitida.")

    return _unique_path(candidate)


def build_vertical_video_filter(
    vertical_layout: str = "center_crop",
    cam_corner: str = "top_left",
    target_w: int = 1080,
    target_h: int = 1920,
) -> str:
    """Monta grafo FFmpeg determinístico `[0:v:0] -> [vout]` para saída vertical 9:16."""
    layout = vertical_layout if vertical_layout in VALID_VERTICAL_LAYOUTS else "center_crop"
    corner = cam_corner if cam_corner in VALID_CAM_CORNERS else "top_left"
    w = max(2, int(target_w) & ~1)
    h = max(2, int(target_h) & ~1)

    if layout == "blur_pad":
        # Raio proporcional seguro para planos de croma do yuv420p (20 em 1080x1920)
        blur_r = min(20, max(2, w // 54))
        return (
            f"[0:v:0]split=2[bg_src][fg_src];"
            f"[bg_src]scale={w}:{h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h},boxblur={blur_r}:5,setsar=1[bg];"
            f"[fg_src]scale={w}:{h}:force_original_aspect_ratio=decrease,setsar=1[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[vout]"
        )

    if layout == "split_screen":
        cam_h = max(2, (h // 3) & ~1)
        game_h = max(2, (h - cam_h) & ~1)
        corner_xy = {
            "top_left": ("0", "0"),
            "top_right": ("iw-iw/3", "0"),
            "bottom_left": ("0", "ih-ih/3"),
            "bottom_right": ("iw-iw/3", "ih-ih/3"),
        }
        cx, cy = corner_xy[corner]
        return (
            f"[0:v:0]split=2[cam_src][game_src];"
            f"[cam_src]crop=iw/3:ih/3:{cx}:{cy},"
            f"scale={w}:{cam_h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{cam_h},setsar=1[cam];"
            f"[game_src]scale={w}:{game_h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{game_h},setsar=1[game];"
            f"[cam][game]vstack=inputs=2,setsar=1[vout]"
        )

    # Padrão: center_crop
    return f"[0:v:0]crop='min(iw,ih*9/16)':'min(ih,iw*16/9)',scale={w}:{h}:flags=lanczos,setsar=1[vout]"


_PRIMARY_AAC_ARGS = ("-c:a:0", "aac", "-b:a:0", "320k", "-ar:a:0", "48000", "-ac:a:0", "2")


def _probe_highlight_source(
    mkv_path: Path,
    source_info: dict[str, Any] | None = None,
) -> tuple[int, bool, float, str, int]:
    already_normalized = False
    source_duration = 0.0
    primary_audio_codec = ""
    primary_audio_channels = 0
    try:
        info = source_info if source_info is not None else inspect_mkv_audio_norm(mkv_path)
        stream_count = info["audio_streams"]
        already_normalized = info["is_normalized"]
        source_duration = float(info.get("duration") or 0.0)
        codecs = info.get("audio_codecs") or []
        channels = info.get("audio_channels") or []
        if codecs:
            primary_audio_codec = str(codecs[0]).lower()
        if channels:
            primary_audio_channels = int(channels[0] or 0)
    except Exception:
        stream_count = 1
    return stream_count, already_normalized, source_duration, primary_audio_codec, primary_audio_channels


def _build_highlight_audio_args(
    *,
    stream_count: int,
    already_normalized: bool,
    boost_discord: bool,
    primary_audio_codec: str,
    primary_audio_channels: int,
    effective_keep_all: bool,
    reencode_video: bool,
    container: str,
) -> tuple[str | None, list[str], list[str]]:
    if already_normalized or not boost_discord:
        # Se o MKV já teve a Faixa 1 normalizada no padrão YouTube Gold, evita normalizar 2x
        mp4_audio_needs_transcode = container == "mp4" and (primary_audio_codec != "aac" or primary_audio_channels > 2)
        map_args = ["-map", "0:a" if effective_keep_all else "0:a:0"]
        codec_args = list(_PRIMARY_AAC_ARGS) if (reencode_video or mp4_audio_needs_transcode) else ["-c:a", "copy"]
        if reencode_video and effective_keep_all and stream_count > 1:
            for a_idx in range(1, stream_count):
                codec_args.extend([f"-c:a:{a_idx}", "aac", f"-b:a:{a_idx}", "192k"])
        return None, map_args, codec_args

    audio_filter = YOUTUBE_GOLD_FILTER_MULTI if stream_count >= 3 else YOUTUBE_GOLD_FILTER_SINGLE
    map_args = ["-map", "[aout]"]
    codec_args = list(_PRIMARY_AAC_ARGS)
    if effective_keep_all and stream_count > 1:
        extra_codec = "aac" if reencode_video else "copy"
        for a_idx in range(1, stream_count):
            map_args.extend(["-map", f"0:a:{a_idx}"])
            codec_args.extend([f"-c:a:{a_idx}", extra_codec])
    return audio_filter, map_args, codec_args


def _build_highlight_ffmpeg_cmd(
    *,
    mkv_path: Path,
    output_clip_path: Path,
    start_sec: float,
    dur: float,
    stream_count: int,
    already_normalized: bool,
    boost_discord: bool,
    primary_audio_codec: str = "",
    primary_audio_channels: int = 0,
    keep_all_tracks: bool = False,
    exact_cut: bool = False,
    orientation: str = "16_9",
    container: str = "mkv",
    vertical_layout: str = "center_crop",
    cam_corner: str = "top_left",
) -> list[str]:
    # MP4 sempre força faixa única de áudio estéreo para compatibilidade com players e plataformas
    effective_keep_all = bool(keep_all_tracks) and container == "mkv"
    reencode_video = (orientation == "9_16") or bool(exact_cut)

    video_codec_args = (
        ["-c:v", "libx264", "-preset", "fast", "-crf", "16", "-pix_fmt", "yuv420p"]
        if reencode_video
        else ["-c:v", "copy"]
    )
    seek_args = (
        ["-ss", f"{max(0.0, start_sec - 4.0):.2f}", "-i", str(mkv_path), "-ss", f"{min(4.0, start_sec):.2f}"]
        if reencode_video
        else ["-ss", f"{start_sec:.2f}", "-i", str(mkv_path)]
    )
    mp4_flags = ["-movflags", "+faststart"] if container == "mp4" else []

    video_filter = (
        build_vertical_video_filter(
            vertical_layout=vertical_layout,
            cam_corner=cam_corner,
            target_w=_VERTICAL_TARGET_SIZE[0],
            target_h=_VERTICAL_TARGET_SIZE[1],
        )
        if orientation == "9_16"
        else None
    )
    video_map = "[vout]" if video_filter else "0:v:0"

    audio_filter, audio_map_args, audio_codec_args = _build_highlight_audio_args(
        stream_count=stream_count,
        already_normalized=already_normalized,
        boost_discord=boost_discord,
        primary_audio_codec=primary_audio_codec,
        primary_audio_channels=primary_audio_channels,
        effective_keep_all=effective_keep_all,
        reencode_video=reencode_video,
        container=container,
    )
    filter_parts = [f for f in (video_filter, audio_filter) if f]
    filter_complex = ";".join(filter_parts) if filter_parts else None

    cmd = ["ffmpeg", "-y", *seek_args, "-t", f"{dur:.2f}"]
    if filter_complex:
        cmd.extend(["-filter_complex", filter_complex])
    cmd.extend(
        [
            "-map",
            video_map,
            *audio_map_args,
            *video_codec_args,
            *audio_codec_args,
            "-avoid_negative_ts",
            "make_zero",
            *mp4_flags,
            str(output_clip_path),
        ]
    )
    return cmd


def _verify_exported_clip(
    output_clip_path: Path,
    start_sec: float,
    dur: float,
    source_duration: float,
    stream_count: int,
    effective_keep_all: bool,
    orientation: str,
) -> dict[str, Any]:
    # C4: conferência automática (nunca apaga o corte; só informa verde/amarelo/vermelho)
    expected_dur = dur
    if source_duration > 0:
        expected_dur = max(1.0, min(start_sec + dur, source_duration) - start_sec)
    expected_tracks = max(1, stream_count) if effective_keep_all else 1
    expected_dims = _VERTICAL_TARGET_SIZE if orientation == "9_16" else None
    try:
        return verify_clip(
            output_clip_path,
            expected_dur,
            expected_tracks,
            expected_dimensions=expected_dims,
        )
    except Exception as e:  # a conferência jamais pode derrubar uma exportação que deu certo
        return {"status": "warn", "message": f"Não foi possível conferir o corte automaticamente: {e}"}


def export_lossless_highlight(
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
    remove_silence: bool = False,
    silence_noise_db: float = -35.0,
    silence_min_duration: float = 1.0,
    silence_margin_sec: float = 0.2,
    clips_dir: Path | None = None,
) -> dict[str, Any]:
    if remove_silence:
        from app.silence_trim import export_highlight_with_silence_trim

        return export_highlight_with_silence_trim(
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
            source_info=source_info,
            silence_noise_db=silence_noise_db,
            silence_min_duration=silence_min_duration,
            silence_margin_sec=silence_margin_sec,
            fallback_exporter=export_lossless_highlight,
        )

    orientation = orientation if orientation in VALID_ORIENTATIONS else "16_9"
    container = container if container in VALID_CONTAINERS else "mkv"
    vertical_layout = vertical_layout if vertical_layout in VALID_VERTICAL_LAYOUTS else "center_crop"
    cam_corner = cam_corner if cam_corner in VALID_CAM_CORNERS else "top_left"
    name_pattern = name_pattern if name_pattern in VALID_NAME_PATTERNS else "padrao"

    dur = max(1.0, float(end_sec) - float(start_sec))
    start_sec = max(0.0, float(start_sec))

    output_clip_path = build_clip_output_path(
        mkv_path,
        clip_title,
        start_sec=start_sec,
        container=container,
        name_pattern=name_pattern,
        group_by_source=bool(group_by_source),
        clips_dir=clips_dir,
    )

    (
        stream_count,
        already_normalized,
        source_duration,
        primary_audio_codec,
        primary_audio_channels,
    ) = _probe_highlight_source(mkv_path, source_info=source_info)

    effective_keep_all = bool(keep_all_tracks) and container == "mkv"
    effective_exact_cut = (orientation == "9_16") or bool(exact_cut)
    cmd = _build_highlight_ffmpeg_cmd(
        mkv_path=mkv_path,
        output_clip_path=output_clip_path,
        start_sec=start_sec,
        dur=dur,
        stream_count=stream_count,
        already_normalized=already_normalized,
        boost_discord=boost_discord,
        primary_audio_codec=primary_audio_codec,
        primary_audio_channels=primary_audio_channels,
        keep_all_tracks=keep_all_tracks,
        exact_cut=exact_cut,
        orientation=orientation,
        container=container,
        vertical_layout=vertical_layout,
        cam_corner=cam_corner,
    )

    export_timeout = max(300, int(dur * 10))
    try:
        run_silent(cmd, capture_output=True, check=True, timeout=export_timeout)
        verification = _verify_exported_clip(
            output_clip_path=output_clip_path,
            start_sec=start_sec,
            dur=dur,
            source_duration=source_duration,
            stream_count=stream_count,
            effective_keep_all=effective_keep_all,
            orientation=orientation,
        )
        return {
            "success": True,
            "clip_path": str(output_clip_path),
            "filename": output_clip_path.name,
            "duration": dur,
            "exact_cut": effective_exact_cut,
            "orientation": orientation,
            "container": container,
            "vertical_layout": vertical_layout,
            "cam_corner": cam_corner,
            "verification": verification,
        }
    except subprocess.TimeoutExpired:
        try:
            safe_unlink_windows(output_clip_path, missing_ok=True)
        except Exception:
            pass
        return {"success": False, "error": f"FFmpeg excedeu o tempo limite ({export_timeout}s) ao exportar o corte."}
    except subprocess.CalledProcessError as e:
        raw_stderr = (e.stderr or b"").decode("utf-8", errors="ignore")[-500:].strip()
        detail, info = friendly_errors.format_friendly_error(raw_stderr or e, fallback_code="falha_ffmpeg")
        print(f"[MEDIA] FFmpeg falhou ao exportar corte: {info['technical']}", flush=True)
        return {"success": False, "error": detail, "error_info": info}
    except FileNotFoundError:
        return {"success": False, "error": "FFmpeg não encontrado. Abra o Diagnóstico para conferir a instalação."}


def _escape_concat_path(path: Path) -> str:
    """Escapa caminho para a diretiva ``file '...'`` do demuxer concat do FFmpeg (inclusive Windows)."""
    normalized = str(path.resolve()).replace("\\", "/")
    return normalized.replace("'", "'\\''")


def concat_lossless_clips(
    segment_paths: list[Path],
    output_path: Path,
    *,
    container: str = "mkv",
    timeout: int = 600,
) -> dict[str, Any]:
    """Concatena segmentos em um único arquivo via demuxer ``concat`` do FFmpeg com ``-c copy``."""
    paths = [Path(p) for p in segment_paths]
    if not paths:
        return {"success": False, "error": "Nenhum segmento informado para unir."}
    for p in paths:
        if not p.exists():
            return {"success": False, "error": f"Segmento temporário não encontrado: {p.name}"}

    safe_container = container if container in VALID_CONTAINERS else "mkv"
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    concat_list_path = out.parent / f".concat_{out.stem}.txt"

    lines = [f"file '{_escape_concat_path(p)}'\n" for p in paths]
    try:
        concat_list_path.write_text("".join(lines), encoding="utf-8", newline="\n")
    except OSError as e:
        return {"success": False, "error": f"Não foi possível preparar a lista de concatenação: {e}"}

    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_list_path),
        "-map",
        "0",
        "-c",
        "copy",
    ]
    if safe_container == "mp4":
        cmd.extend(["-movflags", "+faststart"])
    cmd.append(str(out))

    try:
        run_silent(cmd, capture_output=True, check=True, timeout=max(60, int(timeout)))
        if not out.exists() or out.stat().st_size <= 0:
            safe_unlink_windows(out, missing_ok=True)
            return {"success": False, "error": "FFmpeg não gerou um arquivo de compilação válido."}
        return {"success": True, "output_path": str(out)}
    except subprocess.TimeoutExpired:
        safe_unlink_windows(out, missing_ok=True)
        return {"success": False, "error": f"FFmpeg excedeu o tempo limite ({timeout}s) ao unir os cortes."}
    except subprocess.CalledProcessError as e:
        safe_unlink_windows(out, missing_ok=True)
        stderr_raw = e.stderr or b""
        err_text = (
            stderr_raw.decode("utf-8", errors="ignore")
            if isinstance(stderr_raw, (bytes, bytearray))
            else str(stderr_raw)
        )
        return {"success": False, "error": err_text[-500:] or "Falha ao unir os cortes com FFmpeg."}
    except FileNotFoundError:
        safe_unlink_windows(out, missing_ok=True)
        return {"success": False, "error": "FFmpeg não encontrado. Abra o Diagnóstico para conferir a instalação."}
    finally:
        try:
            safe_unlink_windows(concat_list_path, missing_ok=True)
        except OSError:
            pass


def _ms_to_mkv_time(ms: int) -> str:
    ms = max(0, int(ms))
    hrs = ms // 3600000
    mins = (ms % 3600000) // 60000
    secs = (ms % 60000) // 1000
    rem_ms = ms % 1000
    return f"{hrs:02d}:{mins:02d}:{secs:02d}.{rem_ms:03d}000000"


def _escape_ffmetadata(val: str) -> str:
    s = str(val or "").replace("\\", "\\\\")
    for ch in ("=", ";", "#", "\n"):
        s = s.replace(ch, f"\\{ch}")
    return s


def _build_chapter_entries(
    chapters: list[dict[str, Any]], highlights: list[dict[str, Any]], total_duration_sec: float, mode: str = "both"
) -> list[dict[str, Any]]:
    total_ms = max(1000, int(round(total_duration_sec * 1000)))
    entries: list[dict[str, Any]] = []

    if mode in ("chapters", "both"):
        for c in chapters or []:
            if not isinstance(c, dict):
                continue
            st = parse_timestamp_to_seconds(c.get("timestamp") or c.get("time"))
            # Compara já arredondado: 0,9996 s num vídeo de 1 s viraria um capítulo de duração zero.
            if st is None or st < 0 or int(round(st * 1000)) >= total_ms:
                continue
            title = str(c.get("title") or c.get("name") or "Capítulo").strip()
            entries.append({"start_ms": int(round(st * 1000)), "end_ms": None, "title": title})

    if mode in ("highlights", "both"):
        for h in highlights or []:
            if not isinstance(h, dict):
                continue
            st = parse_timestamp_to_seconds(h.get("start"))
            if st is None:
                st = parse_timestamp_to_seconds(h.get("start_time"))
            et = parse_timestamp_to_seconds(h.get("end"))
            if et is None:
                et = parse_timestamp_to_seconds(h.get("end_time"))
            if st is None or st < 0 or int(round(st * 1000)) >= total_ms:
                continue
            start_ms = int(round(st * 1000))
            end_ms = (
                int(round(min(et, total_duration_sec) * 1000))
                if (et is not None and et > st)
                else min(total_ms, start_ms + 30000)
            )
            score = h.get("score", 90)
            title = str(h.get("title") or "Melhor Momento").strip()
            entries.append({"start_ms": start_ms, "end_ms": end_ms, "title": f"★ Hype {score} - {title}"})

    entries.sort(key=lambda e: e["start_ms"])

    # Preencher end_ms ausentes e garantir intervalos válidos
    cleaned: list[dict[str, Any]] = []
    for i, e in enumerate(entries):
        s_ms = e["start_ms"]
        if e["end_ms"] is not None and e["end_ms"] > s_ms:
            e_ms = min(total_ms, e["end_ms"])
        elif i + 1 < len(entries) and entries[i + 1]["start_ms"] > s_ms:
            e_ms = entries[i + 1]["start_ms"]
        else:
            e_ms = total_ms
        if e_ms <= s_ms:
            e_ms = min(total_ms, s_ms + 1000)
        cleaned.append({"start_ms": s_ms, "end_ms": e_ms, "title": e["title"]})

    return cleaned


def find_mkvpropedit() -> str | None:
    """
    Localiza o executável mkvpropedit (MKVToolNix) tanto no PATH do sistema
    quanto nos diretórios padrão de instalação do Windows.
    """
    found = shutil.which("mkvpropedit")
    if found:
        return found

    if os.name == "nt":
        candidates = []
        for env_var in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
            base = os.environ.get(env_var)
            if base:
                candidates.append(Path(base) / "MKVToolNix" / "mkvpropedit.exe")
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            candidates.append(Path(local_app) / "Programs" / "MKVToolNix" / "mkvpropedit.exe")
        user_profile = os.environ.get("USERPROFILE")
        if user_profile:
            candidates.append(Path(user_profile) / "scoop" / "shims" / "mkvpropedit.exe")
        candidates.extend(
            [
                Path(r"C:\Program Files\MKVToolNix\mkvpropedit.exe"),
                Path(r"C:\Program Files (x86)\MKVToolNix\mkvpropedit.exe"),
                Path(r"C:\ProgramData\chocolatey\bin\mkvpropedit.exe"),
            ]
        )

        seen = set()
        for cand in candidates:
            key = str(cand).lower()
            if key in seen:
                continue
            seen.add(key)
            if cand.exists():
                return str(cand)

    return None


def embed_chapters_into_mkv(
    mkv_path: Path, chapters: list[dict[str, Any]], highlights: list[dict[str, Any]], mode: str = "both"
) -> dict[str, Any]:
    """
    Embute capítulos e/ou melhores momentos diretamente no arquivo MKV original
    SEM re-renderização (100% lossless) e preservando o mtime original.
    Usa mkvpropedit (in-place em <0.5s) se instalado; caso contrário usa FFmpeg -c copy
    com substituição atômica segura após verificação com ffprobe.
    """
    if not mkv_path.exists():
        return {"success": False, "error": f"Arquivo MKV não encontrado: {mkv_path}"}

    try:
        orig_stat = mkv_path.stat()
        orig_atime = orig_stat.st_atime
        orig_mtime = orig_stat.st_mtime
        orig_streams, total_dur = get_audio_stream_count_and_duration(mkv_path)
    except Exception as e:
        return {"success": False, "error": f"Falha ao inspecionar MKV com ffprobe: {e}"}

    entries = _build_chapter_entries(chapters, highlights, total_dur, mode=mode)
    if not entries:
        return {"success": False, "error": "Nenhum capítulo ou melhor momento válido para embutir."}

    if mkv_path.suffix.lower() == ".ts":
        return {"success": False, "error": "Arquivos .ts não guardam capítulos. Grave em MKV ou MP4."}

    tmp_dir = Path(tempfile.mkdtemp(prefix="banido_chapters_"))
    source_suffix = mkv_path.suffix or ".mkv"
    is_mkv_container = source_suffix.lower() == ".mkv"
    mkvpropedit = find_mkvpropedit() if is_mkv_container else None
    t0 = time.time()

    try:
        if mkvpropedit:
            # Modo instantâneo in-place (<0.5s até em arquivos de 137 GB!)
            xml_lines = [
                '<?xml version="1.0" encoding="UTF-8"?>',
                '<!DOCTYPE Chapters SYSTEM "matroskachapters.dtd">',
                "<Chapters>",
                "  <EditionEntry>",
            ]
            for entry in entries:
                xml_lines.extend(
                    [
                        "    <ChapterAtom>",
                        f"      <ChapterTimeStart>{_ms_to_mkv_time(entry['start_ms'])}</ChapterTimeStart>",
                        f"      <ChapterTimeEnd>{_ms_to_mkv_time(entry['end_ms'])}</ChapterTimeEnd>",
                        "      <ChapterDisplay>",
                        f"        <ChapterString>{xml_escape(entry['title'])}</ChapterString>",
                        "        <ChapterLanguage>por</ChapterLanguage>",
                        "        <ChapLanguageIETF>pt-BR</ChapLanguageIETF>",
                        "      </ChapterDisplay>",
                        "    </ChapterAtom>",
                    ]
                )
            xml_lines.extend(["  </EditionEntry>", "</Chapters>"])
            xml_path = tmp_dir / "chapters.xml"
            xml_path.write_text("\n".join(xml_lines), encoding="utf-8")

            mkv_res = run_silent(
                [mkvpropedit, str(mkv_path), "--chapters", str(xml_path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            if mkv_res.returncode != 0:
                err_msg = (mkv_res.stderr or mkv_res.stdout or "").strip()[-400:]
                raw_err = f"mkvpropedit falhou: {err_msg}" if err_msg else "mkvpropedit falhou"
                detail, info = friendly_errors.format_friendly_error(raw_err, fallback_code="falha_mkvpropedit")
                print(f"[MEDIA] {raw_err}", flush=True)
                return {"success": False, "error": detail, "error_info": info}

            try:
                os.utime(str(mkv_path), (orig_atime, orig_mtime))
            except Exception:
                pass

            elapsed = round(time.time() - t0, 2)
            return {
                "success": True,
                "method": f"mkvpropedit (in-place instantâneo em {elapsed:.2f}s)",
                "elapsed_sec": elapsed,
                "chapters_count": len(entries),
                "filename": mkv_path.name,
            }

        # Fallback 100% lossless via FFmpeg stream copy (-c copy)
        meta_lines = [";FFMETADATA1"]
        for entry in entries:
            meta_lines.extend(
                [
                    "[CHAPTER]",
                    "TIMEBASE=1/1000",
                    f"START={entry['start_ms']}",
                    f"END={entry['end_ms']}",
                    f"title={_escape_ffmetadata(entry['title'])}",
                ]
            )
        meta_path = tmp_dir / "chapters.ffmeta"
        meta_path.write_text("\n".join(meta_lines) + "\n", encoding="utf-8")

        try:
            temp_mkv = build_short_temp_path(mkv_path, "chapters", f"_tmp{source_suffix}")
        except OSError as e:
            return {"success": False, "error": str(e)}
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(mkv_path),
            "-i",
            str(meta_path),
            "-map",
            "0",
            "-map_metadata",
            "0",
            "-map_chapters",
            "1",
            "-c",
            "copy",
            str(temp_mkv),
        ]
        embed_timeout = 600
        try:
            ff_res = run_silent(cmd, capture_output=True, timeout=embed_timeout)
        except subprocess.TimeoutExpired:
            safe_unlink_windows(temp_mkv, missing_ok=True)
            return {
                "success": False,
                "error": f"FFmpeg excedeu o tempo limite ({embed_timeout}s) ao embutir capítulos. Original preservado.",
            }
        if ff_res.returncode != 0 or not temp_mkv.exists():
            if temp_mkv.exists():
                safe_unlink_windows(temp_mkv, missing_ok=True)
            raw_err = (
                f"FFmpeg falhou ao embutir capítulos: {(ff_res.stderr or b'').decode('utf-8', errors='ignore')[-400:]}"
            )
            detail, info = friendly_errors.format_friendly_error(raw_err, fallback_code="falha_ffmpeg")
            print(f"[MEDIA] {raw_err}", flush=True)
            return {"success": False, "error": detail, "error_info": info}

        # Verificação completa (tamanho, vídeo, áudio e duração) antes de substituir o original
        rep = _validate_and_replace_mkv(
            mkv_path=mkv_path,
            temp_mkv=temp_mkv,
            orig_size=orig_stat.st_size,
            orig_duration=total_dur,
            orig_atime=orig_atime,
            orig_mtime=orig_mtime,
            min_size_ratio=0.90,
            valid_audio_counts=(orig_streams,),
            missing_error="Arquivo temporário de capítulos não encontrado. Original preservado.",
            size_error=lambda _new, _orig: (
                "Verificação de integridade falhou (arquivo resultante menor que o esperado). Original preservado."
            ),
            streams_error=lambda new_info: (
                f"Contagem de streams divergiu após remux (vídeo={new_info['video_streams']}, "
                f"áudio={new_info['audio_streams']} vs esperado {orig_streams}). Original preservado."
            ),
            duration_error=lambda new_dur, orig_dur: (
                f"Duração divergiu após remux ({new_dur:.1f}s vs {orig_dur:.1f}s). Original preservado."
            ),
            locked_error=lambda replace_err: (
                f"Arquivo original está bloqueado ou em uso ({replace_err}). "
                "Feche players ou programas usando o vídeo e tente novamente."
            ),
            generic_error_prefix="Erro ao embutir capítulos",
        )
        if not rep["success"]:
            # Não há retomada para capítulos: não deixar uma cópia oculta do vídeo ocupando o disco.
            safe_unlink_windows(temp_mkv, missing_ok=True)
            return {"success": False, "error": rep["error"]}

        elapsed = round(time.time() - t0, 2)
        return {
            "success": True,
            "method": f"ffmpeg -c copy (lossless em {elapsed:.1f}s)",
            "elapsed_sec": elapsed,
            "chapters_count": len(entries),
            "filename": mkv_path.name,
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


NON_MKV_AUDIO_MSG = "O ajuste de volume funciona somente em gravações MKV. O arquivo original não foi alterado."


def prepare_single_pass_norm(mkv_path: Path) -> dict[str, Any]:
    """
    Valida pré-condições para a normalização YouTube Gold em Passada Única
    (durante a extração paralela do Whisper).
    Retorna {"should_run": True, "temp_mkv": Path, "orig_info": dict, ...} ou o motivo de skip/erro.
    """
    if not mkv_path.exists():
        return {"should_run": False, "already_normalized": False, "error": f"Arquivo MKV não encontrado: {mkv_path}"}

    if mkv_path.suffix.lower() != ".mkv":
        return {"should_run": False, "already_normalized": False, "error": NON_MKV_AUDIO_MSG}

    try:
        with open(mkv_path, "rb") as tf:
            tf.read(16)
    except OSError as e:
        return {
            "should_run": False,
            "already_normalized": False,
            "error": f"Sem permissão ou arquivo em uso/bloqueado: {e}",
        }

    try:
        orig_stat = mkv_path.stat()
        orig_size = orig_stat.st_size
        info = inspect_mkv_audio_norm(mkv_path)
    except Exception as e:
        return {"should_run": False, "already_normalized": False, "error": f"Falha ao inspecionar MKV com ffprobe: {e}"}

    if info["audio_streams"] == 0:
        return {"should_run": False, "already_normalized": False, "error": "O vídeo não possui nenhuma faixa de áudio."}

    if info["is_normalized"]:
        return {"should_run": False, "already_normalized": True, "norm_tag": info["norm_tag"], "orig_info": info}

    free_bytes = shutil.disk_usage(str(mkv_path.parent)).free
    needed_bytes = orig_size + (2 * 1024**3)
    if free_bytes < needed_bytes:
        return {
            "should_run": False,
            "already_normalized": False,
            "error": (
                f"Espaço livre insuficiente em {mkv_path.drive or mkv_path.parent}: "
                f"{free_bytes / (1024**3):.1f} GB livres, necessário pelo menos {needed_bytes / (1024**3):.1f} GB "
                f"para remux seguro deste arquivo ({orig_size / (1024**3):.1f} GB)."
            ),
        }

    try:
        temp_mkv = build_short_temp_path(mkv_path, "audio_norm", "_tmp.mkv")
    except OSError as e:
        return {"should_run": False, "already_normalized": False, "error": str(e)}
    return {
        "should_run": True,
        "already_normalized": False,
        "temp_mkv": temp_mkv,
        "orig_info": info,
        "orig_size": orig_size,
        "orig_atime": orig_stat.st_atime,
        "orig_mtime": orig_stat.st_mtime,
    }


def _validate_and_replace_mkv(
    mkv_path: Path,
    temp_mkv: Path,
    orig_size: int,
    orig_duration: float,
    orig_atime: float,
    orig_mtime: float,
    *,
    min_size_ratio: float,
    valid_audio_counts: tuple[int, ...],
    missing_error: str,
    size_error: Callable[[int, int], str],
    streams_error: Callable[[dict[str, Any]], str],
    duration_error: Callable[[float, float], str],
    locked_error: Callable[[OSError], str],
    generic_error_prefix: str,
    progress_callback: Callable[[str, float], None] | None = None,
) -> dict[str, Any]:
    """
    Valida existência, tamanho mínimo, streams e duração de temp_mkv, executa a troca
    segura via safe_replace_windows preservando temp_mkv em bloqueio do Windows,
    restaura timestamps via os.utime e limpa temp_mkv no finally em caso de falha.
    """
    replaced = False
    preserve_temp = False
    try:
        if not temp_mkv.exists():
            return {"success": False, "error": missing_error}

        if progress_callback:
            progress_callback("Validando integridade do MKV normalizado com ffprobe...", 0.94)

        new_size = temp_mkv.stat().st_size
        if new_size <= 0 or (orig_size > 0 and new_size < orig_size * min_size_ratio):
            return {"success": False, "error": size_error(new_size, orig_size)}

        new_info = inspect_mkv_audio_norm(temp_mkv)
        if new_info["video_streams"] < 1 or new_info["audio_streams"] not in valid_audio_counts:
            return {"success": False, "error": streams_error(new_info)}

        new_duration = float(new_info.get("duration") or 0.0)
        if orig_duration > 0:
            dur_tol = min(max(3.0, orig_duration * 0.01), max(0.5, orig_duration * 0.25))
            if new_duration <= 0 or abs(new_duration - orig_duration) > dur_tol:
                return {"success": False, "error": duration_error(new_duration, orig_duration)}

        if progress_callback:
            progress_callback("Substituindo arquivo original com segurança...", 0.98)

        try:
            safe_replace_windows(temp_mkv, mkv_path)
            replaced = True
        except OSError as replace_err:
            if is_windows_lock_error(replace_err) or isinstance(replace_err, PermissionError):
                preserve_temp = True
                return {
                    "success": False,
                    "resumable": True,
                    "locked": True,
                    "temp_mkv": str(temp_mkv),
                    "error": locked_error(replace_err),
                }
            raise

        try:
            os.utime(str(mkv_path), (orig_atime, orig_mtime))
        except Exception:
            pass

        return {"success": True, "new_size": new_size, "new_info": new_info}
    except Exception as e:
        return {"success": False, "error": f"{generic_error_prefix}: {e}"}
    finally:
        if not replaced and not preserve_temp and temp_mkv.exists():
            try:
                safe_unlink_windows(temp_mkv, missing_ok=True)
            except Exception:
                pass


def finalize_normalized_mkv(
    mkv_path: Path,
    temp_mkv: Path,
    orig_info: dict[str, Any] | None = None,
    orig_size: int | None = None,
    orig_atime: float | None = None,
    orig_mtime: float | None = None,
    t_start: float | None = None,
    progress_callback: Callable[[str, float], None] | None = None,
) -> dict[str, Any]:
    """
    Valida integralmente um MKV temporário normalizado com ffprobe (tamanho >= 90%,
    streams de vídeo/áudio e duração) e substitui o original atomicamente (os.replace)
    preservando o mtime original. Remove temp_mkv em caso de falha.
    """
    t0 = t_start if t_start is not None else time.time()
    missing_error = f"Arquivo temporário normalizado não encontrado: {temp_mkv.name}"
    if not temp_mkv.exists():
        return {"success": False, "error": missing_error}

    try:
        if orig_size is None or orig_atime is None or orig_mtime is None:
            st = mkv_path.stat()
            orig_size = st.st_size
            orig_atime = st.st_atime
            orig_mtime = st.st_mtime

        if orig_info is None:
            orig_info = inspect_mkv_audio_norm(mkv_path)
    except Exception as e:
        if temp_mkv.exists():
            try:
                safe_unlink_windows(temp_mkv, missing_ok=True)
            except Exception:
                pass
        return {"success": False, "error": f"Erro ao validar/substituir MKV normalizado: {e}"}

    orig_audio = orig_info["audio_streams"]
    total_dur = float(orig_info["duration"])
    expected_audio = orig_audio + (0 if orig_info.get("has_original_backup") else 1)

    res = _validate_and_replace_mkv(
        mkv_path=mkv_path,
        temp_mkv=temp_mkv,
        orig_size=orig_size,
        orig_duration=total_dur,
        orig_atime=orig_atime,
        orig_mtime=orig_mtime,
        min_size_ratio=0.90,
        valid_audio_counts=(orig_audio, expected_audio),
        missing_error=missing_error,
        size_error=lambda new_size, orig_sz: (
            f"Verificação de integridade falhou (arquivo resultante {new_size / (1024**3):.2f} GB "
            f"menor que 90% do original {orig_sz / (1024**3):.2f} GB). Original preservado!"
        ),
        streams_error=lambda new_info: (
            f"Contagem de streams divergiu após remux (vídeo={new_info['video_streams']}, "
            f"áudio={new_info['audio_streams']} vs esperado {expected_audio}). Original preservado!"
        ),
        duration_error=lambda new_dur, orig_dur: (
            f"Duração divergiu após remux ({new_dur:.1f}s vs {orig_dur:.1f}s). Original preservado!"
        ),
        locked_error=lambda replace_err: (
            f"Arquivo original está bloqueado ou em uso ({replace_err}). "
            f"A normalização validada foi preservada em {temp_mkv.name}. "
            "Feche players ou programas que estejam usando o vídeo e tente novamente "
            "para concluir a substituição sem reprocessar o áudio."
        ),
        generic_error_prefix="Erro ao validar/substituir MKV normalizado",
        progress_callback=progress_callback,
    )
    if not res["success"]:
        return res

    new_info = res["new_info"]
    elapsed = round(time.time() - t0, 1)
    final_size_gb = round(mkv_path.stat().st_size / (1024**3), 2)
    final_audio = new_info["audio_streams"]
    backup_note = " | Mix original preservado como faixa extra (backup)" if new_info.get("has_original_backup") else ""
    print(
        f"[AUDIO NORM] ✅ Concluído em {elapsed}s! {mkv_path.name} ({final_size_gb} GB) "
        f"| Vídeo 4K AV1 100% lossless | Faixa 1 YouTube Gold | Faixas 2-{orig_audio} preservadas{backup_note}.",
        flush=True,
    )
    return {
        "success": True,
        "skipped": False,
        "filename": mkv_path.name,
        "size_gb": final_size_gb,
        "mtime": orig_mtime,
        "duration": new_info["duration"],
        "audio_streams": final_audio,
        "has_original_backup": bool(new_info.get("has_original_backup")),
        "elapsed_sec": elapsed,
        "norm_tag": YOUTUBE_AUDIO_NORM_TAG,
    }


def normalize_mkv_audio_lossless(
    mkv_path: Path,
    progress_callback: Callable[[str, float], None] | None = None,
    force: bool = False,
    orig_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Normaliza a Faixa 1 (Mix Geral — utilizada pelo YouTube e players) no padrão
    YouTube Gold (-15.5 LUFS, True Peak -1.0 dBTP, Mic + Discord equilibrados),
    mantendo o vídeo 4K 60fps AV1 100% LOSSLESS (-c:v copy), preservando todas as
    faixas auxiliares (2..6) intactas (-c:a copy), capítulos e metadados.

    Executa validação integral com ffprobe antes de substituir o arquivo original
    atomicamente (os.replace) e preserva o mtime original.
    """
    if not mkv_path.exists():
        return {"success": False, "error": f"Arquivo MKV não encontrado: {mkv_path}"}

    if mkv_path.suffix.lower() != ".mkv":
        return {"success": False, "error": NON_MKV_AUDIO_MSG}

    # 1. Testar acesso de leitura (captura arquivos bloqueados/sem permissão antes do FFmpeg)
    try:
        with open(mkv_path, "rb") as tf:
            tf.read(16)
    except OSError as e:
        return {"success": False, "error": f"Sem permissão ou arquivo em uso/bloqueado: {e}"}

    try:
        orig_stat = mkv_path.stat()
        orig_size = orig_stat.st_size
        orig_atime = orig_stat.st_atime
        orig_mtime = orig_stat.st_mtime
        info = orig_info if orig_info is not None else inspect_mkv_audio_norm(mkv_path)
    except Exception as e:
        return {"success": False, "error": f"Falha ao inspecionar MKV com ffprobe: {e}"}

    if info["audio_streams"] == 0:
        return {"success": False, "error": "O vídeo não possui nenhuma faixa de áudio."}

    if info["is_normalized"] and not force:
        return {
            "success": True,
            "skipped": True,
            "already_normalized": True,
            "norm_tag": info["norm_tag"],
            "filename": mkv_path.name,
            "message": f"Áudio já normalizado ({info['norm_tag']}).",
        }

    try:
        temp_mkv = build_short_temp_path(mkv_path, "audio_norm", "_tmp.mkv")
        stderr_log = build_short_temp_path(mkv_path, "audio_norm_err", ".log")
    except OSError as e:
        return {"success": False, "error": str(e)}

    # Retomada sem reexecutar FFmpeg: se já existir temp_mkv validado de tentativa anterior bloqueada
    if temp_mkv.exists() and not force:
        print(
            f"[AUDIO NORM] Temporário pré-existente detectado ({temp_mkv.name}); tentando retomar substituição...",
            flush=True,
        )
        resume_res = finalize_normalized_mkv(
            mkv_path=mkv_path,
            temp_mkv=temp_mkv,
            orig_info=info,
            orig_size=orig_size,
            orig_atime=orig_atime,
            orig_mtime=orig_mtime,
            t_start=time.time(),
            progress_callback=progress_callback,
        )
        if resume_res.get("success"):
            resume_res["resumed"] = True
            return resume_res
        if resume_res.get("resumable"):
            return resume_res

    # 2. Verificar espaço livre em disco (exige tamanho do arquivo + 2 GB de margem)
    free_bytes = shutil.disk_usage(str(mkv_path.parent)).free
    needed_bytes = orig_size + (2 * 1024**3)
    if free_bytes < needed_bytes:
        return {
            "success": False,
            "error": (
                f"Espaço livre insuficiente em {mkv_path.drive or mkv_path.parent}: "
                f"{free_bytes / (1024**3):.1f} GB livres, necessário pelo menos {needed_bytes / (1024**3):.1f} GB "
                f"para remux seguro deste arquivo ({orig_size / (1024**3):.1f} GB)."
            ),
        }

    orig_audio = info["audio_streams"]
    total_dur = info["duration"]
    total_str = format_seconds_to_hhmmss(total_dur, mode="truncate")

    filter_complex = select_audio_norm_filter(orig_audio)
    mode_label = (
        f"Multi-faixa ({orig_audio} faixas: Mix Geral + Discord isolado)"
        if orig_audio >= 3
        else f"Faixa única ({orig_audio} faixa)"
    )

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(mkv_path),
        "-filter_complex",
        filter_complex,
        *build_youtube_gold_mkv_output_args(
            orig_audio,
            has_original_backup=bool(info.get("has_original_backup")),
        ),
        "-progress",
        "pipe:1",
        "-nostats",
        str(temp_mkv),
    ]

    print(
        f"[AUDIO NORM] Iniciando normalização YouTube Gold | {mkv_path.name} "
        f"({orig_size / (1024**3):.2f} GB | {total_str} | {mode_label})",
        flush=True,
    )
    if progress_callback:
        progress_callback(f"Normalizando áudio YouTube Gold [00:00:00 / {total_str}]...", 0.05)

    t0 = time.time()
    replaced = False
    preserve_temp = False
    try:
        last_cb = 0.0
        last_log = 0.0

        def _on_progress(curr_str: str, curr_sec: float, current_speed: str) -> None:
            nonlocal last_cb, last_log
            now_t = time.time()
            if total_dur > 0:
                pct = 0.05 + min(0.87, (curr_sec / total_dur) * 0.87)
                if progress_callback and (now_t - last_cb) >= 2.0:
                    last_cb = now_t
                    spd_txt = f" ({current_speed})" if current_speed else ""
                    progress_callback(
                        f"Normalizando Faixa 1 (Vídeo Lossless) [{curr_str} / {total_str}]{spd_txt}...", pct
                    )
                if (now_t - last_log) >= 12.0:
                    last_log = now_t
                    spd_txt = f" | Velocidade: {current_speed}" if current_speed else ""
                    print(
                        f"[AUDIO NORM] Progresso: {curr_str} / {total_str} "
                        f"({int(min(100, (curr_sec / total_dur) * 100))}%){spd_txt}",
                        flush=True,
                    )

        returncode, err_tail = run_ffmpeg_with_progress(cmd, stderr_log, on_progress=_on_progress)

        if returncode != 0 or not temp_mkv.exists():
            err_tail = err_tail or read_stderr_tail(stderr_log)
            return {"success": False, "error": f"FFmpeg falhou (código {returncode}): {err_tail[-400:]}"}

        # 3. Validação rigorosa de integridade e substituição atômica
        fin_res = finalize_normalized_mkv(
            mkv_path=mkv_path,
            temp_mkv=temp_mkv,
            orig_info=info,
            orig_size=orig_size,
            orig_atime=orig_atime,
            orig_mtime=orig_mtime,
            t_start=t0,
            progress_callback=progress_callback,
        )
        replaced = bool(fin_res.get("success"))
        preserve_temp = bool(fin_res.get("resumable"))
        return fin_res
    except Exception as e:
        return {"success": False, "error": f"Erro inesperado ao normalizar áudio: {e}"}
    finally:
        if not replaced and not preserve_temp and temp_mkv.exists():
            try:
                safe_unlink_windows(temp_mkv, missing_ok=True)
            except Exception:
                pass
        if stderr_log.exists():
            try:
                safe_unlink_windows(stderr_log, missing_ok=True)
            except Exception:
                pass


def _finalize_stripped_backup_mkv(
    mkv_path: Path,
    temp_mkv: Path,
    orig_audio: int,
    orig_size: int,
    orig_duration: float,
    orig_atime: float,
    orig_mtime: float,
    *,
    resumed: bool = False,
) -> dict[str, Any]:
    """Valida temp_mkv sem faixa de backup (tamanho, streams e duração) e substitui o original, preservando temp_mkv se bloqueado."""
    expected_audio = orig_audio - 1
    res = _validate_and_replace_mkv(
        mkv_path=mkv_path,
        temp_mkv=temp_mkv,
        orig_size=orig_size,
        orig_duration=orig_duration,
        orig_atime=orig_atime,
        orig_mtime=orig_mtime,
        min_size_ratio=0.70,
        valid_audio_counts=(expected_audio,),
        missing_error=f"Arquivo temporário sem backup não encontrado: {temp_mkv.name}",
        size_error=lambda new_size, orig_sz: (
            f"Verificação de integridade falhou ao remover backup (arquivo resultante "
            f"{new_size / (1024**2):.1f} MB menor que 70% do original {orig_sz / (1024**2):.1f} MB). "
            "Original preservado!"
        ),
        streams_error=lambda new_info: (
            f"Contagem de streams divergiu ao remover backup "
            f"(áudio={new_info['audio_streams']} vs esperado {expected_audio}). Original preservado!"
        ),
        duration_error=lambda new_dur, orig_dur: (
            f"Duração divergiu ao remover backup ({new_dur:.1f}s vs {orig_dur:.1f}s). Original preservado!"
        ),
        locked_error=lambda replace_err: (
            f"Arquivo original está bloqueado ou em uso ({replace_err}). "
            f"O arquivo validado sem faixa de backup foi preservado em {temp_mkv.name}. "
            "Feche players ou programas usando o vídeo e tente novamente para concluir a substituição."
        ),
        generic_error_prefix="Erro ao remover faixa de backup",
    )
    if not res["success"]:
        return res

    new_size = res["new_size"]
    new_info = res["new_info"]
    freed_mb = round(max(0, orig_size - new_size) / (1024**2), 1)
    result: dict[str, Any] = {
        "success": True,
        "skipped": False,
        "freed_mb": freed_mb,
        "audio_streams": new_info["audio_streams"],
        "filename": mkv_path.name,
        "message": f"Faixa de backup removida com sucesso (~{freed_mb:.1f} MB liberados).",
    }
    if resumed:
        result["resumed"] = True
    return result


def remove_original_mix_backup(mkv_path: Path) -> dict[str, Any]:
    """
    Remove a faixa extra de backup do mix original (BANIDO_ORIGINAL_MIX=1) via stream copy
    100% lossless (-c copy), liberando espaço sem re-renderizar vídeo nem áudio.
    """
    if not mkv_path.exists():
        return {"success": False, "error": f"Arquivo MKV não encontrado: {mkv_path}"}

    try:
        orig_stat = mkv_path.stat()
        orig_size = orig_stat.st_size
        orig_atime = orig_stat.st_atime
        orig_mtime = orig_stat.st_mtime
        info = inspect_mkv_audio_norm(mkv_path)
    except Exception as e:
        return {"success": False, "error": f"Falha ao inspecionar MKV com ffprobe: {e}"}

    backup_idx = info.get("original_backup_index")
    if backup_idx is None:
        return {
            "success": True,
            "skipped": True,
            "freed_mb": 0.0,
            "message": "Este vídeo não possui faixa extra de backup para remover.",
        }

    orig_audio = info["audio_streams"]
    orig_duration = float(info.get("duration") or 0.0)
    if orig_audio <= 1:
        return {"success": False, "error": "Não é possível remover a única faixa de áudio do vídeo."}

    try:
        temp_mkv = build_short_temp_path(mkv_path, "strip_backup", "_tmp.mkv")
    except OSError as e:
        return {"success": False, "error": str(e)}

    # Retomada sem reexecutar FFmpeg: se já existir temp_mkv validado de tentativa anterior bloqueada
    if temp_mkv.exists():
        resume_res = _finalize_stripped_backup_mkv(
            mkv_path=mkv_path,
            temp_mkv=temp_mkv,
            orig_audio=orig_audio,
            orig_size=orig_size,
            orig_duration=orig_duration,
            orig_atime=orig_atime,
            orig_mtime=orig_mtime,
            resumed=True,
        )
        if resume_res.get("success") or resume_res.get("resumable"):
            return resume_res

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(mkv_path),
        "-map",
        "0:v",
        "-map",
        "0:a",
        "-map",
        f"-0:a:{backup_idx}",
        "-map_metadata",
        "0",
        "-map_chapters",
        "0",
        "-c",
        "copy",
        str(temp_mkv),
    ]

    replaced = False
    strip_timeout = 600
    preserve_temp = False
    try:
        res = run_silent(cmd, capture_output=True, timeout=strip_timeout)
        if res.returncode != 0 or not temp_mkv.exists():
            err = (res.stderr or b"").decode("utf-8", errors="ignore")[-400:]
            raw_err = f"FFmpeg falhou ao remover backup: {err}"
            detail, info = friendly_errors.format_friendly_error(raw_err, fallback_code="falha_ffmpeg")
            print(f"[MEDIA] {raw_err}", flush=True)
            return {"success": False, "error": detail, "error_info": info}

        fin_res = _finalize_stripped_backup_mkv(
            mkv_path=mkv_path,
            temp_mkv=temp_mkv,
            orig_audio=orig_audio,
            orig_size=orig_size,
            orig_duration=orig_duration,
            orig_atime=orig_atime,
            orig_mtime=orig_mtime,
            resumed=False,
        )
        replaced = bool(fin_res.get("success"))
        preserve_temp = bool(fin_res.get("resumable"))
        return fin_res
    except subprocess.TimeoutExpired:
        return {
            "success": False,
            "error": f"FFmpeg excedeu o tempo limite ({strip_timeout}s) ao remover faixa de backup. Original preservado.",
        }
    except Exception as e:
        detail, info = friendly_errors.format_friendly_error(e, fallback_code="falha_ffmpeg")
        print(f"[MEDIA] Erro ao remover faixa de backup: {info['technical']}", flush=True)
        return {"success": False, "error": detail, "error_info": info}
    finally:
        if not replaced and not preserve_temp and temp_mkv.exists():
            try:
                safe_unlink_windows(temp_mkv, missing_ok=True)
            except Exception:
                pass
