"""Auditoria 09/12: entradas estranhas devem virar 400/403, nunca erro 500."""

import uuid

from fastapi.testclient import TestClient

from app import security
from app.database import get_connection
from app.main import app, API_AUTH_TOKEN

client = TestClient(app, raise_server_exceptions=False)
H = {"X-Banido-Token": API_AUTH_TOKEN}


def test_token_com_acento_e_recusado_com_403():
    r = client.post("/api/queue/cancel", headers={"X-Banido-Token": "é".encode("latin-1")})
    assert r.status_code == 403


def test_token_certo_continua_valendo():
    r = client.get("/api/settings", headers=H)
    assert r.status_code == 200


def test_cookie_de_sessao_com_acento_e_invalido_sem_erro():
    assert security.is_valid_session("é") is False
    assert security.is_valid_session("") is False
    assert security.is_valid_session(None) is False
    tok = security.make_session_value()
    assert security.is_valid_session(tok) is True
    security.revoke_session(tok)
    assert security.is_valid_session(tok) is False
    assert security.is_valid_session("token-com-ação-inválido") is False
    expired = security.make_session_value(now=1.0)
    assert security.is_valid_session(expired, now=1.0 + security.SESSION_MAX_AGE_SEC + 1) is False


def _video_com_arquivo(tmp_path):
    nome = f"entrada_{uuid.uuid4().hex[:8]}.mkv"
    arq = tmp_path / nome
    arq.write_bytes(b"x")
    conn = get_connection()
    conn.execute("INSERT INTO videos (filename, file_path, status) VALUES (?, ?, 'completed')", (nome, str(arq)))
    conn.commit()
    vid = conn.execute("SELECT id FROM videos WHERE filename=?", (nome,)).fetchone()[0]
    conn.close()
    return vid


def test_previa_com_tempo_infinito_da_400(tmp_path):
    vid = _video_com_arquivo(tmp_path)
    for rota in ("/api/audio/preview", "/api/video/preview"):
        for qs in ("start=inf&end=10", "start=0&end=nan"):
            r = client.get(f"{rota}/{vid}?{qs}", headers=H)
            assert r.status_code == 400, (rota, qs, r.status_code)
