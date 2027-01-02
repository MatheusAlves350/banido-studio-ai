"""Correções manuais de texto da transcrição (A6).

As edições ficam em um arquivo separado por vídeo (database/transcript_edits/<id>.json),
com o texto original e a data. Assim dá para desfazer e as correções não se perdem se o
vídeo for processado de novo.
"""

import difflib
import json
import math
import re
import uuid
from bisect import bisect_left, bisect_right
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from app.config import DATABASE_DIR
from app.win_fs import safe_replace_windows

EDITS_DIR = DATABASE_DIR / "transcript_edits"
MAX_TEXT_LEN = 1000
MAX_SPEAKER_LEN = 80
MAX_BATCH_HISTORY = 20
START_TOLERANCE_SEC = 0.5
_WORD_RE = re.compile(r"[\wÀ-ÿ'-]+", re.UNICODE)


def clean_text(text: str) -> str:
    return " ".join(str(text or "").split())[:MAX_TEXT_LEN]


def clean_speaker(speaker: str | None) -> str:
    return " ".join(str(speaker or "").split())[:MAX_SPEAKER_LEN]


def new_batch_id() -> str:
    return f"batch_{uuid.uuid4().hex[:12]}"


def compile_replace_pattern(
    find_text: str,
    *,
    whole_word: bool = False,
    case_sensitive: bool = False,
) -> re.Pattern[str]:
    escaped = re.escape(find_text)
    pattern = rf"(?<!\w){escaped}(?!\w)" if whole_word else escaped
    flags = 0 if case_sensitive else re.IGNORECASE
    return re.compile(pattern, flags)


def _edits_path(video_id: int, directory: Path | None = None) -> Path:
    return (directory or EDITS_DIR) / f"{int(video_id)}.json"


def load_edits_state(
    video_id: int, directory: Path | None = None
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    try:
        data = json.loads(_edits_path(video_id, directory).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, {}
    if not isinstance(data, dict):
        return {}, {}
    edits = data.get("edits")
    batches = data.get("batches")
    return (
        edits if isinstance(edits, dict) else {},
        batches if isinstance(batches, dict) else {},
    )


def save_edits_state(
    video_id: int,
    edits: dict[str, dict[str, Any]],
    batches: dict[str, dict[str, Any]],
    directory: Path | None = None,
) -> None:
    path = _edits_path(video_id, directory)
    if not edits and not batches:
        path.unlink(missing_ok=True)
        return
    trimmed_batches = dict(list(batches.items())[-MAX_BATCH_HISTORY:]) if len(batches) > MAX_BATCH_HISTORY else batches
    payload: dict[str, Any] = {"edits": edits}
    if trimmed_batches:
        payload["batches"] = trimmed_batches
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    safe_replace_windows(tmp, path)


def load_edits(video_id: int, directory: Path | None = None) -> dict[str, dict[str, Any]]:
    edits, _ = load_edits_state(video_id, directory)
    return edits


def save_edits(video_id: int, edits: dict[str, dict[str, Any]], directory: Path | None = None) -> None:
    _, existing_batches = load_edits_state(video_id, directory)
    save_edits_state(video_id, edits, existing_batches if edits else {}, directory)


def segment_matches(seg: dict[str, Any], start: float) -> bool:
    try:
        return abs(float(seg.get("start", 0.0)) - float(start)) <= START_TOLERANCE_SEC
    except (TypeError, ValueError):
        return False


def edit_matches_segment(edit: dict[str, Any] | None, seg: dict[str, Any]) -> bool:
    return isinstance(edit, dict) and segment_matches(seg, edit.get("start", -1))


def reapply_edits(
    segments: list[dict[str, Any]],
    edits: dict[str, dict[str, Any]],
) -> tuple[int, dict[str, dict[str, Any]]]:
    """Reaplica as correções salvas depois de uma nova transcrição e reindexa o mapa de edições.

    Edições casadas passam a usar o novo índice da fala; edições que não casaram ficam
    preservadas sob chaves `unmatched_*` para não colidirem com índices numéricos.
    """
    applied = 0
    used_indices: set[int] = set()
    updated: dict[str, dict[str, Any]] = {}

    parsed: list[tuple[float, int]] = []
    prev_start: float | None = None
    is_sorted = True
    for idx, seg in enumerate(segments):
        try:
            start_val = float(seg.get("start", 0.0))
        except (TypeError, ValueError):
            continue
        if not math.isfinite(start_val):
            continue
        if prev_start is not None and start_val < prev_start:
            is_sorted = False
        prev_start = start_val
        parsed.append((start_val, idx))

    if not is_sorted:
        parsed.sort()
    starts = [item[0] for item in parsed]

    for raw_key, edit in edits.items():
        if not isinstance(edit, dict):
            continue
        best_idx: int | None = None
        try:
            target_start = float(edit.get("start", -1))
        except (TypeError, ValueError):
            target_start = math.nan

        if math.isfinite(target_start) and starts:
            lo = bisect_left(starts, math.nextafter(target_start - START_TOLERANCE_SEC, -math.inf))
            hi = bisect_right(starts, math.nextafter(target_start + START_TOLERANCE_SEC, math.inf))
            best_diff: float | None = None
            for pos in range(lo, hi):
                seg_start, idx = parsed[pos]
                if idx in used_indices:
                    continue
                diff = abs(seg_start - target_start)
                if diff > START_TOLERANCE_SEC:
                    continue
                if (
                    best_diff is None
                    or diff < best_diff
                    or (diff == best_diff and best_idx is not None and idx < best_idx)
                ):
                    best_idx = idx
                    best_diff = diff

        if best_idx is not None:
            seg = segments[best_idx]
            seg["text"] = edit.get("text", seg.get("text", ""))
            edited_speaker = clean_speaker(edit.get("speaker")) if edit.get("speaker") is not None else ""
            if edited_speaker:
                seg["speaker"] = edited_speaker
                if "multi_speaker" in edit:
                    seg["multi_speaker"] = bool(edit["multi_speaker"])
                elif edited_speaker.lower() not in ("vários", "varios") and seg.get("multi_speaker"):
                    seg["multi_speaker"] = False
            used_indices.add(best_idx)
            new_entry = dict(edit)
            new_entry["start"] = seg.get("start", edit.get("start", 0.0))
            updated[str(best_idx)] = new_entry
            applied += 1
        else:
            unmatched_key = raw_key if str(raw_key).startswith("unmatched_") else f"unmatched_{raw_key}"
            while unmatched_key in updated:
                unmatched_key += "_"
            updated[unmatched_key] = dict(edit)

    return applied, updated


def _words(text: str) -> list[str]:
    return _WORD_RE.findall(text or "")


def corrected_words(original: str, new: str) -> list[str]:
    """Palavras que entraram no lugar de outras (ignora trechos só apagados ou só incluídos)."""
    a, b = _words(original), _words(new)
    out: list[str] = []
    for tag, _i1, _i2, j1, j2 in difflib.SequenceMatcher(
        a=[w.lower() for w in a], b=[w.lower() for w in b]
    ).get_opcodes():
        if tag == "replace":
            out.extend(b[j1:j2])
    return out


def suggest_glossary_terms(edits: dict[str, dict[str, Any]], glossary: Iterable[str], min_count: int = 2) -> list[str]:
    """Palavras corrigidas em pelo menos `min_count` falas e que ainda não estão no glossário."""
    known = {g.lower() for g in glossary}
    counts: dict[str, int] = {}
    shown: dict[str, str] = {}
    for edit in edits.values():
        for w in set(corrected_words(edit.get("original", ""), edit.get("text", ""))):
            if len(w) < 3:
                continue
            counts[w.lower()] = counts.get(w.lower(), 0) + 1
            shown.setdefault(w.lower(), w)
    return [shown[k] for k, n in sorted(counts.items(), key=lambda kv: -kv[1]) if n >= min_count and k not in known]
