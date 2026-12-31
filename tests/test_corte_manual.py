"""Auditoria 09/12: o corte manual ganha as mesmas proteções do corte em lote."""

import uuid

from fastapi.testclient import TestClient

import app.lossless_media as lm
import app.routers.media as media
from app import cut_batch
from app.database import get_connection
from app.main import app, API_AUTH_TOKEN

client = TestClient(app, raise_server_exceptions=False)
H = {"X-Banido-Token": API_AUTH_TOKEN}


def _video(tmp_path, criar_arquivo=True):
    nome = f"corte_{uuid.uuid4().hex[:8]}.mkv"
    arq = tmp_path / nome
    if criar_arquivo:
        arq.write_bytes(b"x")
    conn = get_connection()
    conn.execute(
        "INSERT INTO videos (filename, file_path, status, file_size_bytes, duration_sec) VALUES (?, ?, 'completed', ?, ?)",
        (nome, str(arq), 10 * 1024**3, 3600.0),
    )
    conn.commit()
    vid = conn.execute("SELECT id FROM videos WHERE filename=?", (nome,)).fetchone()[0]
    conn.close()
    return vid


def _cortar(vid, inicio, fim):
    return client.post("/api/cut", headers=H, json={"video_id": vid, "start_sec": inicio, "end_sec": fim, "title": "T"})


def test_fim_antes_do_inicio_da_400(tmp_path, monkeypatch):
    monkeypatch.setattr(media, "export_lossless_highlight", lambda *a, **k: {"success": True})
    vid = _video(tmp_path)
    assert _cortar(vid, 50, 50).status_code == 400
    assert _cortar(vid, 50, 10).status_code == 400
    assert _cortar(vid, -5, 10).status_code == 400


def test_tempo_infinito_e_recusado(tmp_path):
    vid = _video(tmp_path)
    r = client.post(
        "/api/cut",
        headers=H,
        content=f'{{"video_id": {vid}, "start_sec": 0, "end_sec": Infinity, "title": "T"}}',
    )
    assert r.status_code == 422


def test_arquivo_sumido_da_404(tmp_path):
    vid = _video(tmp_path, criar_arquivo=False)
    assert _cortar(vid, 0, 30).status_code == 404


def test_sem_espaco_no_disco_da_409(tmp_path, monkeypatch):
    chamado = []
    monkeypatch.setattr(media, "export_lossless_highlight", lambda *a, **k: chamado.append(1) or {"success": True})
    monkeypatch.setattr(cut_batch, "free_bytes", lambda d: 100 * 1024**2)  # 100 MB livres
    vid = _video(tmp_path)
    r = _cortar(vid, 0, 1800)  # meia hora de um vídeo de 10 GB/h
    assert r.status_code == 409 and "Espaço insuficiente" in r.json()["detail"]
    assert chamado == []


def test_corte_normal_continua_funcionando(tmp_path, monkeypatch):
    monkeypatch.setattr(media, "export_lossless_highlight", lambda *a, **k: {"success": True, "filename": "c.mkv"})
    monkeypatch.setattr(cut_batch, "free_bytes", lambda d: None)
    vid = _video(tmp_path)
    r = _cortar(vid, 10, 40)
    assert r.status_code == 200 and r.json()["filename"] == "c.mkv"


def test_ffmpeg_ausente_vira_mensagem_clara(tmp_path, monkeypatch):
    def _sem_ffmpeg(*a, **k):
        raise FileNotFoundError("ffmpeg")

    monkeypatch.setattr(lm.subprocess, "run", _sem_ffmpeg)
    monkeypatch.setattr(lm, "CLIPS_DIR", tmp_path / "cortes")
    res = lm.export_lossless_highlight(tmp_path / "x.mkv", 0, 10, "T")
    assert res["success"] is False and "FFmpeg" in res["error"]
