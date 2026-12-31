"""Validador de metadados do YouTube (B4): confere título, descrição, tags e capítulos antes de publicar.

Analogia: é a revisão ortográfica antes de imprimir o cartaz. Retorna avisos em linguagem simples;
só "erros" bloqueiam (título com mais de 100 caracteres e descrição com mais de 5.000).
"""

import json
import re
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

from app.ai.youtube import YT_MAX_DESC_CHARS, YT_MAX_TAGS_CHARS, parse_chapters_text
from app.timecode import parse_timestamp_to_seconds
from app.win_subproc import run_silent

YT_TITLE_MAX = 100
YT_TITLE_SOFT = 70
YT_DESC_VISIBLE = 150
YT_MIN_CHAPTERS = 3

# Tag que só vale se a gravação for mesmo 4K a 60 quadros por segundo.
TAG_4K60 = "4K 60fps"

_PROBE_CACHE_MAX_SIZE = 256
_PROBE_MISSING_TTL_SEC = 60.0
_PROBE_CACHE_LOCK = threading.Lock()
_PROBE_CACHE: "OrderedDict[tuple[str, int, int], dict[str, Any]]" = OrderedDict()
_PROBE_MISSING_CACHE: "OrderedDict[str, float]" = OrderedDict()


def clear_probe_cache() -> None:
    """Limpa o cache em memória de resultados do ffprobe (útil em testes)."""
    with _PROBE_CACHE_LOCK:
        _PROBE_CACHE.clear()
        _PROBE_MISSING_CACHE.clear()


def _resolve_probe_path(video_path: Path) -> str:
    try:
        return str(video_path.resolve())
    except OSError:
        return str(video_path)


def probe_video_format(video_path: Path) -> dict[str, Any]:
    """Lê resolução e quadros por segundo com o ffprobe. Devolve {} se não conseguir."""
    path = Path(video_path)
    resolved = _resolve_probe_path(path)
    now = time.monotonic()

    with _PROBE_CACHE_LOCK:
        missing_until = _PROBE_MISSING_CACHE.get(resolved)
        if missing_until is not None:
            if now < missing_until:
                _PROBE_MISSING_CACHE.move_to_end(resolved)
                return {}
            del _PROBE_MISSING_CACHE[resolved]

    try:
        st_file = path.stat()
    except OSError:
        with _PROBE_CACHE_LOCK:
            _PROBE_MISSING_CACHE[resolved] = time.monotonic() + _PROBE_MISSING_TTL_SEC
            _PROBE_MISSING_CACHE.move_to_end(resolved)
            while len(_PROBE_MISSING_CACHE) > _PROBE_CACHE_MAX_SIZE:
                _PROBE_MISSING_CACHE.popitem(last=False)
        return {}

    cache_key = (resolved, st_file.st_mtime_ns, st_file.st_size)
    with _PROBE_CACHE_LOCK:
        cached = _PROBE_CACHE.get(cache_key)
        if cached is not None:
            _PROBE_CACHE.move_to_end(cache_key)
            return dict(cached)

    result: dict[str, Any] = {}
    try:
        res = run_silent(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-print_format",
                "json",
                "-show_entries",
                "stream=width,height,avg_frame_rate",
                str(path),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
            timeout=30,
        )
        st = (json.loads(res.stdout or "{}").get("streams") or [{}])[0]
        num, _, den = str(st.get("avg_frame_rate") or "0/1").partition("/")
        fps = float(num) / float(den or 1) if float(den or 1) else 0.0
        result = {"width": int(st.get("width") or 0), "height": int(st.get("height") or 0), "fps": round(fps, 2)}
    except Exception:
        result = {}

    with _PROBE_CACHE_LOCK:
        _PROBE_MISSING_CACHE.pop(resolved, None)
        _PROBE_CACHE[cache_key] = dict(result)
        _PROBE_CACHE.move_to_end(cache_key)
        while len(_PROBE_CACHE) > _PROBE_CACHE_MAX_SIZE:
            _PROBE_CACHE.popitem(last=False)

    return dict(result)


def is_4k60(video_info: dict[str, Any] | None) -> bool:
    """True só quando o ffprobe confirmou pelo menos 3840 de largura e cerca de 60 quadros por segundo."""
    info = video_info or {}
    return int(info.get("width") or 0) >= 3840 and float(info.get("fps") or 0) >= 59.0


def _issue(level: str, field: str, message: str) -> dict[str, str]:
    return {"level": level, "field": field, "message": message}


def validate_youtube_metadata(
    ai_data: dict[str, Any],
    title: str = "",
    description: str | None = None,
    tags_csv: str | None = None,
    chapters: list[dict[str, Any]] | None = None,
    chapters_text: str | None = None,
) -> dict[str, Any]:
    """Devolve {"ok": bool, "issues": [{level: 'erro'|'aviso', field, message}]}. 'ok' é falso se houver erro."""
    issues: list[dict[str, str]] = []
    info = ai_data.get("video_info")

    title = (title or "").strip()
    if title:
        n = len(title)
        if n > YT_TITLE_MAX:
            issues.append(
                _issue("erro", "titulo", f"O título tem {n} caracteres; o YouTube aceita no máximo {YT_TITLE_MAX}.")
            )
        elif n > YT_TITLE_SOFT:
            issues.append(
                _issue(
                    "aviso",
                    "titulo",
                    f"O título tem {n} caracteres; a busca costuma cortar depois de cerca de {YT_TITLE_SOFT}.",
                )
            )
        game = str(ai_data.get("main_game") or "").strip()
        if game and not title.lower().startswith(game.lower() + " -"):
            issues.append(
                _issue("aviso", "titulo", f'O título deveria começar com o jogo principal e um hífen ("{game} - ...").')
            )
        if "[" in title or "]" in title:
            issues.append(_issue("aviso", "titulo", "O título tem colchetes; o padrão do canal é não usar."))

    desc = description if description is not None else str(ai_data.get("youtube_description") or "")
    if desc:
        if len(desc) > YT_MAX_DESC_CHARS:
            issues.append(
                _issue(
                    "erro",
                    "descricao",
                    f"A descrição tem {len(desc)} caracteres; o limite do YouTube é {YT_MAX_DESC_CHARS}.",
                )
            )
        summary = re.sub(r"\s+", " ", str(ai_data.get("session_summary") or "")).strip()
        visible = re.sub(r"\s+", " ", desc[:YT_DESC_VISIBLE])
        if summary and summary[:30].lower() not in visible.lower():
            issues.append(
                _issue(
                    "aviso",
                    "descricao",
                    f"O resumo não aparece nos primeiros {YT_DESC_VISIBLE} caracteres, que são os que a busca mostra.",
                )
            )

    csv = tags_csv if tags_csv is not None else str(ai_data.get("youtube_tags_csv") or "")
    tags = [t.strip() for t in csv.split(",") if t.strip()]
    seen = set()
    repeated = []
    for t in tags:
        if t.lower() in seen:
            repeated.append(t)
        seen.add(t.lower())
    if repeated:
        issues.append(_issue("aviso", "tags", "Tags repetidas: " + ", ".join(sorted(set(repeated))) + "."))
    if TAG_4K60.lower() in seen and not is_4k60(info):
        issues.append(
            _issue(
                "aviso", "tags", f'A tag "{TAG_4K60}" está presente, mas a gravação não foi confirmada como 4K 60fps.'
            )
        )
    if len(csv) > YT_MAX_TAGS_CHARS:
        issues.append(
            _issue("aviso", "tags", f"As tags somam {len(csv)} caracteres; o recomendado é até {YT_MAX_TAGS_CHARS}.")
        )

    invalid_chapter_lines: list[str] = []
    if chapters_text is not None:
        effective_chapters, invalid_chapter_lines = parse_chapters_text(chapters_text)
    elif chapters is not None:
        effective_chapters = list(chapters)
    else:
        effective_chapters = list(ai_data.get("chapters") or [])

    for bad_line in invalid_chapter_lines:
        issues.append(
            _issue(
                "erro",
                "capitulos",
                f'Linha de capítulo inválida: "{bad_line}". Use o formato 00:00:00 - Título ou 00:00 - Título.',
            )
        )

    secs = [parse_timestamp_to_seconds(c.get("timestamp")) for c in effective_chapters if isinstance(c, dict)]
    if not secs or secs[0] is None or secs[0] != 0:
        issues.append(
            _issue(
                "erro", "capitulos", "O primeiro capítulo precisa começar em 00:00:00, senão o YouTube ignora todos."
            )
        )
    if len(secs) < YT_MIN_CHAPTERS:
        issues.append(
            _issue("aviso", "capitulos", f"O YouTube só mostra capítulos com pelo menos {YT_MIN_CHAPTERS} marcações.")
        )
    valid = [s for s in secs if s is not None]
    if any(b - a < 10 for a, b in zip(valid, valid[1:])):
        issues.append(
            _issue(
                "erro",
                "capitulos",
                "Há capítulos com menos de 10 segundos entre si; o YouTube exige 10 segundos no mínimo.",
            )
        )

    return {"ok": not any(i["level"] == "erro" for i in issues), "issues": issues}
