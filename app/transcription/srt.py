"""Exportação de legendas SRT."""

from pathlib import Path
import uuid

from app.win_fs import safe_replace_windows, safe_unlink_windows


def seconds_to_srt_time(seconds: float) -> str:
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    msecs = int(round((seconds - int(seconds)) * 1000))
    if msecs >= 1000:
        msecs = 999
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{msecs:03d}"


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


def format_srt_content(segments: list[dict]) -> str:
    lines: list[str] = []
    for idx, seg in enumerate(segments, 1):
        start_str = seconds_to_srt_time(float(seg.get("start", 0.0)))
        end_str = seconds_to_srt_time(float(seg.get("end", seg.get("start", 0.0))))
        label = _segment_speaker_label(seg)
        text = str(seg.get("text", "")).strip()
        lines.append(f"{idx}\n{start_str} --> {end_str}\n[{label}]: {text}\n\n")
    return "".join(lines)


def format_txt_content(segments: list[dict]) -> str:
    lines: list[str] = []
    for seg in segments:
        start_sec = max(0, int(float(seg.get("start", 0.0))))
        hrs = start_sec // 3600
        mins = (start_sec % 3600) // 60
        secs = start_sec % 60
        ts = f"{hrs:02d}:{mins:02d}:{secs:02d}"
        label = _segment_speaker_label(seg)
        text = str(seg.get("text", "")).strip()
        lines.append(f"[{ts}] [{label}]: {text}\n")
    return "".join(lines)


def export_srt_file(segments: list[dict], srt_path: Path):
    srt_path = Path(srt_path)
    content = format_srt_content(segments)
    expected_size = len(content.encode("utf-8"))
    srt_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = srt_path.with_name(f".{srt_path.name}.{uuid.uuid4().hex[:8]}.tmp")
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
