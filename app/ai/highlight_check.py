"""Conferir os destaques contra a fala (B2).

Analogia: hoje o revisor só confere se a página existe; aqui ele confere se o trecho citado está mesmo
no livro e se o corte não começa ou termina no meio de uma frase.

Os segmentos da transcrição já vêm quebrados por frase (a quebra por palavras do Whisper é feita na
transcrição e as palavras não são guardadas no banco), então os limites de cada segmento servem de
início e fim de frase.
"""

from typing import Any

from app.timecode import format_seconds_to_hhmmss

PAD_BEFORE = 0.5  # folga antes da primeira fala
PAD_AFTER = 1.0  # folga depois da última fala
MAX_SHIFT = 10.0  # ajuste máximo de cada ponta; acima disso, só marca para revisão
MIN_LEN = 15.0
MAX_LEN = 180.0
HYPE_PEAK = 75  # mesmo limiar usado na telemetria


def _has_speech(segments: list[dict[str, Any]], start: float, end: float) -> bool:
    return any(float(s["end"]) > start and float(s["start"]) < end and str(s.get("text", "")).strip() for s in segments)


def _has_hype_peak(hype_scores: list[dict[str, Any]], start: float, end: float) -> bool:
    return any(
        float(h["end"]) > start and float(h["start"]) < end and h.get("score", 0) >= HYPE_PEAK for h in hype_scores
    )


def _snap_start(segments: list[dict[str, Any]], t: float) -> float | None:
    """Início da frase que contém t; se t cai num intervalo, o início de frase mais próximo."""
    for s in segments:
        if float(s["start"]) <= t < float(s["end"]):
            return float(s["start"])
    starts = [float(s["start"]) for s in segments]
    return min(starts, key=lambda x: abs(x - t)) if starts else None


def _snap_end(segments: list[dict[str, Any]], t: float) -> float | None:
    """Fim da frase que contém t; se t cai num intervalo, o fim de frase mais próximo."""
    for s in segments:
        if float(s["start"]) < t <= float(s["end"]):
            return float(s["end"])
    ends = [float(s["end"]) for s in segments]
    return min(ends, key=lambda x: abs(x - t)) if ends else None


def _suggest_length(
    segments: list[dict[str, Any]], start: float, end: float, duration_sec: float | None
) -> tuple[float, float] | None:
    """
    Sugere tempos para um corte curto demais (estica até MIN_LEN) ou longo demais (encurta até MAX_LEN),
    sempre terminando no fim de uma frase. Devolve None quando não há como chegar a uma duração válida.
    """
    length = end - start
    cap = float(duration_sec) if duration_sec and duration_sec > 0 else None
    if length < MIN_LEN:
        ends = sorted(float(s["end"]) for s in segments if float(s["end"]) >= start + MIN_LEN)
        if ends:
            new_end = ends[0] + PAD_AFTER
            if cap:
                new_end = min(new_end, cap)
            if MIN_LEN <= new_end - start <= MAX_LEN:
                return start, new_end
        starts = sorted((float(s["start"]) for s in segments if float(s["start"]) <= end - MIN_LEN), reverse=True)
        if starts:
            new_start = max(0.0, starts[0] - PAD_BEFORE)
            if MIN_LEN <= end - new_start <= MAX_LEN:
                return new_start, end
        return None
    if length > MAX_LEN:
        ends = sorted(
            (float(s["end"]) for s in segments if start + MIN_LEN <= float(s["end"]) + PAD_AFTER <= start + MAX_LEN),
            reverse=True,
        )
        if ends:
            return start, ends[0] + PAD_AFTER
    return None


def refine_highlight(
    h: dict[str, Any],
    segments: list[dict[str, Any]],
    hype_scores: list[dict[str, Any]],
    duration_sec: float | None,
) -> tuple[dict[str, Any] | None, str]:
    """Devolve (destaque ajustado, motivo). Destaque None = descartado, com o motivo."""
    start, end = float(h["start"]), float(h["end"])
    if not _has_speech(segments, start, end) and not _has_hype_peak(hype_scores, start, end):
        return None, "sem fala nem pico de risada no trecho"

    out = dict(h)
    notes: list[str] = []
    review = False
    # Quando o ajuste passaria de MAX_SHIFT, o corte original é mantido e o ajuste vira só uma sugestão
    # (o botão "Usar a sugestão" da pré-visualização usa estes tempos).
    sug_start: float | None = None
    sug_end: float | None = None

    snapped_start = _snap_start(segments, start)
    if snapped_start is not None:
        new_start = max(0.0, snapped_start - PAD_BEFORE)
        if abs(new_start - start) > MAX_SHIFT:
            review = True
            notes.append(f"início ficou a mais de {int(MAX_SHIFT)}s da frase mais próxima")
            sug_start = new_start
            new_start = start
        elif abs(new_start - start) >= 0.5:
            notes.append(
                f"início ajustado de {format_seconds_to_hhmmss(start, mode='round')} para {format_seconds_to_hhmmss(new_start, mode='round')}"
            )
        start_final = new_start
    else:
        start_final = start

    snapped_end = _snap_end(segments, end)
    if snapped_end is not None:
        new_end = snapped_end + PAD_AFTER
        if duration_sec and duration_sec > 0:
            new_end = min(new_end, float(duration_sec))
        if abs(new_end - end) > MAX_SHIFT:
            review = True
            notes.append(f"fim ficou a mais de {int(MAX_SHIFT)}s da frase mais próxima")
            sug_end = new_end
            new_end = end
        elif abs(new_end - end) >= 0.5:
            notes.append(
                f"fim ajustado de {format_seconds_to_hhmmss(end, mode='round')} para {format_seconds_to_hhmmss(new_end, mode='round')}"
            )
        end_final = new_end
    else:
        end_final = end

    if end_final <= start_final:
        start_final, end_final = start, end
        review = True
        notes.append("ajuste cancelado (fim antes do início)")

    length = end_final - start_final
    if length > MAX_LEN:
        review = True
        notes.append(f"duração de {int(length)}s passa de {int(MAX_LEN)}s")
    elif length < MIN_LEN:
        review = True
        notes.append(f"duração de {int(length)}s é menor que {int(MIN_LEN)}s")

    if sug_start is not None or sug_end is not None:
        s_ini = start_final if sug_start is None else sug_start
        s_fim = end_final if sug_end is None else sug_end
        if s_fim > s_ini:
            out["suggestion"] = {"start": round(s_ini, 2), "end": round(s_fim, 2)}
    elif length < MIN_LEN or length > MAX_LEN:
        by_length = _suggest_length(segments, start_final, end_final, duration_sec)
        if by_length:
            out["suggestion"] = {"start": round(by_length[0], 2), "end": round(by_length[1], 2)}

    out.update(
        {
            "start": round(start_final, 2),
            "end": round(end_final, 2),
            "start_time": format_seconds_to_hhmmss(start_final, mode="round"),
            "end_time": format_seconds_to_hhmmss(end_final, mode="round"),
            "needs_review": review,
            "adjust_note": "; ".join(notes),
        }
    )
    return out, ""


def check_highlights(ai_data: dict[str, Any], duration_sec: float | None = None) -> list[str]:
    """
    Ajusta ai_data["highlights"] em lugar, com base em ai_data["segments"] e ["hype_scores"].
    Devolve linhas de log (o que foi ajustado, marcado ou descartado). Sem segmentos, não mexe em nada.
    """
    raw_segments = ai_data.get("segments")
    raw_highlights = ai_data.get("highlights")
    segments = [
        s
        for s in (raw_segments if isinstance(raw_segments, list) else [])
        if isinstance(s, dict) and "start" in s and "end" in s
    ]
    highlights = [h for h in (raw_highlights if isinstance(raw_highlights, list) else []) if isinstance(h, dict)]
    log: list[str] = []
    if not segments or not highlights:
        return log

    raw_hype = ai_data.get("hype_scores")
    hype = raw_hype if isinstance(raw_hype, list) else []
    kept: list[dict[str, Any]] = []
    for h in highlights:
        new_h, why = refine_highlight(h, segments, hype, duration_sec)
        title = h.get("title", "Melhor momento")
        if new_h is None:
            log.append(f'[DESTAQUES] Descartado "{title}": {why}.')
            continue
        if new_h.get("adjust_note"):
            flag = " (marcado para revisão)" if new_h.get("needs_review") else ""
            log.append(f'[DESTAQUES] "{title}": {new_h["adjust_note"]}{flag}.')
        kept.append(new_h)
    kept.sort(key=lambda x: x["start"])
    ai_data["highlights"] = kept
    return log
