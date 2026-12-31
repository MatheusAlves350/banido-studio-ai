"""Regras determinísticas de validação de legibilidade para legendas SRT.

Módulo puro sem dependência de FastAPI ou bibliotecas de GPU/IA.
As constantes aqui definidas são espelhadas em `app/static/js/transcript_checks.js`.
"""

from __future__ import annotations

import math
from typing import Any

from app.transcription.srt import _segment_speaker_label

MAX_CPS: float = 20.0
MAX_LINE_CHARS: int = 42
MAX_TOTAL_CHARS: int = 84
MIN_DURATION_SEC: float = 0.8
MAX_DURATION_SEC: float = 7.0
TIME_OVERLAP_EPSILON_SEC: float = 1e-6

ISSUE_CATEGORIES: tuple[str, ...] = (
    "cps_high",
    "line_too_long",
    "too_short",
    "too_long",
    "time_overlap",
)


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num):
        return default
    return num


def format_srt_segment_text(seg: dict[str, Any]) -> str:
    """Retorna o texto exatamente como exibido no arquivo `.srt`: `[{label}]: {text}`."""
    label = _segment_speaker_label(seg)
    text = str(seg.get("text", "")).strip()
    return f"[{label}]: {text}"


def check_segment_issues(
    seg: dict[str, Any],
    next_seg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Avalia uma fala e retorna lista de códigos de aviso e métricas calculadas."""
    start = _safe_float(seg.get("start"), 0.0)
    end = _safe_float(seg.get("end"), start)
    duration = max(0.0, end - start)

    display_text = format_srt_segment_text(seg)
    lines = display_text.splitlines() or [display_text]
    max_line_chars = max((len(line) for line in lines), default=0)
    total_chars = len(display_text.replace("\n", ""))

    cps: float | None = None
    if duration > 0.0:
        cps = total_chars / duration

    issues: list[str] = []

    if (cps is not None and cps > MAX_CPS) or (duration <= 0.0 and total_chars > 0):
        issues.append("cps_high")

    if max_line_chars > MAX_LINE_CHARS or total_chars > MAX_TOTAL_CHARS:
        issues.append("line_too_long")

    if duration < MIN_DURATION_SEC:
        issues.append("too_short")
    elif duration > MAX_DURATION_SEC:
        issues.append("too_long")

    if next_seg is not None:
        next_start = _safe_float(next_seg.get("start"), end)
        if end > next_start + TIME_OVERLAP_EPSILON_SEC:
            issues.append("time_overlap")

    return {
        "issues": issues,
        "duration": round(duration, 3),
        "chars": total_chars,
        "max_line_chars": max_line_chars,
        "cps": round(cps, 1) if cps is not None else None,
        "display_text": display_text,
    }


def analyze_subtitle_issues(segments: list[dict[str, Any]]) -> dict[str, Any]:
    """Analisa todas as falas de uma transcrição e consolida contagens e avisos por índice."""
    counts: dict[str, int] = {cat: 0 for cat in ISSUE_CATEGORIES}
    issues_by_index: dict[str, list[str]] = {}
    total_issues = 0

    total = len(segments)
    for idx, seg in enumerate(segments):
        next_seg = segments[idx + 1] if idx + 1 < total else None
        result = check_segment_issues(seg, next_seg)
        codes: list[str] = result["issues"]
        if codes:
            issues_by_index[str(idx)] = codes
            for code in codes:
                counts[code] = counts.get(code, 0) + 1
                total_issues += 1

    return {
        "total_segments": total,
        "total_segments_with_issues": len(issues_by_index),
        "total_issues": total_issues,
        "counts": counts,
        "issues_by_index": issues_by_index,
        "thresholds": {
            "max_cps": MAX_CPS,
            "max_line_chars": MAX_LINE_CHARS,
            "max_total_chars": MAX_TOTAL_CHARS,
            "min_duration_sec": MIN_DURATION_SEC,
            "max_duration_sec": MAX_DURATION_SEC,
        },
    }
