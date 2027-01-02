"""Conferir os destaques contra a fala (B2).

Analogia: hoje o revisor só confere se a página existe; aqui ele confere se o trecho citado está mesmo
no livro e se o corte não começa ou termina no meio de uma frase.

Os segmentos da transcrição já vêm quebrados por frase (a quebra por palavras do Whisper é feita na
transcrição e as palavras não são guardadas no banco), então os limites de cada segmento servem de
início e fim de frase.
"""

from bisect import bisect_left, bisect_right
from typing import Any

from app.timecode import format_seconds_to_hhmmss

PAD_BEFORE = 0.5  # folga antes da primeira fala
PAD_AFTER = 1.0  # folga depois da última fala
MAX_SHIFT = 10.0  # ajuste máximo de cada ponta; acima disso, só marca para revisão
MIN_LEN = 15.0
MAX_LEN = 180.0
HYPE_PEAK = 75  # mesmo limiar usado na telemetria


class _SegmentIndex:
    """Índice pré-ordenado de segmentos e picos de hype para consultas em O(log N)."""

    __slots__ = (
        "all_starts",
        "all_ends",
        "all_prefix_max_end",
        "all_orig_idx",
        "sorted_ends",
        "sorted_ends_orig_idx",
        "speech_starts",
        "speech_prefix_max_end",
        "peak_starts",
        "peak_prefix_max_end",
    )

    def __init__(self, segments: list[dict[str, Any]], hype_scores: list[dict[str, Any]]) -> None:
        all_starts: list[float] = []
        all_ends: list[float] = []
        all_prefix_max_end: list[float] = []
        speech_starts: list[float] = []
        speech_ends: list[float] = []
        speech_prefix_max_end: list[float] = []

        starts_sorted = True
        ends_sorted = True
        prev_start = float("-inf")
        prev_end = float("-inf")
        max_end = float("-inf")
        speech_max_end = float("-inf")

        for s in segments:
            s_start = float(s["start"])
            s_end = float(s["end"])
            if s_start < prev_start:
                starts_sorted = False
            if s_end < prev_end:
                ends_sorted = False
            prev_start = s_start
            prev_end = s_end

            all_starts.append(s_start)
            all_ends.append(s_end)
            if s_end > max_end:
                max_end = s_end
            all_prefix_max_end.append(max_end)

            text = s.get("text", "")
            if text.strip() if isinstance(text, str) else str(text).strip():
                speech_starts.append(s_start)
                speech_ends.append(s_end)
                if s_end > speech_max_end:
                    speech_max_end = s_end
                speech_prefix_max_end.append(speech_max_end)

        orig_ends = all_ends
        if starts_sorted:
            self.all_starts = all_starts
            self.all_ends = all_ends
            self.all_prefix_max_end = all_prefix_max_end
            self.all_orig_idx: list[int] | None = None
            self.speech_starts = speech_starts
            self.speech_prefix_max_end = speech_prefix_max_end
        else:
            order = sorted(range(len(all_starts)), key=all_starts.__getitem__)
            self.all_starts = [all_starts[i] for i in order]
            self.all_ends = [all_ends[i] for i in order]
            self.all_orig_idx = order
            pmax: list[float] = []
            cur = float("-inf")
            for e in self.all_ends:
                if e > cur:
                    cur = e
                pmax.append(cur)
            self.all_prefix_max_end = pmax

            sp_order = sorted(range(len(speech_starts)), key=speech_starts.__getitem__)
            self.speech_starts = [speech_starts[i] for i in sp_order]
            sp_pmax: list[float] = []
            sp_cur = float("-inf")
            for i in sp_order:
                e = speech_ends[i]
                if e > sp_cur:
                    sp_cur = e
                sp_pmax.append(sp_cur)
            self.speech_prefix_max_end = sp_pmax

        if ends_sorted:
            self.sorted_ends = orig_ends
            self.sorted_ends_orig_idx: list[int] | None = None
        else:
            end_order = sorted(range(len(orig_ends)), key=orig_ends.__getitem__)
            self.sorted_ends = [orig_ends[i] for i in end_order]
            self.sorted_ends_orig_idx = end_order

        peak_starts: list[float] = []
        peak_ends: list[float] = []
        peak_prefix_max_end: list[float] = []
        peaks_sorted = True
        prev_pstart = float("-inf")
        peak_max_end = float("-inf")

        for h in hype_scores:
            if h.get("score", 0) >= HYPE_PEAK:
                p_start = float(h["start"])
                p_end = float(h["end"])
                if p_start < prev_pstart:
                    peaks_sorted = False
                prev_pstart = p_start
                peak_starts.append(p_start)
                peak_ends.append(p_end)
                if p_end > peak_max_end:
                    peak_max_end = p_end
                peak_prefix_max_end.append(peak_max_end)

        if peaks_sorted:
            self.peak_starts = peak_starts
            self.peak_prefix_max_end = peak_prefix_max_end
        else:
            p_order = sorted(range(len(peak_starts)), key=peak_starts.__getitem__)
            self.peak_starts = [peak_starts[i] for i in p_order]
            pk_pmax: list[float] = []
            pk_cur = float("-inf")
            for i in p_order:
                e = peak_ends[i]
                if e > pk_cur:
                    pk_cur = e
                pk_pmax.append(pk_cur)
            self.peak_prefix_max_end = pk_pmax

    def has_speech(self, start: float, end: float) -> bool:
        idx = bisect_left(self.speech_starts, end)
        return idx > 0 and self.speech_prefix_max_end[idx - 1] > start

    def has_hype_peak(self, start: float, end: float) -> bool:
        idx = bisect_left(self.peak_starts, end)
        return idx > 0 and self.peak_prefix_max_end[idx - 1] > start

    def snap_start(self, t: float) -> float | None:
        """Início da frase que contém t; se t cai num intervalo, o início de frase mais próximo."""
        n = len(self.all_starts)
        if n == 0:
            return None
        idx = bisect_right(self.all_starts, t)
        if idx > 0 and self.all_prefix_max_end[idx - 1] > t:
            best_orig = n
            best_start: float | None = None
            orig_idx = self.all_orig_idx
            i = idx - 1
            while i >= 0 and self.all_prefix_max_end[i] > t:
                if self.all_ends[i] > t:
                    orig = i if orig_idx is None else orig_idx[i]
                    if orig < best_orig:
                        best_orig = orig
                        best_start = self.all_starts[i]
                i -= 1
            if best_start is not None:
                return best_start

        pos = bisect_left(self.all_starts, t)
        if pos == 0:
            return self.all_starts[0]
        if pos == n:
            return self.all_starts[-1]
        left_val = self.all_starts[pos - 1]
        right_val = self.all_starts[pos]
        d_left = t - left_val
        d_right = right_val - t
        if d_left < d_right:
            return left_val
        if d_right < d_left:
            return right_val
        if self.all_orig_idx is None:
            return left_val
        left_orig = self.all_orig_idx[bisect_left(self.all_starts, left_val)]
        right_orig = self.all_orig_idx[pos]
        return left_val if left_orig < right_orig else right_val

    def snap_end(self, t: float) -> float | None:
        """Fim da frase que contém t; se t cai num intervalo, o fim de frase mais próximo."""
        n = len(self.all_starts)
        if n == 0:
            return None
        idx = bisect_left(self.all_starts, t)
        if idx > 0 and self.all_prefix_max_end[idx - 1] >= t:
            best_orig = n
            best_end: float | None = None
            orig_idx = self.all_orig_idx
            i = idx - 1
            while i >= 0 and self.all_prefix_max_end[i] >= t:
                if self.all_ends[i] >= t:
                    orig = i if orig_idx is None else orig_idx[i]
                    if orig < best_orig:
                        best_orig = orig
                        best_end = self.all_ends[i]
                i -= 1
            if best_end is not None:
                return best_end

        pos = bisect_left(self.sorted_ends, t)
        if pos == 0:
            return self.sorted_ends[0]
        if pos == n:
            return self.sorted_ends[-1]
        left_val = self.sorted_ends[pos - 1]
        right_val = self.sorted_ends[pos]
        d_left = t - left_val
        d_right = right_val - t
        if d_left < d_right:
            return left_val
        if d_right < d_left:
            return right_val
        if self.sorted_ends_orig_idx is None:
            return left_val
        left_orig = self.sorted_ends_orig_idx[bisect_left(self.sorted_ends, left_val)]
        right_orig = self.sorted_ends_orig_idx[pos]
        return left_val if left_orig < right_orig else right_val

    def suggest_length(self, start: float, end: float, duration_sec: float | None) -> tuple[float, float] | None:
        """
        Sugere tempos para um corte curto demais (estica até MIN_LEN) ou longo demais (encurta até MAX_LEN),
        sempre terminando no fim de uma frase. Devolve None quando não há como chegar a uma duração válida.
        """
        length = end - start
        cap = float(duration_sec) if duration_sec and duration_sec > 0 else None
        if length < MIN_LEN:
            idx = bisect_left(self.sorted_ends, start + MIN_LEN)
            if idx < len(self.sorted_ends):
                new_end = self.sorted_ends[idx] + PAD_AFTER
                if cap:
                    new_end = min(new_end, cap)
                if MIN_LEN <= new_end - start <= MAX_LEN:
                    return start, new_end
            idx = bisect_right(self.all_starts, end - MIN_LEN)
            if idx > 0:
                new_start = max(0.0, self.all_starts[idx - 1] - PAD_BEFORE)
                if MIN_LEN <= end - new_start <= MAX_LEN:
                    return new_start, end
            return None
        if length > MAX_LEN:
            upper = start + MAX_LEN
            lower = start + MIN_LEN
            idx = bisect_right(self.sorted_ends, upper - PAD_AFTER)
            n = len(self.sorted_ends)
            while idx < n and self.sorted_ends[idx] + PAD_AFTER <= upper:
                idx += 1
            while idx > 0 and self.sorted_ends[idx - 1] + PAD_AFTER > upper:
                idx -= 1
            if idx > 0:
                cand = self.sorted_ends[idx - 1] + PAD_AFTER
                if cand >= lower:
                    return start, cand
        return None


def refine_highlight(
    h: dict[str, Any],
    segments: list[dict[str, Any]],
    hype_scores: list[dict[str, Any]],
    duration_sec: float | None,
    _index: _SegmentIndex | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """Devolve (destaque ajustado, motivo). Destaque None = descartado, com o motivo."""
    idx = _index if _index is not None else _SegmentIndex(segments, hype_scores)
    start, end = float(h["start"]), float(h["end"])
    if not idx.has_speech(start, end) and not idx.has_hype_peak(start, end):
        return None, "sem fala nem pico de risada no trecho"

    out = dict(h)
    notes: list[str] = []
    review = False
    # Quando o ajuste passaria de MAX_SHIFT, o corte original é mantido e o ajuste vira só uma sugestão
    # (o botão "Usar a sugestão" da pré-visualização usa estes tempos).
    sug_start: float | None = None
    sug_end: float | None = None

    snapped_start = idx.snap_start(start)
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

    snapped_end = idx.snap_end(end)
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
        by_length = idx.suggest_length(start_final, end_final, duration_sec)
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
    index = _SegmentIndex(segments, hype)
    kept: list[dict[str, Any]] = []
    for h in highlights:
        new_h, why = refine_highlight(h, segments, hype, duration_sec, _index=index)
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
