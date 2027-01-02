"""Exportação unificada de linhas do tempo e marcadores para NLE em Python puro.

Converte capítulos e melhores momentos validados de IA (ou ajustados pelo usuário)
em arquivos compatíveis com DaVinci Resolve e Adobe Premiere Pro:
- CMX 3600 EDL (.edl)
- FCPXML 1.10 (.fcpxml)
- Premiere XMEML (.xml)
- CSV de marcadores do DaVinci Resolve (.csv)
"""

from __future__ import annotations

import csv
import io
import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from xml.dom import minidom

from app.timecode import parse_timestamp_to_seconds

NleFormat = Literal["edl", "fcpxml", "xmeml", "csv"]
NleScope = Literal["selected", "highlights", "chapters", "both"]

FORMAT_SPECS: dict[str, tuple[str, str]] = {
    "edl": ("edl", "text/plain; charset=utf-8"),
    "fcpxml": ("fcpxml", "application/xml; charset=utf-8"),
    "xmeml": ("xml", "application/xml; charset=utf-8"),
    "csv": ("csv", "text/csv; charset=utf-8"),
}

# Padrão NLE para início de linha do tempo em EDL e marcadores do Resolve (01:00:00:00).
TIMELINE_START_SEC = 3600.0

# Caracteres de controle proibidos em XML 1.0 (exceto TAB, LF, CR).
_XML_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


@dataclass(frozen=True)
class FrameRateSpec:
    """Especificação normalizada de taxa de quadros para timecode e bases XML."""

    fps: float
    timebase: int
    frame_num: int
    frame_den: int
    ntsc: bool
    drop_frame: bool


@dataclass(frozen=True)
class NleSegment:
    """Intervalo normalizado de melhor momento (corte na linha do tempo)."""

    start_sec: float
    end_sec: float
    title: str
    note: str = ""


@dataclass(frozen=True)
class NleMarker:
    """Marcador pontual ou de intervalo (capítulo ou melhor momento)."""

    start_sec: float
    duration_sec: float
    title: str
    note: str = ""
    color: str = "Blue"


def sanitize_xml_text(value: Any) -> str:
    """Remove caracteres de controle inválidos em XML 1.0 preservando texto UTF-8."""
    text = str(value if value is not None else "")
    return _XML_CONTROL_RE.sub("", text).strip()


def sanitize_edl_text(value: Any, max_len: int = 120) -> str:
    """Limpa texto para linhas CMX 3600 EDL (linha única, sem pipe quebrando tags Resolve)."""
    text = sanitize_xml_text(value)
    text = re.sub(r"[\r\n\t]+", " ", text)
    text = text.replace("|", "-")
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_len]


def sanitize_csv_cell(value: Any) -> str:
    """Sanitiza célula CSV contra injeção de fórmula em planilhas (Excel/Calc/Sheets)."""
    text = sanitize_xml_text(value)
    text = re.sub(r"[\r\n]+", " ", text)
    if text and text[0] in _CSV_FORMULA_PREFIXES:
        return f"'{text}"
    return text


def normalize_frame_rate(fps: float | None) -> FrameRateSpec:
    """Mapeia um FPS sondado (ou None) para a especificação padrão mais próxima."""
    try:
        val = float(fps) if fps is not None else 30.0
    except (TypeError, ValueError):
        val = 30.0
    if not math.isfinite(val) or val <= 0.0:
        val = 30.0

    # Taxas NTSC / broadcast padrão com tolerância de arredondamento do ffprobe.
    if abs(val - 23.976) < 0.02:
        return FrameRateSpec(
            fps=24000 / 1001, timebase=24, frame_num=1001, frame_den=24000, ntsc=True, drop_frame=False
        )
    if abs(val - 24.0) < 0.02:
        return FrameRateSpec(fps=24.0, timebase=24, frame_num=1, frame_den=24, ntsc=False, drop_frame=False)
    if abs(val - 25.0) < 0.02:
        return FrameRateSpec(fps=25.0, timebase=25, frame_num=1, frame_den=25, ntsc=False, drop_frame=False)
    if abs(val - 29.97) < 0.02:
        return FrameRateSpec(fps=30000 / 1001, timebase=30, frame_num=1001, frame_den=30000, ntsc=True, drop_frame=True)
    if abs(val - 30.0) < 0.02:
        return FrameRateSpec(fps=30.0, timebase=30, frame_num=1, frame_den=30, ntsc=False, drop_frame=False)
    if abs(val - 50.0) < 0.02:
        return FrameRateSpec(fps=50.0, timebase=50, frame_num=1, frame_den=50, ntsc=False, drop_frame=False)
    if abs(val - 59.94) < 0.03:
        return FrameRateSpec(fps=60000 / 1001, timebase=60, frame_num=1001, frame_den=60000, ntsc=True, drop_frame=True)
    if abs(val - 60.0) < 0.03:
        return FrameRateSpec(fps=60.0, timebase=60, frame_num=1, frame_den=60, ntsc=False, drop_frame=False)

    tb = max(1, int(round(val)))
    if abs(val - tb) < 0.02:
        return FrameRateSpec(fps=float(tb), timebase=tb, frame_num=1, frame_den=tb, ntsc=False, drop_frame=False)
    return FrameRateSpec(
        fps=val,
        timebase=tb,
        frame_num=1000,
        frame_den=max(1000, int(round(val * 1000))),
        ntsc=False,
        drop_frame=False,
    )


def seconds_to_frames(seconds: float, rate: FrameRateSpec) -> int:
    """Converte segundos em número inteiro de quadros (piso zero)."""
    if not math.isfinite(seconds) or seconds <= 0.0:
        return 0
    return max(0, int(round(seconds * rate.fps)))


def frames_to_timecode(total_frames: int, rate: FrameRateSpec) -> str:
    """Converte contagem de quadros em timecode SMPTE (HH:MM:SS:FF ou HH:MM:SS;FF)."""
    frames = max(0, int(total_frames))
    tb = rate.timebase

    if rate.drop_frame and tb in (30, 60):
        drop_frames = 2 if tb == 30 else 4
        frames_per_10min = tb * 60 * 10 - drop_frames * 9
        frames_per_min = tb * 60 - drop_frames

        d = frames // frames_per_10min
        m = frames % frames_per_10min
        if m >= drop_frames:
            adjusted = frames + drop_frames * 9 * d + drop_frames * ((m - drop_frames) // frames_per_min)
        else:
            adjusted = frames + drop_frames * 9 * d

        ff = adjusted % tb
        total_sec = adjusted // tb
        ss = total_sec % 60
        total_min = total_sec // 60
        mm = total_min % 60
        hh = total_min // 60
        return f"{hh:02d}:{mm:02d}:{ss:02d};{ff:02d}"

    ff = frames % tb
    total_sec = frames // tb
    ss = total_sec % 60
    total_min = total_sec // 60
    mm = total_min % 60
    hh = total_min // 60
    return f"{hh:02d}:{mm:02d}:{ss:02d}:{ff:02d}"


def seconds_to_timecode(seconds: float, fps: float | FrameRateSpec = 30.0) -> str:
    """Formata segundos em timecode SMPTE compatível com a taxa de quadros informada."""
    rate = fps if isinstance(fps, FrameRateSpec) else normalize_frame_rate(fps)
    return frames_to_timecode(seconds_to_frames(seconds, rate), rate)


def _fcpxml_time(frames: int, rate: FrameRateSpec) -> str:
    """Formata tempo racional exato de FCPXML (múltiplo de frameDuration)."""
    f = max(0, int(frames))
    if f == 0:
        return "0s"
    num = f * rate.frame_num
    den = rate.frame_den
    g = math.gcd(num, den)
    num //= g
    den //= g
    if den == 1:
        return f"{num}s"
    return f"{num}/{den}s"


def _file_uri(media_path: Path) -> str:
    try:
        return media_path.resolve().as_uri()
    except (OSError, ValueError):
        raw = str(media_path).replace("\\", "/")
        if not raw.startswith("/"):
            raw = "/" + raw
        return f"file://{raw}"


def normalize_chapters(chapters: list[dict[str, Any]] | None) -> list[NleMarker]:
    """Normaliza lista de capítulos da IA (ou overrides) em marcadores ordenados."""
    out: list[NleMarker] = []
    for item in chapters or []:
        if not isinstance(item, dict):
            continue
        raw_ts = item.get("timestamp") if item.get("timestamp") is not None else item.get("time")
        sec = parse_timestamp_to_seconds(raw_ts)
        if sec is None or sec < 0.0:
            continue
        title = sanitize_xml_text(item.get("title") or item.get("name") or "Capítulo") or "Capítulo"
        note = sanitize_xml_text(item.get("note") or item.get("description") or "")
        out.append(NleMarker(start_sec=sec, duration_sec=0.0, title=title, note=note, color="Blue"))
    out.sort(key=lambda m: m.start_sec)
    return out


def normalize_highlights(highlights: list[dict[str, Any]] | None) -> list[NleSegment]:
    """Normaliza lista de melhores momentos (da IA ou ajustados na UI) em segmentos válidos."""
    out: list[NleSegment] = []
    for item in highlights or []:
        if not isinstance(item, dict):
            continue
        raw_start = (
            item.get("start_sec")
            if item.get("start_sec") is not None
            else (item.get("start") if item.get("start") is not None else item.get("start_time"))
        )
        raw_end = (
            item.get("end_sec")
            if item.get("end_sec") is not None
            else (item.get("end") if item.get("end") is not None else item.get("end_time"))
        )
        start_sec = parse_timestamp_to_seconds(raw_start)
        end_sec = parse_timestamp_to_seconds(raw_end)
        if start_sec is None or end_sec is None or start_sec < 0.0 or end_sec <= start_sec:
            continue
        title = (
            sanitize_xml_text(item.get("title") or item.get("suggested_title") or item.get("name") or "Melhor momento")
            or "Melhor momento"
        )
        note = sanitize_xml_text(item.get("note") or item.get("reason") or item.get("suggestion") or "")
        out.append(NleSegment(start_sec=start_sec, end_sec=end_sec, title=title, note=note))
    out.sort(key=lambda s: (s.start_sec, s.end_sec))
    return out


def _effective_duration_sec(
    media_duration: float,
    segments: list[NleSegment],
    markers: list[NleMarker],
) -> float:
    max_sec = max(0.0, float(media_duration or 0.0))
    for seg in segments:
        max_sec = max(max_sec, seg.end_sec)
    for mk in markers:
        max_sec = max(max_sec, mk.start_sec + max(mk.duration_sec, 1.0))
    return max(max_sec, 1.0)


def _format_xml_document(root: ET.Element, doctype: str) -> str:
    raw = ET.tostring(root, encoding="unicode")
    parsed = minidom.parseString(raw)
    pretty = parsed.toprettyxml(indent="  ", encoding=None)
    lines = [line for line in pretty.splitlines() if line.strip()]
    if lines and lines[0].startswith("<?xml"):
        lines[0] = '<?xml version="1.0" encoding="UTF-8"?>'
    else:
        lines.insert(0, '<?xml version="1.0" encoding="UTF-8"?>')
    lines.insert(1, doctype)
    return "\n".join(lines) + "\n"


def _resolve_color_for_marker(marker: NleMarker) -> str:
    color = sanitize_edl_text(marker.color, max_len=24) or "Blue"
    return color


def build_cmx3600_edl(
    *,
    title: str,
    media_path: Path,
    fps: float,
    scope: NleScope,
    segments: list[NleSegment],
    markers: list[NleMarker],
) -> tuple[str, int]:
    """Gera CMX 3600 EDL para cortes sequenciais ou marcadores de linha do tempo."""
    rate = normalize_frame_rate(fps)
    fcm = "DROP FRAME" if rate.drop_frame else "NON-DROP FRAME"
    edl_title = sanitize_edl_text(title or media_path.stem, max_len=70) or "TIMELINE"
    clip_name = sanitize_edl_text(media_path.name, max_len=120)

    lines: list[str] = [
        f"TITLE: {edl_title}",
        f"FCM: {fcm}",
        "",
    ]

    event_num = 0
    if scope in ("selected", "highlights"):
        rec_cursor_frames = seconds_to_frames(TIMELINE_START_SEC, rate)
        for seg in segments:
            event_num += 1
            src_in_f = seconds_to_frames(seg.start_sec, rate)
            src_out_f = max(src_in_f + 1, seconds_to_frames(seg.end_sec, rate))
            dur_f = src_out_f - src_in_f
            rec_in_f = rec_cursor_frames
            rec_out_f = rec_cursor_frames + dur_f
            rec_cursor_frames = rec_out_f

            src_in = frames_to_timecode(src_in_f, rate)
            src_out = frames_to_timecode(src_out_f, rate)
            rec_in = frames_to_timecode(rec_in_f, rate)
            rec_out = frames_to_timecode(rec_out_f, rate)
            label = sanitize_edl_text(seg.title)
            lines.append(f"{event_num:03d}  AX       V     C        {src_in} {src_out} {rec_in} {rec_out}")
            lines.append(f"* FROM CLIP NAME: {clip_name}")
            if seg.note:
                lines.append(f"* COMMENT: {sanitize_edl_text(seg.note)}")
            lines.append(f" |C:ResolveColorGreen |M:{label} |D:1")
            lines.append("")
    else:
        combined: list[NleMarker] = []
        if scope in ("chapters", "both"):
            combined.extend(markers)
        if scope == "both":
            for seg in segments:
                combined.append(
                    NleMarker(
                        start_sec=seg.start_sec,
                        duration_sec=max(0.0, seg.end_sec - seg.start_sec),
                        title=seg.title,
                        note=seg.note,
                        color="Green",
                    )
                )
        combined.sort(key=lambda m: m.start_sec)
        base_rec_frames = seconds_to_frames(TIMELINE_START_SEC, rate)
        for mk in combined:
            event_num += 1
            src_in_f = seconds_to_frames(mk.start_sec, rate)
            dur_f = max(1, seconds_to_frames(mk.duration_sec, rate)) if mk.duration_sec > 0.0 else 1
            src_out_f = src_in_f + dur_f
            rec_in_f = base_rec_frames + src_in_f
            rec_out_f = rec_in_f + dur_f

            src_in = frames_to_timecode(src_in_f, rate)
            src_out = frames_to_timecode(src_out_f, rate)
            rec_in = frames_to_timecode(rec_in_f, rate)
            rec_out = frames_to_timecode(rec_out_f, rate)
            label = sanitize_edl_text(mk.title)
            color = _resolve_color_for_marker(mk)
            lines.append(f"{event_num:03d}  AX       V     C        {src_in} {src_out} {rec_in} {rec_out}")
            lines.append(f"* FROM CLIP NAME: {clip_name}")
            if mk.note:
                lines.append(f"* COMMENT: {sanitize_edl_text(mk.note)}")
            lines.append(f" |C:ResolveColor{color} |M:{label} |D:{dur_f}")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n", event_num


def build_fcpxml(
    *,
    title: str,
    media_path: Path,
    probe_info: dict[str, Any],
    scope: NleScope,
    segments: list[NleSegment],
    markers: list[NleMarker],
) -> tuple[str, int]:
    """Gera FCPXML 1.10 compatível com DaVinci Resolve e Final Cut Pro."""
    rate = normalize_frame_rate(probe_info.get("fps"))
    width = max(1, int(probe_info.get("width") or 1920))
    height = max(1, int(probe_info.get("height") or 1080))
    audio_tracks = max(0, int(probe_info.get("audio_tracks") or 0))
    audio_channels = max(1, int(probe_info.get("audio_channels") or 2))
    audio_rate = max(8000, int(probe_info.get("audio_sample_rate") or 48000))
    total_dur_sec = _effective_duration_sec(float(probe_info.get("duration") or 0.0), segments, markers)
    asset_frames = max(1, seconds_to_frames(total_dur_sec, rate))

    proj_name = sanitize_xml_text(title or media_path.stem) or "Banido Studio Timeline"
    clip_name = sanitize_xml_text(media_path.name) or "recording.mkv"
    tc_format = "DF" if rate.drop_frame else "NDF"

    root = ET.Element("fcpxml", {"version": "1.10"})
    resources = ET.SubElement(root, "resources")
    ET.SubElement(
        resources,
        "format",
        {
            "id": "r1",
            "name": f"FFVideoFormat{height}p{rate.timebase}",
            "frameDuration": f"{rate.frame_num}/{rate.frame_den}s",
            "width": str(width),
            "height": str(height),
        },
    )

    asset_attrs: dict[str, str] = {
        "id": "r2",
        "name": clip_name,
        "start": "0s",
        "duration": _fcpxml_time(asset_frames, rate),
        "hasVideo": "1",
        "format": "r1",
    }
    if audio_tracks > 0:
        asset_attrs["hasAudio"] = "1"
        asset_attrs["audioSources"] = str(audio_tracks)
        asset_attrs["audioChannels"] = str(audio_channels)
        asset_attrs["audioRate"] = str(audio_rate)
    asset = ET.SubElement(resources, "asset", asset_attrs)
    ET.SubElement(asset, "media-rep", {"kind": "original-media", "src": _file_uri(media_path)})

    library = ET.SubElement(root, "library")
    event = ET.SubElement(library, "event", {"name": "Banido Studio"})
    project = ET.SubElement(event, "project", {"name": proj_name})

    sequence = ET.SubElement(
        project,
        "sequence",
        {
            "format": "r1",
            "duration": _fcpxml_time(asset_frames, rate),
            "tcStart": "0s",
            "tcFormat": tc_format,
        },
    )
    spine = ET.SubElement(sequence, "spine")

    count = 0
    if scope in ("selected", "highlights"):
        offset_frames = 0
        for seg in segments:
            start_f = seconds_to_frames(seg.start_sec, rate)
            end_f = max(start_f + 1, seconds_to_frames(seg.end_sec, rate))
            dur_f = end_f - start_f
            clip_el = ET.SubElement(
                spine,
                "asset-clip",
                {
                    "ref": "r2",
                    "offset": _fcpxml_time(offset_frames, rate),
                    "name": sanitize_xml_text(seg.title) or clip_name,
                    "start": _fcpxml_time(start_f, rate),
                    "duration": _fcpxml_time(dur_f, rate),
                    "tcFormat": tc_format,
                },
            )
            if seg.note:
                ET.SubElement(
                    clip_el,
                    "marker",
                    {
                        "start": _fcpxml_time(start_f, rate),
                        "duration": _fcpxml_time(1, rate),
                        "value": sanitize_xml_text(seg.title),
                        "note": sanitize_xml_text(seg.note),
                    },
                )
            offset_frames += dur_f
            count += 1
        sequence.set("duration", _fcpxml_time(max(1, offset_frames), rate))
    else:
        base_clip = ET.SubElement(
            spine,
            "asset-clip",
            {
                "ref": "r2",
                "offset": "0s",
                "name": clip_name,
                "start": "0s",
                "duration": _fcpxml_time(asset_frames, rate),
                "tcFormat": tc_format,
            },
        )
        combined: list[NleMarker] = []
        if scope in ("chapters", "both"):
            combined.extend(markers)
        if scope == "both":
            for seg in segments:
                combined.append(
                    NleMarker(
                        start_sec=seg.start_sec,
                        duration_sec=max(0.0, seg.end_sec - seg.start_sec),
                        title=seg.title,
                        note=seg.note,
                        color="Green",
                    )
                )
        combined.sort(key=lambda m: m.start_sec)
        for mk in combined:
            start_f = seconds_to_frames(mk.start_sec, rate)
            dur_f = max(1, seconds_to_frames(mk.duration_sec, rate)) if mk.duration_sec > 0.0 else 1
            attrs = {
                "start": _fcpxml_time(start_f, rate),
                "duration": _fcpxml_time(dur_f, rate),
                "value": sanitize_xml_text(mk.title) or "Marcador",
            }
            if mk.note:
                attrs["note"] = sanitize_xml_text(mk.note)
            ET.SubElement(base_clip, "marker", attrs)
            count += 1

    return _format_xml_document(root, "<!DOCTYPE fcpxml>"), count


def _append_xmeml_rate(parent: ET.Element, rate: FrameRateSpec) -> None:
    rate_el = ET.SubElement(parent, "rate")
    ET.SubElement(rate_el, "timebase").text = str(rate.timebase)
    ET.SubElement(rate_el, "ntsc").text = "TRUE" if rate.ntsc else "FALSE"


def build_premiere_xmeml(
    *,
    title: str,
    media_path: Path,
    probe_info: dict[str, Any],
    scope: NleScope,
    segments: list[NleSegment],
    markers: list[NleMarker],
) -> tuple[str, int]:
    """Gera XML XMEML v4 compatível com Adobe Premiere Pro e DaVinci Resolve."""
    rate = normalize_frame_rate(probe_info.get("fps"))
    width = max(1, int(probe_info.get("width") or 1920))
    height = max(1, int(probe_info.get("height") or 1080))
    audio_tracks = max(0, int(probe_info.get("audio_tracks") or 0))
    audio_channels = max(1, int(probe_info.get("audio_channels") or 2))
    audio_rate = max(8000, int(probe_info.get("audio_sample_rate") or 48000))
    total_dur_sec = _effective_duration_sec(float(probe_info.get("duration") or 0.0), segments, markers)
    source_frames = max(1, seconds_to_frames(total_dur_sec, rate))

    seq_name = sanitize_xml_text(title or media_path.stem) or "Banido Studio Timeline"
    clip_name = sanitize_xml_text(media_path.name) or "recording.mkv"
    path_uri = _file_uri(media_path)

    root = ET.Element("xmeml", {"version": "4"})
    sequence = ET.SubElement(root, "sequence")
    ET.SubElement(sequence, "name").text = seq_name
    dur_el = ET.SubElement(sequence, "duration")
    _append_xmeml_rate(sequence, rate)

    tc_el = ET.SubElement(sequence, "timecode")
    _append_xmeml_rate(tc_el, rate)
    ET.SubElement(tc_el, "string").text = frames_to_timecode(0, rate)
    ET.SubElement(tc_el, "frame").text = "0"
    ET.SubElement(tc_el, "displayformat").text = "DF" if rate.drop_frame else "NDF"

    media_el = ET.SubElement(sequence, "media")
    video_el = ET.SubElement(media_el, "video")
    fmt_el = ET.SubElement(video_el, "format")
    sc_el = ET.SubElement(fmt_el, "samplecharacteristics")
    _append_xmeml_rate(sc_el, rate)
    ET.SubElement(sc_el, "width").text = str(width)
    ET.SubElement(sc_el, "height").text = str(height)
    track_el = ET.SubElement(video_el, "track")

    file_defined = False

    def _attach_file(clipitem: ET.Element) -> None:
        nonlocal file_defined
        if not file_defined:
            file_el = ET.SubElement(clipitem, "file", {"id": "file-1"})
            ET.SubElement(file_el, "name").text = clip_name
            ET.SubElement(file_el, "pathurl").text = path_uri
            _append_xmeml_rate(file_el, rate)
            ET.SubElement(file_el, "duration").text = str(source_frames)
            fmedia = ET.SubElement(file_el, "media")
            fvid = ET.SubElement(fmedia, "video")
            fsc = ET.SubElement(fvid, "samplecharacteristics")
            ET.SubElement(fsc, "width").text = str(width)
            ET.SubElement(fsc, "height").text = str(height)
            if audio_tracks > 0:
                faud = ET.SubElement(fmedia, "audio")
                fasc = ET.SubElement(faud, "samplecharacteristics")
                ET.SubElement(fasc, "samplerate").text = str(audio_rate)
                ET.SubElement(faud, "channelcount").text = str(audio_channels)
            file_defined = True
        else:
            ET.SubElement(clipitem, "file", {"id": "file-1"})

    count = 0
    if scope in ("selected", "highlights"):
        cursor = 0
        for idx, seg in enumerate(segments, start=1):
            in_f = seconds_to_frames(seg.start_sec, rate)
            out_f = max(in_f + 1, seconds_to_frames(seg.end_sec, rate))
            seg_len = out_f - in_f
            clipitem = ET.SubElement(track_el, "clipitem", {"id": f"clipitem-{idx}"})
            ET.SubElement(clipitem, "name").text = sanitize_xml_text(seg.title) or clip_name
            ET.SubElement(clipitem, "duration").text = str(source_frames)
            _append_xmeml_rate(clipitem, rate)
            ET.SubElement(clipitem, "start").text = str(cursor)
            ET.SubElement(clipitem, "end").text = str(cursor + seg_len)
            ET.SubElement(clipitem, "in").text = str(in_f)
            ET.SubElement(clipitem, "out").text = str(out_f)
            _attach_file(clipitem)
            cursor += seg_len
            count += 1
        dur_el.text = str(max(1, cursor))
    else:
        clipitem = ET.SubElement(track_el, "clipitem", {"id": "clipitem-1"})
        ET.SubElement(clipitem, "name").text = clip_name
        ET.SubElement(clipitem, "duration").text = str(source_frames)
        _append_xmeml_rate(clipitem, rate)
        ET.SubElement(clipitem, "start").text = "0"
        ET.SubElement(clipitem, "end").text = str(source_frames)
        ET.SubElement(clipitem, "in").text = "0"
        ET.SubElement(clipitem, "out").text = str(source_frames)
        _attach_file(clipitem)
        dur_el.text = str(source_frames)

        combined: list[NleMarker] = []
        if scope in ("chapters", "both"):
            combined.extend(markers)
        if scope == "both":
            for seg in segments:
                combined.append(
                    NleMarker(
                        start_sec=seg.start_sec,
                        duration_sec=max(0.0, seg.end_sec - seg.start_sec),
                        title=seg.title,
                        note=seg.note,
                        color="Green",
                    )
                )
        combined.sort(key=lambda m: m.start_sec)
        for mk in combined:
            in_f = seconds_to_frames(mk.start_sec, rate)
            out_f = in_f + seconds_to_frames(mk.duration_sec, rate) if mk.duration_sec > 0.0 else -1
            m_el = ET.SubElement(sequence, "marker")
            ET.SubElement(m_el, "name").text = sanitize_xml_text(mk.title) or "Marcador"
            ET.SubElement(m_el, "comment").text = sanitize_xml_text(mk.note)
            ET.SubElement(m_el, "in").text = str(in_f)
            ET.SubElement(m_el, "out").text = str(out_f)
            count += 1

    return _format_xml_document(root, "<!DOCTYPE xmeml>"), count


def build_resolve_markers_csv(
    *,
    fps: float,
    scope: NleScope,
    segments: list[NleSegment],
    markers: list[NleMarker],
) -> tuple[str, int]:
    """Gera CSV de marcadores compatível com o Edit Index / Timeline Markers do DaVinci Resolve."""
    rate = normalize_frame_rate(fps)
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["#", "Record In", "Record Out", "Duration", "Color", "Name", "Notes"])

    entries: list[NleMarker] = []
    if scope in ("selected", "highlights"):
        for seg in segments:
            entries.append(
                NleMarker(
                    start_sec=seg.start_sec,
                    duration_sec=max(0.0, seg.end_sec - seg.start_sec),
                    title=seg.title,
                    note=seg.note,
                    color="Green",
                )
            )
    else:
        if scope in ("chapters", "both"):
            entries.extend(markers)
        if scope == "both":
            for seg in segments:
                entries.append(
                    NleMarker(
                        start_sec=seg.start_sec,
                        duration_sec=max(0.0, seg.end_sec - seg.start_sec),
                        title=seg.title,
                        note=seg.note,
                        color="Green",
                    )
                )
    entries.sort(key=lambda m: m.start_sec)

    base_frames = seconds_to_frames(TIMELINE_START_SEC, rate)
    for idx, entry in enumerate(entries, start=1):
        in_f = base_frames + seconds_to_frames(entry.start_sec, rate)
        dur_f = max(1, seconds_to_frames(entry.duration_sec, rate)) if entry.duration_sec > 0.0 else 1
        out_f = in_f + dur_f
        writer.writerow(
            [
                str(idx),
                frames_to_timecode(in_f, rate),
                frames_to_timecode(out_f, rate),
                frames_to_timecode(dur_f, rate),
                sanitize_csv_cell(entry.color or "Blue"),
                sanitize_csv_cell(entry.title or "Marcador"),
                sanitize_csv_cell(entry.note),
            ]
        )

    return buf.getvalue(), len(entries)


def generate_nle_export(
    *,
    fmt: NleFormat,
    scope: NleScope,
    media_path: Path,
    probe_info: dict[str, Any],
    chapters: list[dict[str, Any]] | None = None,
    highlights: list[dict[str, Any]] | None = None,
    title: str = "",
) -> dict[str, Any]:
    """Gera o conteúdo NLE para o formato e escopo escolhidos."""
    if fmt not in FORMAT_SPECS:
        raise ValueError(f"Formato NLE não suportado: {fmt!r}")

    ext, mime_type = FORMAT_SPECS[fmt]
    norm_chapters = normalize_chapters(chapters)
    norm_highlights = normalize_highlights(highlights)
    rate = normalize_frame_rate(probe_info.get("fps"))

    if fmt == "edl":
        content, count = build_cmx3600_edl(
            title=title or media_path.stem,
            media_path=media_path,
            fps=rate.fps,
            scope=scope,
            segments=norm_highlights,
            markers=norm_chapters,
        )
    elif fmt == "fcpxml":
        content, count = build_fcpxml(
            title=title or media_path.stem,
            media_path=media_path,
            probe_info=probe_info,
            scope=scope,
            segments=norm_highlights,
            markers=norm_chapters,
        )
    elif fmt == "xmeml":
        content, count = build_premiere_xmeml(
            title=title or media_path.stem,
            media_path=media_path,
            probe_info=probe_info,
            scope=scope,
            segments=norm_highlights,
            markers=norm_chapters,
        )
    else:
        content, count = build_resolve_markers_csv(
            fps=rate.fps,
            scope=scope,
            segments=norm_highlights,
            markers=norm_chapters,
        )

    return {
        "content": content,
        "extension": ext,
        "mime_type": mime_type,
        "count": count,
        "fps": round(rate.fps, 2),
        "drop_frame": rate.drop_frame,
    }
