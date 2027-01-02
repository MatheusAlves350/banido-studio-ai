"""B3: ranking híbrido de destaques."""

import copy
import random

from app.ai import ranking
from app.ai.ranking import _HypeIndex, get_weights, rank_highlights, telemetry_score

HYPE = [
    {"start": 100.0, "end": 105.0, "score": 90},
    {"start": 105.0, "end": 110.0, "score": 40},
    {"start": 500, "end": 505, "score": 20},
]


def _d(score=80, start=100.0, end=120.0):
    return {"hype_scores": HYPE, "highlights": [{"start": start, "end": end, "score": score, "title": "t"}]}


def test_telemetria_pega_o_maior_pico_do_trecho():
    assert telemetry_score(100, 120, HYPE) == 90
    assert telemetry_score(300, 320, HYPE) == 0


def test_nota_final_60_40_guarda_as_duas_notas(monkeypatch):
    monkeypatch.delenv(ranking.ENV_WEIGHT_AI, raising=False)
    monkeypatch.delenv(ranking.ENV_WEIGHT_TEL, raising=False)
    d = _d(80)
    rank_highlights(d)
    h = d["highlights"][0]
    assert (h["score_ai"], h["score_hype"]) == (80, 90)
    assert h["score"] == round(0.6 * 80 + 0.4 * 90)  # 84, com pico: sem penalidade


def test_sem_pico_leva_penalidade_leve_mas_nao_sai():
    d = _d(80, start=300.0, end=320.0)
    rank_highlights(d)
    assert d["highlights"][0]["score"] == round(0.6 * 80 + 0.4 * 0 - 5)  # 43


def test_nao_recalcula_em_cima_da_nota_final():
    d = _d(80)
    rank_highlights(d)
    primeira = d["highlights"][0]["score"]
    rank_highlights(d)
    assert d["highlights"][0]["score"] == primeira and d["highlights"][0]["score_ai"] == 80


def test_pesos_configuraveis_e_invalidos(monkeypatch):
    monkeypatch.setenv(ranking.ENV_WEIGHT_AI, "100")
    monkeypatch.setenv(ranking.ENV_WEIGHT_TEL, "0")
    assert get_weights() == (1.0, 0.0)
    monkeypatch.setenv(ranking.ENV_WEIGHT_AI, "0")
    assert get_weights() == (0.6, 0.4)
    monkeypatch.setenv(ranking.ENV_WEIGHT_AI, "abc")
    monkeypatch.setenv(ranking.ENV_WEIGHT_TEL, "50")
    assert round(get_weights()[1], 3) == round(50 / 110, 3)


def test_sem_telemetria_nao_mexe():
    d = {"hype_scores": [], "highlights": [{"start": 1, "end": 20, "score": 70}]}
    assert rank_highlights(d) == [] and d["highlights"][0]["score"] == 70


def test_hype_index_equivalencia_fora_de_ordem_sobrepostos_e_limites():
    hype = [
        {"start": 200.0, "end": 205.0, "score": 120},  # acima de 100 -> deve saturar em 100
        {"start": 10.0, "end": 15.0, "score": -20},  # negativo -> deve saturar em 0
        {"start": 50.0, "end": 150.0, "score": 77},  # janela longa sobreposta
        {"start": 60.0, "end": 65.0, "score": 40},
        {"start": 100.0, "end": 105.0, "score": 92},
        {"start": 105.0, "end": 110.0, "score": 88},
    ]
    idx = _HypeIndex(hype)

    intervals = [
        (0.0, 10.0),  # toca apenas na borda exata (end == start) -> 0
        (10.0, 15.0),  # negativo -> 0
        (15.0, 50.0),  # entre janelas -> 0
        (55.0, 58.0),  # dentro da janela longa [50, 150] -> 77
        (60.0, 65.0),  # janela longa (77) + curta (40) -> 77
        (100.0, 105.0),  # janela longa (77) + 92 -> 92
        (105.0, 106.0),  # toca [105, 110] (88) e [50, 150] (77), não [100, 105] -> 88
        (150.0, 200.0),  # bordas exatas -> 0
        (200.0, 205.0),  # > 100 -> 100
        (100.0, 100.0),  # intervalo vazio
    ]
    for start, end in intervals:
        assert idx.telemetry_score(start, end) == telemetry_score(start, end, hype)


def test_rank_highlights_equivalencia_aleatoria_com_telemetry_score():
    rng = random.Random(123)
    hype = []
    for _ in range(150):
        s = round(rng.uniform(0.0, 600.0), 2)
        e = round(s + rng.uniform(1.0, 25.0), 2)
        hype.append({"start": s, "end": e, "score": rng.randint(-10, 115)})

    highlights = [
        {
            "start": round(rng.uniform(0.0, 600.0), 2),
            "end": round(rng.uniform(0.0, 620.0), 2),
            "score": rng.randint(10, 100),
            "title": f"m{i}",
        }
        for i in range(60)
    ]

    d = {"hype_scores": hype, "highlights": copy.deepcopy(highlights)}
    log = rank_highlights(d)

    w_ai, w_tel = get_weights()
    for orig, ranked, line in zip(highlights, d["highlights"], log, strict=True):
        expected_tel = telemetry_score(float(orig["start"]), float(orig["end"]), hype)
        ai_score = int(orig["score"])
        final = w_ai * ai_score + w_tel * expected_tel
        if expected_tel < ranking.HYPE_PEAK:
            final -= ranking.NO_PEAK_PENALTY
        expected_final = int(round(max(0, min(100, final))))
        assert ranked["score_hype"] == expected_tel
        assert ranked["score_ai"] == ai_score
        assert ranked["score"] == expected_final
        assert (
            line == f'[DESTAQUES] "{orig["title"]}": nota {expected_final} (IA {ai_score}, risada/caos {expected_tel}).'
        )


def test_regressao_rank_highlights_usa_hype_index_sem_varredura_linear(monkeypatch):
    # Falha sem a indexação: rank_highlights chamava telemetry_score linear para cada destaque.
    hype = [{"start": float(t), "end": float(t + 5.0), "score": (t * 3) % 100} for t in range(0, 1000, 5)]
    highlights = [{"start": float(i * 30), "end": float(i * 30 + 20), "score": 80, "title": f"h{i}"} for i in range(25)]

    index_builds = 0
    orig_cls = ranking._HypeIndex

    class CountingHypeIndex(orig_cls):
        def __init__(self, *args, **kwargs):
            nonlocal index_builds
            index_builds += 1
            super().__init__(*args, **kwargs)

    def _fail_linear(*_args, **_kwargs):
        raise AssertionError("rank_highlights não deve chamar telemetry_score linear por destaque")

    monkeypatch.setattr(ranking, "_HypeIndex", CountingHypeIndex)
    monkeypatch.setattr(ranking, "telemetry_score", _fail_linear)

    d = {"hype_scores": hype, "highlights": highlights}
    log = rank_highlights(d)

    assert index_builds == 1
    assert len(log) == len(highlights)
