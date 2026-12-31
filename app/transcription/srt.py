"""Exportação de legendas SRT, WebVTT e TXT."""

from pathlib import Path
import uuid

from app.win_fs import build_short_temp_path, safe_replace_windows, safe_unlink_windows


def _format_timecode(seconds: float, ms_sep: str) -> str:
    safe_seconds = max(0.0, float(seconds))
    hrs = int(safe_seconds // 3600)
    mins = int((safe_seconds % 3600) // 60)
    secs = int(safe_seconds % 60)
    msecs = int(round((safe_seconds - int(safe_seconds)) * 1000))
    if msecs >= 1000:
        msecs = 999
    return f"{hrs:02d}:{mins:02d}:{secs:02d}{ms_sep}{msecs:03d}"


def seconds_to_srt_time(seconds: float) -> str:
    return _format_timecode(seconds, ",")


def seconds_to_vtt_time(seconds: float) -> str:
    return _format_timecode(seconds, ".")


def _segment_speaker_label(seg: dict) -> str:
    speaker = seg.get("speaker", "Amigo")
    speaker_str = str(speaker or "Amigo")
    speaker_norm = speaker_str.strip().lower()
    is_multi = bool(seg.get("multi_speaker")) or speaker_norm in ("vários", "varios")
    if is_multi:
        return "Vários"
    if seg.get("overlap"):
        return f"{speaker_str} | sobreposta"
    return speaker_str


def format_srt_content(segments: list[dict], include_speakers: bool = True) -> str:
    lines: list[str] = []
    for idx, seg in enumerate(segments, 1):
        start_str = seconds_to_srt_time(float(seg.get("start", 0.0)))
        end_str = seconds_to_srt_time(float(seg.get("end", seg.get("start", 0.0))))
        text = str(seg.get("text", "")).strip()
        if include_speakers:
            label = _segment_speaker_label(seg)
            body = f"[{label}]: {text}"
        else:
            body = text
        lines.append(f"{idx}\n{start_str} --> {end_str}\n{body}\n\n")
    return "".join(lines)


def format_vtt_content(segments: list[dict], include_speakers: bool = True) -> str:
    lines: list[str] = ["WEBVTT\n\n"]
    for seg in segments:
        start_str = seconds_to_vtt_time(float(seg.get("start", 0.0)))
        end_str = seconds_to_vtt_time(float(seg.get("end", seg.get("start", 0.0))))
        text = str(seg.get("text", "")).strip()
        if include_speakers:
            label = _segment_speaker_label(seg)
            body = f"[{label}]: {text}"
        else:
            body = text
        lines.append(f"{start_str} --> {end_str}\n{body}\n\n")
    return "".join(lines)


def format_txt_content(
    segments: list[dict],
    include_speakers: bool = True,
    include_timestamps: bool = True,
) -> str:
    lines: list[str] = []
    for seg in segments:
        parts: list[str] = []
        if include_timestamps:
            start_sec = max(0, int(float(seg.get("start", 0.0))))
            hrs = start_sec // 3600
            mins = (start_sec % 3600) // 60
            secs = start_sec % 60
            parts.append(f"[{hrs:02d}:{mins:02d}:{secs:02d}]")
        if include_speakers:
            label = _segment_speaker_label(seg)
            parts.append(f"[{label}]:")
        text = str(seg.get("text", "")).strip()
        if parts:
            lines.append(f"{' '.join(parts)} {text}\n")
        else:
            lines.append(f"{text}\n")
    return "".join(lines)


def export_srt_file(segments: list[dict], srt_path: Path):
    srt_path = Path(srt_path)
    content = format_srt_content(segments)
    expected_size = len(content.encode("utf-8"))
    srt_path.parent.mkdir(parents=True, exist_ok=True)
    uid = uuid.uuid4().hex[:8]
    tmp_path = build_short_temp_path(
        srt_path,
        uid[:4],
        ".tmp",
        legacy_name=f".{srt_path.name}.{uid}.tmp",
    )
    try:
        with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)
            f.flush()
        actual_size = tmp_path.stat().st_size if tmp_path.exists() else -1
        if actual_size != expected_size or (segments and actual_size <= 0):
            raise OSError(f"Arquivo temporário de legenda vazio ou truncado: {tmp_path}")
        safe_replace_windows(tmp_path, srt_path)
    except Exception:
        safe_unlink_windows(tmp_path, missing_ok=True)
        raise
    print(f"[SRT] Legenda exportada com sucesso ({len(segments)} falas): {srt_path}", flush=True)
