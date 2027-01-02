"""Busca de palavras e frases nas falas de todas as gravações da biblioteca (E7)."""

import json
import unicodedata
from typing import Any

from app.database import get_connection

MIN_QUERY_CHARS = 2
MAX_QUERY_CHARS = 100
DEFAULT_LIMIT = 100
DEFAULT_PER_VIDEO = 10


def normalize_text(text: str) -> str:
    """Minúsculas e sem acentos, para "acao" achar "Ação"."""
    decomposed = unicodedata.normalize("NFKD", str(text or "").casefold())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _query_terms(query: str) -> list[str]:
    return [t for t in normalize_text(query).split() if t]


def _segment_matches(text: str, terms: list[str]) -> bool:
    norm = normalize_text(text)
    return all(t in norm for t in terms)


def search_library(query: str, limit: int = DEFAULT_LIMIT, per_video: int = DEFAULT_PER_VIDEO) -> dict[str, Any]:
    """Procura os termos (todos na mesma fala) nas gravações que existem no disco.

    Lê uma gravação por vez e só o campo `segments`, sem carregar o resto dos dados.
    """
    query = (query or "").strip()[:MAX_QUERY_CHARS]
    terms = _query_terms(query)
    if len(query) < MIN_QUERY_CHARS or not terms:
        return {"query": query, "results": [], "truncated": False, "too_short": True}

    limit = max(1, min(int(limit), 500))
    per_video = max(1, min(int(per_video), 50))
    results: list[dict[str, Any]] = []
    truncated = False

    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT v.id, v.filename, v.chosen_title, v.game_name, v.mtime,
                   json_extract(vd.data_json, '$.segments') AS segments_json
            FROM videos v
            JOIN video_data vd ON vd.video_id = v.id
            WHERE COALESCE(v.is_missing, 0) = 0
              AND json_type(vd.data_json, '$.segments') = 'array'
            ORDER BY v.mtime DESC
            """
        )
        for row in cur:
            try:
                raw = row["segments_json"]
                segments = json.loads(raw) if isinstance(raw, str) else raw
            except (ValueError, TypeError):
                continue
            if not isinstance(segments, list):
                continue
            found = 0
            for seg in segments:
                if not isinstance(seg, dict):
                    continue
                text = str(seg.get("text", "")).strip()
                if not text or not _segment_matches(text, terms):
                    continue
                try:
                    start = float(seg.get("start", 0.0))
                except (TypeError, ValueError):
                    start = 0.0
                results.append(
                    {
                        "video_id": row["id"],
                        "filename": row["filename"],
                        "title": row["chosen_title"] or "",
                        "game": row["game_name"] or "",
                        "start": round(max(0.0, start), 2),
                        "speaker": str(seg.get("speaker") or ""),
                        "text": text,
                    }
                )
                found += 1
                if len(results) >= limit:
                    truncated = True
                    break
                if found >= per_video:
                    break
            if truncated:
                break
    finally:
        conn.close()
    return {"query": query, "results": results, "truncated": truncated, "too_short": False}
