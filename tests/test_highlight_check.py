"""B2: conferir destaques contra a fala."""

from app.ai.highlight_check import check_highlights, refine_highlight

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
