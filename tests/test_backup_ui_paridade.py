"""Testes de paridade da aba Backup com as rotas de seletor de pasta e reinício."""

import re
import sqlite3
from pathlib import Path

import pytest

import app.backup as bk
import app.database as db

RAIZ = Path(__file__).resolve().parent.parent
INDEX_HTML = RAIZ / "app" / "static" / "index.html"
BACKUP_JS = RAIZ / "app" / "static" / "backup.js"


@pytest.fixture
def ambiente_backup(tmp_path, monkeypatch):
    base = tmp_path / "base"
    voices = base / "vozes_amigos"
    (voices / "Ana").mkdir(parents=True)
    (voices / "Ana" / "embedding.npy").write_bytes(b"NPY-ANA")
    dbdir = base / "database"
    dbdir.mkdir()
    for alvo in (db, bk.config):
        monkeypatch.setattr(alvo, "DB_PATH", dbdir / "banido_studio.db")
        monkeypatch.setattr(alvo, "SETTINGS_JSON_PATH", dbdir / "settings.json")
    monkeypatch.setattr(db, "LOGS_DIR", dbdir / "logs")
    monkeypatch.setattr(bk.config, "BASE_DIR", base)
    monkeypatch.setattr(bk.config, "VOICE_BANK_DIR", voices)
    (dbdir / "logs").mkdir()
    db.init_db()
    conn = sqlite3.connect(str(dbdir / "banido_studio.db"))
    conn.execute("INSERT INTO videos (filename, file_path, size_gb) VALUES ('a.mkv', 'x', 1.0)")
    conn.commit()
    conn.close()
    return {"base": base, "voices": voices, "db": dbdir / "banido_studio.db"}


def _client_e_headers():
    from fastapi.testclient import TestClient

    import app.main as m

    client = TestClient(m.app)
    token = re.search(r'<meta name="banido-token" content="([^"]+)">', client.get("/").text).group(1)
    return client, {"X-Banido-Token": token}


def test_can_pick_folder_segue_criterio_windows_local(monkeypatch):
    import app.routers.backup as rb

    monkeypatch.setattr(rb.os, "name", "nt")
    monkeypatch.setattr(rb, "SERVER_HOST", "127.0.0.1")
    assert rb._can_pick_folder() is True

    monkeypatch.setattr(rb, "SERVER_HOST", "0.0.0.0")
    assert rb._can_pick_folder() is False

    monkeypatch.setattr(rb.os, "name", "posix")
    monkeypatch.setattr(rb, "SERVER_HOST", "127.0.0.1")
    assert rb._can_pick_folder() is False


def test_backup_status_expoe_can_pick_folder_e_restart_supported(ambiente_backup, monkeypatch):
    import app.routers.backup as rb

    client, h = _client_e_headers()

    st = client.get("/api/backup/status", headers=h).json()
    assert isinstance(st["can_pick_folder"], bool)
    assert isinstance(st["restart_supported"], bool)

    monkeypatch.setattr(rb, "_can_pick_folder", lambda: True)
    monkeypatch.setattr(rb.updater, "launched_by_launcher", lambda: True)
    st_win = client.get("/api/backup/status", headers=h).json()
    assert st_win["can_pick_folder"] is True
    assert st_win["restart_supported"] is True

    monkeypatch.setattr(rb, "_can_pick_folder", lambda: False)
    monkeypatch.setattr(rb.updater, "launched_by_launcher", lambda: False)
    st_manual = client.get("/api/backup/status", headers=h).json()
    assert st_manual["can_pick_folder"] is False
    assert st_manual["restart_supported"] is False


def test_backup_restore_retorna_restart_supported(ambiente_backup, monkeypatch):
    import app.routers.backup as rb

    client, h = _client_e_headers()
    z = bk.create_backup()

    monkeypatch.setattr(rb.updater, "launched_by_launcher", lambda: True)
    r_launcher = client.post("/api/backup/restore", json={"name": z.name}, headers=h)
    assert r_launcher.status_code == 200
    assert r_launcher.json()["restart_supported"] is True

    monkeypatch.setattr(rb.updater, "launched_by_launcher", lambda: False)
    r_manual = client.post("/api/backup/restore", json={"name": z.name}, headers=h)
    assert r_manual.status_code == 200
    assert r_manual.json()["restart_supported"] is False


def test_index_html_tem_botao_escolher_pasta_em_setup_row():
    html = INDEX_HTML.read_text(encoding="utf-8")
    m = re.search(
        r'<div class="setup-row">.*?id="backup-folder-input".*?id="backup-pick-folder".*?</div>',
        html,
        re.DOTALL,
    )
    assert m is not None, "#backup-pick-folder deve estar dentro de .setup-row ao lado de #backup-folder-input"
    bloco = m.group(0)
    assert "hidden" in bloco
    assert "Escolher pasta..." in bloco


def _extrair_blocos_catch(js_src: str) -> list[str]:
    blocos: list[str] = []
    for m in re.finditer(r"\bcatch\s*\([^)]*\)\s*\{", js_src):
        pos = m.end()
        depth = 1
        while pos < len(js_src) and depth > 0:
            ch = js_src[pos]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            pos += 1
        blocos.append(js_src[m.end() : pos - 1])
    return blocos


def test_backup_js_usa_format_api_error_em_todos_os_catch():
    src = BACKUP_JS.read_text(encoding="utf-8")
    blocos = _extrair_blocos_catch(src)
    assert len(blocos) >= 7, f"Esperado ao menos 7 blocos catch em backup.js, encontrados {len(blocos)}"
    for i, bloco in enumerate(blocos, start=1):
        assert "formatApiError(" in bloco, f"Bloco catch #{i} em backup.js não usa formatApiError():\n{bloco}"
    assert "e.message" not in src, "backup.js não deve concatenar e.message diretamente"
