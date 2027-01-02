"""Ranking híbrido dos melhores momentos (B3): nota da IA + telemetria de risada e caos.

Analogia: escolher o melhor lance juntando a opinião do narrador (a IA) com o barulho da torcida
(risada, caos de vozes, Soundpad). Um dos dois sozinho engana.
"""

from bisect import bisect_left, bisect_right
import os
from typing import Any

DEFAULT_WEIGHT_AI = 60
DEFAULT_WEIGHT_TELEMETRY = 40
NO_PEAK_PENALTY = 5  # penalidade leve (em pontos) quando não há pico de hype no trecho
HYPE_PEAK = 75
ENV_WEIGHT_AI = "BANIDO_HIGHLIGHT_WEIGHT_AI"
ENV_WEIGHT_TEL = "BANIDO_HIGHLIGHT_WEIGHT_TELEMETRY"


class _HypeIndex:
    """Índice pré-ordenado das janelas de hype para consultas por intervalo com bisect."""

    __slots__ = ("starts", "ends", "scores", "prefix_max_end")

    def __init__(self, hype_scores: list[dict[str, Any]]) -> None:
        starts: list[float] = []
        ends: list[float] = []
        scores: list[int] = []
        prefix_max_end: list[float] = []

        is_sorted = True
        prev_start = float("-inf")
        max_end = float("-inf")

        for h in hype_scores:
            h_start = float(h["start"])
            h_end = float(h["end"])
            h_score = int(h.get("score", 0))
            if h_start < prev_start:
                is_sorted = False
            prev_start = h_start

            starts.append(h_start)
            ends.append(h_end)
            scores.append(h_score)
            if h_end > max_end:
                max_end = h_end
            prefix_max_end.append(max_end)

        if is_sorted:
            self.starts = starts
            self.ends = ends
            self.scores = scores
            self.prefix_max_end = prefix_max_end
        else:
            order = sorted(range(len(starts)), key=starts.__getitem__)
            self.starts = [starts[i] for i in order]
            self.ends = [ends[i] for i in order]
            self.scores = [scores[i] for i in order]
            pmax: list[float] = []
            cur = float("-inf")
            for e in self.ends:
                if e > cur:
                    cur = e
                pmax.append(cur)
            self.prefix_max_end = pmax

    def telemetry_score(self, start: float, end: float) -> int:
        """Maior nota de hype (0 a 100) entre as janelas que tocam [start, end]; 0 se não houver."""
        right = bisect_left(self.starts, end)
        if right == 0 or self.prefix_max_end[right - 1] <= start:
            return 0
        left = bisect_right(self.prefix_max_end, start, 0, right)
        best = 0
        ends = self.ends
        scores = self.scores
        for i in range(left, right):
            if ends[i] > start:
                score = scores[i]
                if score > best:
                    best = score
                    if best >= 100:
                        return 100
        return best


def _env_weight(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, "").strip())
        if 0 <= value <= 100:
            return value
    except ValueError:
        pass
    return default


def get_weights() -> tuple[float, float]:
    """Pesos normalizados (somam 1). Se ambos forem 0, volta ao padrão 60/40."""
    w_ai = _env_weight(ENV_WEIGHT_AI, DEFAULT_WEIGHT_AI)
    w_tel = _env_weight(ENV_WEIGHT_TEL, DEFAULT_WEIGHT_TELEMETRY)
    total = w_ai + w_tel
    if total == 0:
        w_ai, w_tel, total = DEFAULT_WEIGHT_AI, DEFAULT_WEIGHT_TELEMETRY, 100
    return w_ai / total, w_tel / total


def telemetry_score(start: float, end: float, hype_scores: list[dict[str, Any]]) -> int:
    """Maior nota de hype (0 a 100) entre as janelas de 5 s que tocam o trecho; 0 se não houver."""
    best = 0
    for h in hype_scores:
        if float(h["end"]) > start and float(h["start"]) < end:
            best = max(best, int(h.get("score", 0)))
    return min(100, max(0, best))


def rank_highlights(ai_data: dict[str, Any]) -> list[str]:
    """
    Calcula a nota final de cada destaque em lugar e guarda as duas notas separadas
    (`score_ai`, `score_hype`). Sem telemetria (hype_scores vazio) não mexe em nada.
    """
    hype = ai_data.get("hype_scores") or []
    highlights = ai_data.get("highlights") or []
    if not hype or not highlights:
        return []

    w_ai, w_tel = get_weights()
    hype_index = _HypeIndex(hype)
    log: list[str] = []
    for h in highlights:
        ai_score = int(h.get("score_ai", h.get("score", 0)) or 0)
        tel = hype_index.telemetry_score(float(h["start"]), float(h["end"]))
        final = w_ai * ai_score + w_tel * tel
        if tel < HYPE_PEAK:
            final -= NO_PEAK_PENALTY
        final = int(round(max(0, min(100, final))))
        h["score_ai"] = ai_score
        h["score_hype"] = tel
        h["score"] = final
        log.append(
            f'[DESTAQUES] "{h.get("title", "Melhor momento")}": nota {final} (IA {ai_score}, risada/caos {tel}).'
        )
    return log
