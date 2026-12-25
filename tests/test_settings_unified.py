"""Testes do diálogo unificado de configurações e da precedência de BANIDO_SEPARATE_TRACKS."""

import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from app import config
from app.main import API_AUTH_TOKEN, app

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "app" / "static"
AUTH_HEADERS = {"X-Banido-Token": API_AUTH_TOKEN}


def test_get_settings_exposes_separate_tracks_default(monkeypatch):
    client = TestClient(app)

    monkeypatch.setattr(config, "SEPARATE_TRACK_TRANSCRIPTION", True)
    r_true = client.get("/api/settings", headers=AUTH_HEADERS)
    assert r_true.status_code == 200
    assert r_true.json()["separate_tracks_default"] is True

    monkeypatch.setattr(config, "SEPARATE_TRACK_TRANSCRIPTION", False)
    r_false = client.get("/api/settings", headers=AUTH_HEADERS)
    assert r_false.status_code == 200
    assert r_false.json()["separate_tracks_default"] is False


def test_unified_settings_modal_html_and_removed_legacy_controls():
    html = (STATIC / "index.html").read_text(encoding="utf-8")

    # Quatro abas obrigatórias no diálogo unificado
    for tab_label in ("Geral e IA", "Avisos e Glossário", "Pastas e Transcrição", "Backup"):
        assert tab_label in html
    for panel_id in (
        'id="settings-panel-general"',
        'id="settings-panel-notify"',
        'id="settings-panel-env"',
        'id="settings-panel-backup"',
    ):
        assert panel_id in html

    # Controles legados de salvamento separado removidos do HTML
    for removed_id in (
        'id="btn-save-discord-webhook"',
        'id="btn-save-glossary"',
        'id="backup-folder-save"',
    ):
        assert removed_id not in html

    # Checkbox de faixas separadas não vem com atributo checked fixo
    assert '<input type="checkbox" id="chk-separate-tracks">' in html
    assert '<input type="checkbox" id="chk-separate-tracks" checked>' not in html

    # Botões legados de abertura de modais secundários removidos dos scripts
    assert "env-open" not in (STATIC / "env-settings.js").read_text(encoding="utf-8")
    assert "env-modal" not in (STATIC / "env-settings.js").read_text(encoding="utf-8")
    assert "setup-reopen" not in (STATIC / "setup.js").read_text(encoding="utf-8")
    assert "btn-open-backup" not in (STATIC / "backup.js").read_text(encoding="utf-8")
    assert "backup-modal" not in (STATIC / "backup.js").read_text(encoding="utf-8")


def test_separate_tracks_session_override_and_server_default_logic():
    events_js = (STATIC / "js" / "events.js").read_text(encoding="utf-8")
    script = (
        r"""
const assert = require("assert");
const store = new Map();
global.sessionStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
};
const chk = {
    checked: false,
    listeners: {},
    addEventListener(ev, fn) { this.listeners[ev] = fn; },
};
global.document = {
    getElementById: (id) => (id === "chk-separate-tracks" ? chk : null),
};
global.separateTracksServerDefault = null;
"""
        + events_js
        + r"""
// 1) Servidor com BANIDO_SEPARATE_TRACKS=0 -> checkbox desmarcado e payload envia null
global.separateTracksServerDefault = false;
syncSeparateTracksCheckbox(false);
assert.strictEqual(chk.checked, false);
assert.strictEqual(getSeparateTracksRequestValue(), null);

// 2) Usuário marca manualmente na sessão -> sobrescrita explícita envia true sem alterar padrão do servidor
chk.checked = true;
_writeSeparateTracksOverride(true);
assert.strictEqual(getSeparateTracksRequestValue(), true);
syncSeparateTracksCheckbox(false);
assert.strictEqual(chk.checked, true);

// 3) Usuário volta ao padrão do servidor -> limpa sobrescrita e volta a enviar null
chk.checked = false;
_writeSeparateTracksOverride(null);
assert.strictEqual(getSeparateTracksRequestValue(), null);

// 4) Servidor com BANIDO_SEPARATE_TRACKS=1 -> checkbox marcado e envia null
global.separateTracksServerDefault = true;
syncSeparateTracksCheckbox(true);
assert.strictEqual(chk.checked, true);
assert.strictEqual(getSeparateTracksRequestValue(), null);

// 5) Sobrescrita manual para false -> envia false
chk.checked = false;
_writeSeparateTracksOverride(false);
assert.strictEqual(getSeparateTracksRequestValue(), false);
console.log("OK");
"""
    )
    res = subprocess.run(
        ["node", "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert res.returncode == 0, f"Node falhou:\nstdout={res.stdout}\nstderr={res.stderr}"
    assert "OK" in res.stdout
