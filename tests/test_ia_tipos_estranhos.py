"""Auditoria 09/12: resposta da IA com tipos errados não pode derrubar a análise."""

import pytest

from app.ai.youtube import build_youtube_description, normalize_ai_data

ESTRANHOS = [123, True, 4.5, float("nan"), {"a": 1}, None]


@pytest.mark.parametrize("chave", ["chapters", "topics", "highlights"])
@pytest.mark.parametrize("valor", ESTRANHOS)
def test_lista_esperada_com_outro_tipo_vira_lista_vazia(chave, valor):
    data = {"main_game": "Jogo", "title_options": ["T"], "chapters": [], "topics": [], "highlights": []}
    data[chave] = valor
    out = normalize_ai_data(data, duration_sec=600.0)
    assert isinstance(out[chave], list)
    build_youtube_description(out)


def test_topics_em_texto_continua_aceito():
    out = normalize_ai_data({"topics": "Conversa sobre o jogo"}, duration_sec=600.0)
    assert out["topics"][0]["topic"] == "Conversa sobre o jogo"


def test_numeros_infinitos_da_ia_nao_quebram():
    data = {
        "chapters": [{"timestamp": float("inf"), "title": "X"}, {"timestamp": "00:00:00", "title": "Início"}],
        "highlights": [
            {"start": 10, "end": 40, "score": float("inf"), "title": "A"},
            {"start": float("inf"), "end": 40, "title": "B"},
            {"start": 50, "end": float("nan"), "title": "C"},
        ],
    }
    out = normalize_ai_data(data, duration_sec=600.0)
    a = [h for h in out["highlights"] if h["title"] == "A"][0]
    assert a["score"] == 85  # nota infinita volta para a nota padrão
    assert all(0 <= h["score"] <= 100 for h in out["highlights"])
    build_youtube_description(out)
