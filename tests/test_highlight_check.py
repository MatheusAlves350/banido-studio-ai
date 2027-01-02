"""B2: conferir destaques contra a fala."""

import builtins
import copy
import random
import statistics
import time

import pytest

from app.ai import highlight_check
from app.ai.highlight_check import (
    HYPE_PEAK,
    MAX_LEN,
    MAX_SHIFT,
    MIN_LEN,
    PAD_AFTER,
    PAD_BEFORE,
    _SegmentIndex,
    check_highlights,
    refine_highlight,
)
from app.ai.ranking import rank_highlights
from app.timecode import format_seconds_to_hhmmss

SEGS = [
    {"start": 100.0, "end": 108.0, "text": "olha isso"},
    {"start": 108.5, "end": 120.0, "text": "não acredito"},
    {"start": 130.0, "end": 140.0, "text": "outra frase"},
    {"start": 300.0, "end": 310.0, "text": "longe"},
]


def _h(start, end):
    return {"start": start, "end": end, "start_time": "", "end_time": "", "score": 90, "title": "t", "reason": "r"}


def test_encaixa_inicio_na_frase_e_fim_no_fim_da_fala():
    r, why = refine_highlight(_h(104.0, 118.0), SEGS, [], 1000.0)
    assert why == ""
    assert r["start"] == 99.5  # início da frase (100) menos 0,5 s
    assert r["end"] == 121.0  # fim da fala (120) mais 1 s
    assert r["start_time"] == "00:01:40" and r["end_time"] == "00:02:01"
    assert "ajustado" in r["adjust_note"]


def test_descarta_sem_fala_e_sem_pico():
    r, why = refine_highlight(_h(200.0, 230.0), SEGS, [], 1000.0)
    assert r is None and "sem fala" in why


def test_mantem_trecho_sem_fala_com_pico_de_risada():
    hype = [{"start": 200.0, "end": 205.0, "score": 90}]
    r, _ = refine_highlight(_h(200.0, 230.0), SEGS, hype, 1000.0)
    assert r is not None


def test_ajuste_maior_que_10s_marca_para_revisao_sem_mexer_na_ponta():
    segs = [{"start": 150.0, "end": 190.0, "text": "x"}]
    r, _ = refine_highlight(_h(120.0, 160.0), segs, [{"start": 120, "end": 125, "score": 80}], 1000.0)
    assert r["needs_review"] and r["start"] == 120.0


def test_duracao_fora_de_15_a_180_marca_revisao():
    r, _ = refine_highlight(_h(100.0, 105.0), SEGS, [], 1000.0)
    assert r["needs_review"] and "menor" in r["adjust_note"]


def test_fim_respeita_duracao_do_video():
    segs = [{"start": 90.0, "end": 100.0, "text": "x"}]
    r, _ = refine_highlight(_h(90.0, 100.0), segs, [], 100.5)
    assert r["end"] == 100.5


def test_check_highlights_em_lote_e_sem_segmentos():
    d = {"segments": SEGS, "hype_scores": [], "highlights": [_h(104, 118), _h(200, 230)]}
    log = check_highlights(d, 1000.0)
    assert len(d["highlights"]) == 1 and any("Descartado" in x for x in log)
    vazio = {"highlights": [_h(1, 20)]}
    assert check_highlights(vazio, 100.0) == [] and len(vazio["highlights"]) == 1


def test_ajuste_grande_guarda_a_sugestao_para_a_previa():
    segs = [{"start": 150.0, "end": 190.0, "text": "x"}]
    r, _ = refine_highlight(_h(120.0, 160.0), segs, [{"start": 120, "end": 125, "score": 80}], 1000.0)
    assert r["start"] == 120.0 and r["end"] == 160.0
    assert r["suggestion"] == {"start": 149.5, "end": 191.0}


def test_trecho_curto_sugere_esticar_ate_o_fim_de_uma_frase():
    r, _ = refine_highlight(_h(100.0, 105.0), SEGS, [], 1000.0)
    assert r["needs_review"] and "menor" in r["adjust_note"]
    sug = r["suggestion"]
    assert sug == {"start": 99.5, "end": 121.0}  # fim da frase de 120 s, mais 1 s
    assert 15 <= sug["end"] - sug["start"] <= 180


def test_trecho_longo_sugere_encurtar_no_fim_de_uma_frase():
    segs = [{"start": float(i * 20), "end": float(i * 20 + 19), "text": "x"} for i in range(0, 15)]
    r, _ = refine_highlight(_h(0.0, 250.0), segs, [], 1000.0)
    assert r["needs_review"] and "passa de" in r["adjust_note"]
    sug = r["suggestion"]
    assert sug == {"start": 0.0, "end": 180.0}  # última frase que cabe em 180 s (termina em 179), mais 1 s


def test_sem_frase_para_chegar_a_duracao_valida_nao_ha_sugestao():
    segs = [{"start": 100.0, "end": 108.0, "text": "unica"}]
    r, _ = refine_highlight(_h(100.0, 105.0), segs, [], 1000.0)
    assert r["needs_review"] and "suggestion" not in r


def test_botao_de_destaque_passa_a_sugestao_para_a_previa():
    from pathlib import Path

    js = (Path(__file__).resolve().parent.parent / "app" / "static" / "js" / "highlights.js").read_text(
        encoding="utf-8"
    )
    assert "suggestion: h.suggestion" in js


def test_check_highlights_ignora_tipos_estranhos():
    segments = [{"start": 0.0, "end": 30.0, "text": "oi"}]
    for data in (
        {"segments": segments, "highlights": 5},
        {"segments": 5, "highlights": [_h(1, 20)]},
        {"segments": segments, "highlights": [3]},
        {"segments": segments, "highlights": [_h(1, 20)], "hype_scores": 7},
    ):
        check_highlights(data)

    misto = {"segments": segments, "highlights": [3, _h(1, 20)]}
    check_highlights(misto)
    assert len(misto["highlights"]) == 1


def _linear_has_speech(segments, start, end):
    return any(float(s["end"]) > start and float(s["start"]) < end and str(s.get("text", "")).strip() for s in segments)


def _linear_has_hype_peak(hype_scores, start, end):
    return any(
        float(h["end"]) > start and float(h["start"]) < end and h.get("score", 0) >= HYPE_PEAK for h in hype_scores
    )


def _linear_snap_start(segments, t):
    for s in segments:
        if float(s["start"]) <= t < float(s["end"]):
            return float(s["start"])
    starts = [float(s["start"]) for s in segments]
    return min(starts, key=lambda x: abs(x - t)) if starts else None


def _linear_snap_end(segments, t):
    for s in segments:
        if float(s["start"]) < t <= float(s["end"]):
            return float(s["end"])
    ends = [float(s["end"]) for s in segments]
    return min(ends, key=lambda x: abs(x - t)) if ends else None


def _linear_suggest_length(segments, start, end, duration_sec):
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


def _linear_refine_highlight(h, segments, hype_scores, duration_sec):
    start, end = float(h["start"]), float(h["end"])
    if not _linear_has_speech(segments, start, end) and not _linear_has_hype_peak(hype_scores, start, end):
        return None, "sem fala nem pico de risada no trecho"

    out = dict(h)
    notes = []
    review = False
    sug_start = None
    sug_end = None

    snapped_start = _linear_snap_start(segments, start)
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

    snapped_end = _linear_snap_end(segments, end)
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
        by_length = _linear_suggest_length(segments, start_final, end_final, duration_sec)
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


def test_equivalencia_fora_de_ordem_sobrepostos_empates_e_texto_em_branco():
    # Segmentos fora de ordem, sobrepostos, com empates de distância e texto em branco
    segments = [
        {"start": 50.0, "end": 60.0, "text": "   "},  # texto em branco: não conta como fala, mas participa do snap
        {"start": 20.0, "end": 35.0, "text": "primeiro sobreposto"},
        {"start": 10.0, "end": 30.0, "text": "segundo sobreposto"},
        {"start": 80.0, "end": 85.0, "text": "depois"},
        {"start": 80.0, "end": 82.0, "text": "duplicado start"},
        {"start": 100.0, "end": 105.0, "text": ""},
    ]
    hype = [
        {"start": 52.0, "end": 57.0, "score": 80},
        {"start": 5.0, "end": 10.0, "score": 60},
        {"start": 0.0, "end": 5.0, "score": 90},
    ]
    idx = _SegmentIndex(segments, hype)

    # Verifica métodos do índice diretamente contra referência linear em vários pontos críticos
    probe_points = [-5.0, 0.0, 10.0, 15.0, 20.0, 25.0, 30.0, 35.0, 42.5, 50.0, 55.0, 60.0, 70.0, 80.0, 90.0, 120.0]
    for t in probe_points:
        assert idx.snap_start(t) == _linear_snap_start(segments, t), f"snap_start divergiu em t={t}"
        assert idx.snap_end(t) == _linear_snap_end(segments, t), f"snap_end divergiu em t={t}"

    # Empate exato em lacuna fora de ordem: t=65 está a 15s de 50 e 15s de 80; 50 aparece antes no input
    assert idx.snap_start(65.0) == _linear_snap_start(segments, 65.0) == 50.0
    # Sobreposição em t=25: [20, 35] aparece antes de [10, 30] na lista original
    assert idx.snap_start(25.0) == 20.0
    assert idx.snap_end(25.0) == 35.0
    # Texto em branco em [50, 60]: sem fala, mas com pico de hype em [52, 57]
    assert idx.has_speech(50.0, 60.0) is False
    assert idx.has_hype_peak(50.0, 60.0) is True

    # Verifica refine_highlight em todos os cenários
    highlights = [
        _h(25.0, 28.0),
        _h(51.0, 59.0),
        _h(40.0, 49.0),
        _h(65.0, 92.5),
        _h(10.0, 105.0),
        _h(95.0, 104.0),
    ]
    for h in highlights:
        got = refine_highlight(copy.deepcopy(h), segments, hype, 200.0, _index=idx)
        expected = _linear_refine_highlight(copy.deepcopy(h), segments, hype, 200.0)
        assert got == expected


def test_equivalencia_limites_duracao_ponto_flutuante_e_listas_vazias():
    # Testa precisão de ponto flutuante em _suggest_length (ex.: 0.1 + 180.0 - 1.0)
    segments = [
        {"start": 0.1, "end": 5.0, "text": "inicio"},
        {"start": 100.0, "end": 179.09999999999997, "text": "borda baixa"},
        {"start": 179.0, "end": 179.1, "text": "borda exata"},
        {"start": 179.1, "end": 179.10000000000002, "text": "borda acima"},
        {"start": 250.0, "end": 260.0, "text": "fim"},
    ]
    idx = _SegmentIndex(segments, [])
    for start, end, dur in [
        (0.1, 250.0, 300.0),
        (0.1, 4.0, 300.0),
        (250.0, 255.0, 260.0),
        (0.1, 180.1, 300.0),
        (0.1, 180.10000000000002, 300.0),
    ]:
        assert idx.suggest_length(start, end, dur) == _linear_suggest_length(segments, start, end, dur)

    # Lista vazia de segmentos e de hype
    empty_idx = _SegmentIndex([], [])
    assert empty_idx.has_speech(0.0, 10.0) is False
    assert empty_idx.has_hype_peak(0.0, 10.0) is False
    assert empty_idx.snap_start(5.0) is None
    assert empty_idx.snap_end(5.0) is None
    assert empty_idx.suggest_length(0.0, 5.0, 100.0) is None


def test_equivalencia_aleatoria_com_varredura_linear():
    rng = random.Random(42)
    segments = []
    t = 0.0
    for i in range(120):
        start = round(t + rng.uniform(-1.5, 4.0), 3)
        if start < 0.0:
            start = 0.0
        end = round(start + rng.uniform(0.5, 12.0), 3)
        text = "" if i % 7 == 0 else ("   " if i % 11 == 0 else f"fala {i}")
        segments.append({"start": start, "end": end, "text": text})
        t = max(t, start + rng.uniform(0.5, 5.0))
    rng.shuffle(segments)

    hype = []
    for _ in range(80):
        hs = round(rng.uniform(0.0, t + 20.0), 2)
        hype.append({"start": hs, "end": round(hs + 5.0, 2), "score": rng.randint(0, 100)})
    rng.shuffle(hype)

    highlights = []
    for i in range(60):
        hs = round(rng.uniform(0.0, t + 10.0), 2)
        he = round(hs + rng.choice([3.0, 8.0, 30.0, 90.0, 210.0]), 2)
        highlights.append(_h(hs, he) | {"title": f"destaque {i}"})

    duration = t + 30.0
    data_indexed = {
        "segments": copy.deepcopy(segments),
        "hype_scores": copy.deepcopy(hype),
        "highlights": copy.deepcopy(highlights),
    }
    log_indexed = check_highlights(data_indexed, duration)

    expected_kept = []
    expected_log = []
    for h in highlights:
        new_h, why = _linear_refine_highlight(copy.deepcopy(h), segments, hype, duration)
        title = h.get("title", "Melhor momento")
        if new_h is None:
            expected_log.append(f'[DESTAQUES] Descartado "{title}": {why}.')
            continue
        if new_h.get("adjust_note"):
            flag = " (marcado para revisão)" if new_h.get("needs_review") else ""
            expected_log.append(f'[DESTAQUES] "{title}": {new_h["adjust_note"]}{flag}.')
        expected_kept.append(new_h)
    expected_kept.sort(key=lambda x: x["start"])

    assert data_indexed["highlights"] == expected_kept
    assert log_indexed == expected_log


def test_regressao_check_highlights_indexa_uma_vez_sem_reordenar_por_destaque(monkeypatch):
    # Falha sem a indexação: _suggest_length rodava sorted() por destaque e não havia _SegmentIndex reutilizado.
    segs = [{"start": float(i * 4.0), "end": float(i * 4.0 + 3.0), "text": f"frase {i}"} for i in range(300)]
    hype = [{"start": float(t), "end": float(t + 5.0), "score": 80 if t % 20 == 0 else 20} for t in range(0, 1200, 5)]
    # Mix de destaques curtos e longos que acionam suggest_length em todos os itens
    highlights = [
        _h(float(i * 40), float(i * 40 + (4.0 if i % 2 == 0 else 220.0))) | {"title": f"h{i}"} for i in range(25)
    ]

    index_builds = 0
    orig_cls = highlight_check._SegmentIndex

    class CountingIndex(orig_cls):
        def __init__(self, *args, **kwargs):
            nonlocal index_builds
            index_builds += 1
            super().__init__(*args, **kwargs)

    sorted_calls = 0
    real_sorted = builtins.sorted

    def counting_sorted(*args, **kwargs):
        nonlocal sorted_calls
        sorted_calls += 1
        return real_sorted(*args, **kwargs)

    monkeypatch.setattr(highlight_check, "_SegmentIndex", CountingIndex)
    monkeypatch.setattr(highlight_check, "sorted", counting_sorted, raising=False)

    data = {"segments": segs, "hype_scores": hype, "highlights": highlights}
    check_highlights(data, 1200.0)

    assert index_builds == 1
    assert sorted_calls == 0


@pytest.mark.benchmark
def test_benchmark_pipeline_destaques_8k_segmentos():
    n_segs = 8000
    n_highlights = 40
    segs = [{"start": float(i * 3.0), "end": float(i * 3.0 + 2.5), "text": f"frase {i}"} for i in range(n_segs)]
    dur = float(n_segs * 3.0)
    hype = [{"start": float(t), "end": float(t + 5.0), "score": (t * 7) % 101} for t in range(0, int(dur), 5)]
    step = dur / (n_highlights + 1)
    base_hls = [
        {
            "start": step * (i + 1),
            "end": step * (i + 1) + (5.0 if i % 4 == 0 else 220.0 if i % 4 == 1 else 45.0),
            "score": 80,
            "title": f"h{i}",
        }
        for i in range(n_highlights)
    ]

    times_ms = []
    for _ in range(7):
        data = {"segments": segs, "hype_scores": hype, "highlights": [dict(h) for h in base_hls]}
        t0 = time.perf_counter()
        check_highlights(data, dur)
        rank_highlights(data)
        times_ms.append((time.perf_counter() - t0) * 1000.0)

    assert statistics.median(times_ms) < 15.0
