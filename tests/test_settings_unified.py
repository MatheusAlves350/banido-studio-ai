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


def test_settings_modal_shortcuts_and_single_notify_request():
    script = r"""
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const staticDir = process.argv[2];

function makeClassList() {
    const set = new Set();
    return {
        add: (...cls) => cls.forEach((c) => set.add(c)),
        remove: (...cls) => cls.forEach((c) => set.delete(c)),
        toggle: (c, force) => {
            if (force === undefined) {
                if (set.has(c)) { set.delete(c); return false; }
                set.add(c); return true;
            }
            if (force) set.add(c); else set.delete(c);
            return Boolean(force);
        },
        contains: (c) => set.has(c),
    };
}

function makeEl(tag, id = "") {
    const attrs = new Map();
    const listeners = new Map();
    const el = {
        tagName: String(tag || "div").toUpperCase(),
        id,
        className: "",
        dataset: {},
        style: {},
        hidden: false,
        disabled: false,
        open: false,
        value: "",
        innerText: "",
        textContent: "",
        innerHTML: "",
        placeholder: "",
        scrollTop: 0,
        children: [],
        classList: makeClassList(),
        setAttribute(k, v) { attrs.set(k, String(v)); },
        getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
        hasAttribute(k) { return attrs.has(k); },
        removeAttribute(k) { attrs.delete(k); },
        addEventListener(ev, fn) {
            if (!listeners.has(ev)) listeners.set(ev, []);
            listeners.get(ev).push(fn);
        },
        dispatchEvent(ev) {
            const list = listeners.get(ev.type) || [];
            for (const fn of list) fn(ev);
        },
        click() {
            this.dispatchEvent({ type: "click", currentTarget: this, target: this, preventDefault() {} });
        },
        appendChild(child) {
            this.children.push(child);
            if (child.id) elementsById.set(child.id, child);
            return child;
        },
        replaceChildren(...nodes) {
            this.children = [];
            for (const n of nodes) this.appendChild(n);
        },
        querySelectorAll(sel) {
            const out = [];
            const walk = (node) => {
                for (const c of node.children || []) {
                    if (sel === ".settings-nav-item[data-settings-tab]" && c.dataset && c.dataset.settingsTab) {
                        out.push(c);
                    } else if (sel === ".setup-action" && String(c.className || "").includes("setup-action")) {
                        out.push(c);
                    }
                    walk(c);
                }
            };
            walk(this);
            return out;
        },
        querySelector(sel) {
            return this.querySelectorAll(sel)[0] || null;
        },
        focus() {},
        scrollIntoView() {},
    };
    if (id) elementsById.set(id, el);
    return el;
}

const elementsById = new Map();
const docListeners = new Map();

const settingsModal = makeEl("dialog", "settings-modal");
const tabIds = ["general", "notify", "env", "backup"];
const tabButtons = {};
const tabPanels = {};
for (const tabId of tabIds) {
    const btn = makeEl("button", `settings-tab-${tabId}`);
    btn.className = "settings-nav-item";
    btn.dataset.settingsTab = tabId;
    btn.setAttribute("aria-controls", `settings-panel-${tabId}`);
    btn.setAttribute("aria-selected", tabId === "general" ? "true" : "false");
    settingsModal.appendChild(btn);
    tabButtons[tabId] = btn;

    const panel = makeEl("section", `settings-panel-${tabId}`);
    panel.hidden = tabId !== "general";
    settingsModal.appendChild(panel);
    tabPanels[tabId] = panel;
}

const contentPane = makeEl("div", "settings-content-pane");
const globalFeedback = makeEl("div", "settings-global-feedback");
const saveBtn = makeEl("button", "btn-save-settings");
const discardBtn = makeEl("button", "btn-discard-settings");
const dirtySummary = makeEl("div", "settings-dirty-summary");
const restartNotice = makeEl("div", "settings-restart-notice");
const btnOpenSettings = makeEl("button", "btn-open-settings");
const btnCloseSettings = makeEl("button", "btn-close-settings");
makeEl("input", "input-google-key");
makeEl("input", "input-nvidia-key");
makeEl("select", "select-google-default-model");
makeEl("select", "select-nvidia-default-model");
makeEl("div", "google-key-feedback");
makeEl("div", "nvidia-key-feedback");
makeEl("button", "btn-test-google-key");
makeEl("button", "btn-test-nvidia-key");

makeEl("input", "input-discord-webhook");
makeEl("div", "discord-webhook-feedback");
makeEl("button", "btn-clear-discord-webhook");
makeEl("button", "btn-test-notify");

makeEl("div", "error-title");
makeEl("div", "error-msg");
makeEl("div", "error-todo");
makeEl("div", "error-tech");
makeEl("div", "error-tech-text");
const errorCtxWrap = makeEl("div", "error-contextual-actions");
makeEl("button", "btn-retry-now");

makeEl("section", "setup-check");
const setupItems = makeEl("ul", "setup-items");
makeEl("div", "setup-summary");
makeEl("button", "btn-setup-recheck");

global.window = global;
global.HTMLElement = function HTMLElement() {};
global.HTMLElement.prototype = {};
global.document = {
    getElementById: (id) => elementsById.get(id) || null,
    createElement: (tag) => makeEl(tag),
    querySelector: (sel) => {
        if (sel === ".setup-check") return elementsById.get("setup-check");
        return null;
    },
    querySelectorAll: (sel) => {
        if (sel === "#settings-modal .settings-nav-item[data-settings-tab]") {
            return tabIds.map((t) => tabButtons[t]);
        }
        return [];
    },
    addEventListener: (ev, fn) => {
        if (!docListeners.has(ev)) docListeners.set(ev, []);
        docListeners.get(ev).push(fn);
    },
};

global.GOOGLE_MODELS = [{ id: "gemini-2.5-flash", label: "Gemini 2.5 Flash" }];
global.NVIDIA_MODELS = [{ id: "meta/llama", label: "Llama" }];
global.loadModelCatalog = async () => {};
global.populateModelSelect = () => {};
global.syncSeparateTracksCheckbox = () => {};
global.dismissToast = () => {};
global.escapeHtml = (s) => String(s ?? "");
global.formatApiError = (e, fallback = "") => String(e?.message || fallback || "erro");
global.createStatusIndicator = () => null;
global.showInlineFeedback = (id, msg) => {
    const el = elementsById.get(id);
    if (el) el.textContent = msg || "";
};
global.openDialogModal = (modal) => {
    modal.open = true;
};
global.closeDialog = (modal) => {
    modal.open = false;
};

const apiCalls = [];
global.apiJson = async (url) => {
    apiCalls.push(url);
    if (url === "/api/settings") {
        return {
            google_api_key_set: true,
            nvidia_api_key_set: false,
            google_default_model: "gemini-2.5-flash",
            nvidia_default_model: "meta/llama",
            separate_tracks_default: false,
        };
    }
    if (url === "/api/notify") {
        return { has_discord_webhook: false, discord_webhook_masked: "" };
    }
    if (url === "/api/setup/check") {
        return {
            errors: 1,
            items: [
                {
                    id: "obs_folder",
                    status: "warn",
                    title: "Pasta do OBS",
                    detail: "Pasta não encontrada",
                    fix: "Ajuste a pasta do OBS.",
                    action: "open-env-settings",
                },
                {
                    id: "ai_key",
                    status: "error",
                    title: "Chave de IA",
                    detail: "Chave ausente",
                    fix: "Informe a chave de IA.",
                    action: "open-settings",
                },
            ],
        };
    }
    return {};
};

let glossaryLoadCount = 0;
let envLoadCount = 0;
let backupLoadCount = 0;

global.window.BanidoGlossarySettings = {
    load: async () => { glossaryLoadCount += 1; },
    getDirtyCount: () => 0,
    reset: () => {},
};
// BanidoEnvSettings não exporta open() após a unificação do diálogo
global.window.BanidoEnvSettings = {
    load: async () => { envLoadCount += 1; },
    getDirtyCount: () => 0,
    reset: () => {},
};
global.window.BanidoBackupSettings = {
    load: async () => { backupLoadCount += 1; },
    getDirtyCount: () => 0,
    reset: () => {},
};

function loadScript(relPath) {
    const fullPath = path.join(staticDir, relPath);
    vm.runInThisContext(fs.readFileSync(fullPath, "utf8"), { filename: fullPath });
}

loadScript(path.join("js", "settings.js"));
loadScript(path.join("js", "videos.js"));
loadScript("guide.js");
loadScript("avisos.js");
loadScript(path.join("js", "events.js"));

// Dispara DOMContentLoaded (avisos.js e guide.js) e listeners de settings (events.js)
for (const fn of docListeners.get("DOMContentLoaded") || []) fn();
_setupSettingsListeners();

const flush = () => new Promise((resolve) => setImmediate(resolve));

(async () => {
    // 1) switchSettingsTab com tabId inválido volta para "general" em vez de ocultar todos os painéis
    switchSettingsTab("env");
    assert.strictEqual(tabPanels.env.hidden, false);
    assert.strictEqual(tabPanels.general.hidden, true);

    switchSettingsTab("invalida");
    assert.strictEqual(tabButtons.general.getAttribute("aria-selected"), "true");
    assert.strictEqual(tabPanels.general.hidden, false);
    assert.strictEqual(tabPanels.notify.hidden, true);
    assert.strictEqual(tabPanels.env.hidden, true);
    assert.strictEqual(tabPanels.backup.hidden, true);

    // 2) #btn-err-open-settings após salvar .env sem reinício abre "general", limpa feedback,
    // restaura #btn-save-settings e carrega todos os módulos
    switchSettingsTab("env");
    saveBtn.hidden = true;
    saveBtn.disabled = true;
    globalFeedback.textContent = "Alterações salvas. Feche a janela do programa...";
    apiCalls.length = 0;
    glossaryLoadCount = 0;
    envLoadCount = 0;
    backupLoadCount = 0;

    showFriendlyError("Chave de IA inválida", {
        error_info: {
            code: "chave_ia_invalida",
            what: "A chave foi recusada.",
            todo: "Atualize a chave nas configurações.",
        },
    });
    const errOpenBtn = elementsById.get("btn-err-open-settings");
    assert.ok(errOpenBtn, "#btn-err-open-settings deve ser criado no cartão de erro");
    errOpenBtn.click();
    await flush();

    assert.strictEqual(settingsModal.open, true);
    assert.strictEqual(tabPanels.general.hidden, false, "Deve abrir na aba general");
    assert.strictEqual(tabPanels.env.hidden, true);
    assert.strictEqual(globalFeedback.textContent, "", "Deve limpar #settings-global-feedback");
    assert.strictEqual(saveBtn.hidden, false, "Deve restaurar #btn-save-settings visível");
    assert.strictEqual(saveBtn.disabled, false);
    assert.ok(apiCalls.includes("/api/settings"), "Deve carregar /api/settings");
    assert.ok(apiCalls.includes("/api/notify"), "Deve carregar /api/notify");
    assert.strictEqual(glossaryLoadCount, 1, "Deve carregar BanidoGlossarySettings");
    assert.strictEqual(envLoadCount, 1, "Deve carregar BanidoEnvSettings");
    assert.strictEqual(backupLoadCount, 1, "Deve carregar BanidoBackupSettings");

    // 3) guide.js: open-env-settings abre aba "env" com rótulo atualizado e dados carregados
    apiCalls.length = 0;
    glossaryLoadCount = 0;
    envLoadCount = 0;
    backupLoadCount = 0;
    await window.BanidoGuide.loadSetupCheck();

    const setupButtons = setupItems.querySelectorAll(".setup-action");
    const envActionBtn = setupButtons.find((b) => b.dataset.action === "open-env-settings");
    const generalActionBtn = setupButtons.find((b) => b.dataset.action === "open-settings");
    assert.ok(envActionBtn, "Botão open-env-settings deve ser renderizado");
    assert.ok(generalActionBtn, "Botão open-settings deve ser renderizado");
    assert.strictEqual(envActionBtn.textContent, "Abrir Pastas e Transcrição");

    envActionBtn.click();
    await flush();
    assert.strictEqual(tabPanels.env.hidden, false, "open-env-settings deve abrir aba env");
    assert.strictEqual(tabPanels.general.hidden, true);
    assert.strictEqual(envLoadCount, 1, "open-env-settings deve carregar BanidoEnvSettings");

    generalActionBtn.click();
    await flush();
    assert.strictEqual(tabPanels.general.hidden, false, "open-settings deve abrir aba general");
    assert.strictEqual(tabPanels.env.hidden, true);

    // 4) #btn-open-settings dispara exatamente uma chamada GET /api/notify
    apiCalls.length = 0;
    btnOpenSettings.click();
    await flush();
    const notifyCalls = apiCalls.filter((u) => u === "/api/notify").length;
    assert.strictEqual(notifyCalls, 1, `Esperava 1 chamada a /api/notify, obteve ${notifyCalls}`);

    console.log("OK");
})().catch((err) => {
    console.error(err);
    process.exit(1);
});
"""
    res = subprocess.run(
        ["node", "-", str(STATIC)],
        input=script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert res.returncode == 0, f"Node falhou:\nstdout={res.stdout}\nstderr={res.stderr}"
    assert "OK" in res.stdout
