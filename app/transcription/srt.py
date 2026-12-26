"""Exportação de legendas SRT."""

from pathlib import Path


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
    content = format_srt_content(segments)
    with open(srt_path, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"[SRT] Legenda exportada com sucesso ({len(segments)} falas): {srt_path}", flush=True)
