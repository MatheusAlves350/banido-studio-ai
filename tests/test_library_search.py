"""Testes da busca nas falas de toda a biblioteca (E7)."""

import json

import pytest

from app import database
from app.library_search import normalize_text, search_library


@pytest.fixture
def banco(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "busca.db")
    database.init_db()
    return tmp_path


def _video(video_id, nome, segmentos, missing=0, mtime=1.0):
    conn = database.get_connection()
    conn.execute(
        "INSERT INTO videos (id, filename, file_path, mtime, chosen_title, game_name, is_missing) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (video_id, nome, f"/x/{nome}", mtime, f"Título {video_id}", "Jogo", missing),
    )
    dados = {"segments": segmentos} if segmentos is not None else {"chapters": []}
    conn.execute("INSERT INTO video_data (video_id, data_json) VALUES (?, ?)", (video_id, json.dumps(dados)))
    conn.commit()
    conn.close()


def test_normalize_text_ignora_acento_e_caixa():
    assert normalize_text("AÇÃO  é Útil") == "acao  e util"


def test_acha_fala_sem_acento_e_informa_tempo_e_locutor(banco):
    _video(
        1,
        "a.mkv",
        [
            {"start": 3.0, "end": 5.0, "speaker": "Kaio", "text": "Vamos para a ação agora"},
            {"start": 9.5, "end": 11.0, "speaker": "Ana", "text": "Outra coisa"},
        ],
    )
    res = search_library("acao")
    assert len(res["results"]) == 1
    item = res["results"][0]
    assert (item["video_id"], item["start"], item["speaker"]) == (1, 3.0, "Kaio")
    assert "ação" in item["text"]


def test_varias_palavras_precisam_estar_na_mesma_fala(banco):
    _video(
        1,
        "a.mkv",
        [
            {"start": 1.0, "text": "o carro azul"},
            {"start": 2.0, "text": "azul"},
            {"start": 3.0, "text": "carro"},
        ],
    )
    assert [r["start"] for r in search_library("carro azul")["results"]] == [1.0]


def test_ignora_gravacao_ausente_sem_falas_e_dados_estranhos(banco):
    _video(1, "some.mkv", [{"start": 1.0, "text": "tesouro"}], missing=1)
    _video(2, "vazio.mkv", None)
    _video(3, "estranho.mkv", ["texto solto", {"start": "x", "text": "tesouro aqui"}, {"text": None}])
    res = search_library("tesouro")
    assert [(r["video_id"], r["start"]) for r in res["results"]] == [(3, 0.0)]


def test_consulta_curta_nao_busca(banco):
    _video(1, "a.mkv", [{"start": 1.0, "text": "a b c"}])
    assert search_library("a")["too_short"] is True
    assert search_library("   ")["results"] == []


def test_limites_por_gravacao_e_total(banco):
    _video(1, "a.mkv", [{"start": float(i), "text": "bola"} for i in range(30)], mtime=2.0)
    _video(2, "b.mkv", [{"start": float(i), "text": "bola"} for i in range(30)], mtime=1.0)
    por_video = search_library("bola", per_video=3)
    assert len(por_video["results"]) == 6
    total = search_library("bola", limit=5)
    assert len(total["results"]) == 5 and total["truncated"] is True


def test_rota_http(banco):
    from fastapi.testclient import TestClient

    from app.main import API_AUTH_TOKEN, app

    _video(1, "a.mkv", [{"start": 4.0, "speaker": "Kaio", "text": "Olá, mundo"}])
    cliente = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})
    resp = cliente.get("/api/library/search", params={"q": "ola"})
    assert resp.status_code == 200
    assert resp.json()["results"][0]["video_id"] == 1
