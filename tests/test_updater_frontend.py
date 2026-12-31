"""Testes comportamentais do frontend do atualizador (app/static/updater.js) em Node."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC_DIR = Path(__file__).resolve().parent.parent / "app" / "static"
JS_DIR = STATIC_DIR / "js"


def _run_node(script: str) -> dict:
    if not shutil.which("node"):
        pytest.skip("node ausente no ambiente")
    res = subprocess.run(
        ["node"],
        input=script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=30,
    )
    lines = [line for line in res.stdout.splitlines() if line.strip()]
    return json.loads(lines[-1])


_UPDATER_HARNESS_JS = r"""
function createUpdaterEnv() {
    let now = 0;
    let nextTimerId = 1;
    const timers = new Map();
    let setIntervalCalls = 0;

    function fakeSetTimeout(fn, delay = 0) {
        const id = nextTimerId++;
        timers.set(id, { id, fn, runAt: now + Math.max(0, Number(delay) || 0) });
        return id;
    }

    function fakeClearTimeout(id) {
        if (id != null) timers.delete(id);
    }

    function fakeSetInterval() {
        setIntervalCalls += 1;
        throw new Error("setInterval nao deve ser usado em updater.js");
    }

    function fakeClearInterval(id) {
        fakeClearTimeout(id);
    }

    async function flushMicrotasks(rounds = 15) {
        for (let i = 0; i < rounds; i++) {
            await Promise.resolve();
        }
    }

    async function advanceBy(ms) {
        const target = now + ms;
        while (true) {
            await flushMicrotasks();
            let next = null;
            for (const t of timers.values()) {
                if (t.runAt <= target && (!next || t.runAt < next.runAt || (t.runAt === next.runAt && t.id < next.id))) {
                    next = t;
                }
            }
            if (!next) break;
            timers.delete(next.id);
            now = next.runAt;
            next.fn();
            await flushMicrotasks();
        }
        now = target;
        await flushMicrotasks();
    }

    const docListeners = new Map();
    const elements = new Map();

    function makeEl(id = "", tag = "div") {
        const listeners = new Map();
        const attrs = new Map();
        const classes = new Set();
        const el = {
            id,
            tagName: tag.toUpperCase(),
            type: "",
            title: "",
            href: "",
            style: {},
            dataset: {},
            children: [],
            _innerHTML: "",
            textContent: "",
            disabled: false,
            hidden: false,
            open: false,
            scrollTop: 0,
            scrollHeight: 0,
            parentNode: null,
            className: "",
            classList: {
                add(...cs) { cs.forEach(c => classes.add(c)); },
                remove(...cs) { cs.forEach(c => classes.delete(c)); },
                contains(c) { return classes.has(c); },
            },
            get firstChild() { return el.children[0] || null; },
            get innerHTML() { return el._innerHTML; },
            set innerHTML(val) {
                el._innerHTML = String(val);
                // Registra subelementos com id presentes no HTML estático criado por buildDom()
                const idMatches = el._innerHTML.matchAll(/id="([^"]+)"/g);
                for (const m of idMatches) {
                    const childId = m[1];
                    if (!elements.has(childId)) {
                        const child = makeEl(childId, "div");
                        child.parentNode = el;
                        el.children.push(child);
                    }
                }
                if (el._innerHTML.includes("<strong>") && !el._strong) {
                    el._strong = makeEl("", "strong");
                }
            },
            setAttribute(k, v) { attrs.set(k, String(v)); },
            getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
            hasAttribute(k) { return attrs.has(k); },
            removeAttribute(k) {
                attrs.delete(k);
                if (k === "href") el.href = "";
            },
            addEventListener(type, fn) {
                if (!listeners.has(type)) listeners.set(type, []);
                listeners.get(type).push(fn);
            },
            dispatchEvent(ev) {
                (listeners.get(ev.type) || []).forEach(fn => fn(ev));
                return true;
            },
            click() {
                el.dispatchEvent({ type: "click" });
            },
            appendChild(child) {
                child.parentNode = el;
                if (child.id) elements.set(child.id, child);
                el.children.push(child);
                return child;
            },
            insertBefore(child, ref) {
                child.parentNode = el;
                if (child.id) elements.set(child.id, child);
                const idx = el.children.indexOf(ref);
                if (idx === -1) el.children.push(child);
                else el.children.splice(idx, 0, child);
                return child;
            },
            querySelector(sel) {
                if (sel === "strong") return el._strong || null;
                if (sel.startsWith("#")) return elements.get(sel.slice(1)) || null;
                return null;
            },
            showModal() { el.open = true; },
            close() { el.open = false; },
        };
        if (id) elements.set(id, el);
        return el;
    }

    const body = makeEl("body", "body");
    const sidebarFooter = makeEl("sidebar-footer", "div");
    const mainContent = makeEl("main-content", "div");

    const document = {
        hidden: false,
        body,
        getElementById(id) {
            return elements.get(id) || null;
        },
        createElement(tag) {
            return makeEl("", tag);
        },
        querySelector(sel) {
            if (sel === ".sidebar-footer") return sidebarFooter;
            if (sel === ".main-content") return mainContent;
            if (sel.startsWith("#")) return elements.get(sel.slice(1)) || null;
            return null;
        },
        addEventListener(type, fn) {
            if (!docListeners.has(type)) docListeners.set(type, []);
            docListeners.get(type).push(fn);
        },
        dispatchEvent(ev) {
            (docListeners.get(ev.type) || []).forEach(fn => fn(ev));
            return true;
        },
    };

    const feedbacks = [];
    const toasts = [];
    const waitCalls = [];

    function setHidden(hidden) {
        document.hidden = hidden;
        document.dispatchEvent({ type: "visibilitychange" });
    }

    global.setTimeout = fakeSetTimeout;
    global.clearTimeout = fakeClearTimeout;
    global.setInterval = fakeSetInterval;
    global.clearInterval = fakeClearInterval;
    global.document = document;
    global.window = {};
    global.localStorage = { getItem: () => null, setItem: () => {} };
    global.escapeHtml = (s) => String(s ?? "");
    global.openDialogModal = (m) => { if (m) m.open = true; };
    global.closeDialog = (m) => { if (m) m.open = false; };
    global.confirmDialog = () => Promise.resolve(true);
    global.showInlineFeedback = (id, msg, kind) => {
        feedbacks.push({ id, msg, kind });
    };
    global.showToast = (msg, opts) => {
        toasts.push({ msg, opts });
    };
    global.waitForServerAndReload = (timeoutMs, onTimeout) => {
        waitCalls.push({ timeoutMs, onTimeout });
    };

    return {
        document,
        elements,
        feedbacks,
        toasts,
        waitCalls,
        setHidden,
        advanceBy,
        flushMicrotasks,
        getStats: () => ({ now, pendingTimers: timers.size, setIntervalCalls }),
    };
}
"""


def test_poll_progress_installed_network_drop_reconnects_without_red_error():
    api_js = (JS_DIR / "api.js").read_text(encoding="utf-8")
    updater_js = (STATIC_DIR / "updater.js").read_text(encoding="utf-8")

    script = (
        _UPDATER_HARNESS_JS
        + r"""
const env = createUpdaterEnv();
let progressCalls = 0;

const installedInfo = {
    repo: "MatheusAlves350/banido-studio-ai",
    repo_url: "https://github.com/MatheusAlves350/banido-studio-ai",
    checked_at: "2026-12-31 12:00:00",
    local: { mode: "installed", version: "0.1.0" },
    update_available: true,
    latest_version: "0.2.0",
    can_apply: true,
    commits: [],
    changes: ["Correção"],
    apply: { state: "idle", log: [] },
};

global.fetch = async (url, opts) => {
    if (url === "/api/update/status") {
        return { ok: true, status: 200, json: async () => ({ ...installedInfo }) };
    }
    if (url === "/api/update/apply" && opts && opts.method === "POST") {
        return { ok: true, status: 200, json: async () => ({ started: true, apply: { state: "running", log: ["Baixando..."] } }) };
    }
    if (url === "/api/update/progress") {
        progressCalls += 1;
        throw new TypeError("Failed to fetch");
    }
    return { ok: true, status: 200, json: async () => ({}) };
};
"""
        + "\n"
        + api_js
        + "\n"
        + updater_js
        + r"""
(async () => {
    env.document.dispatchEvent({ type: "DOMContentLoaded" });
    await env.advanceBy(2500);

    // Abre o modal e inicia atualização pelo instalador
    env.document.getElementById("upd-version-btn").click();
    await env.flushMicrotasks();
    env.document.getElementById("upd-apply").click();
    await env.flushMicrotasks();

    // Simula aba em segundo plano e servidor encerrando antes do último polling
    env.setHidden(true);
    await env.advanceBy(7500); // 5 tentativas x 1500ms

    const applyBtn = env.document.getElementById("upd-apply");
    const checkBtn = env.document.getElementById("upd-check");
    const banner = env.document.getElementById("upd-banner");
    const bannerTitle = banner.querySelector("strong").textContent;

    const afterDrop = {
        progressCalls,
        setIntervalCalls: env.getStats().setIntervalCalls,
        waitCalls: env.waitCalls.map(c => c.timeoutMs),
        applyDisabled: applyBtn.disabled,
        checkDisabled: checkBtn.disabled,
        bannerHidden: banner.hidden,
        bannerTitle,
        feedbacks: [...env.feedbacks],
        toasts: [...env.toasts],
    };

    // Após 2 minutos, deve exibir aviso progressivo com instalacao.log e Área de Trabalho
    await env.advanceBy(2 * 60 * 1000);
    const afterWarn = {
        feedbacks: [...env.feedbacks],
        bannerDetail: env.document.getElementById("upd-banner-detail").textContent,
    };

    console.log(JSON.stringify({ afterDrop, afterWarn }));
})();
"""
    )

    out = _run_node(script)
    drop = out["afterDrop"]
    assert drop["setIntervalCalls"] == 0
    assert drop["progressCalls"] == 5
    assert drop["waitCalls"] == [15 * 60 * 1000]
    assert drop["applyDisabled"] is True
    assert drop["checkDisabled"] is True
    assert drop["bannerHidden"] is False
    assert drop["bannerTitle"] == "Atualizando..."
    assert not any(f["msg"] and f["kind"] == "error" for f in drop["feedbacks"])
    assert any(f["kind"] == "info" and "servidor foi fechado" in f["msg"].lower() for f in drop["feedbacks"])
    assert drop["feedbacks"][-1]["kind"] == "info"
    assert not any(t["opts"] and t["opts"].get("kind") == "error" for t in drop["toasts"])

    warn = out["afterWarn"]
    assert any(
        f["kind"] == "warn" and "instalacao.log" in f["msg"] and "Área de Trabalho" in f["msg"]
        for f in warn["feedbacks"]
    )
    assert "instalacao.log" in warn["bannerDetail"]


def test_poll_progress_http_error_and_git_mode_keep_red_error():
    api_js = (JS_DIR / "api.js").read_text(encoding="utf-8")
    updater_js = (STATIC_DIR / "updater.js").read_text(encoding="utf-8")

    def _run_case(mode: str, error_kind: str) -> dict:
        script = (
            _UPDATER_HARNESS_JS
            + f"""
const env = createUpdaterEnv();
const mode = {json.dumps(mode)};
const errorKind = {json.dumps(error_kind)};

const infoPayload = {{
    repo: "MatheusAlves350/banido-studio-ai",
    repo_url: "https://github.com/MatheusAlves350/banido-studio-ai",
    checked_at: "2026-12-31 12:00:00",
    local: mode === "installed" ? {{ mode: "installed", version: "0.1.0" }} : {{ mode: "git", sha: "abc1234", date: "2026-12-31T10:00:00Z", subject: "base" }},
    update_available: true,
    latest_version: "0.2.0",
    behind: 1,
    can_apply: true,
    commits: [],
    apply: {{ state: "idle", log: [] }},
}};

global.fetch = async (url, opts) => {{
    if (url === "/api/update/status") {{
        return {{ ok: true, status: 200, json: async () => ({{ ...infoPayload }}) }};
    }}
    if (url === "/api/update/apply" && opts && opts.method === "POST") {{
        return {{ ok: true, status: 200, json: async () => ({{ started: true, apply: {{ state: "running", log: [] }} }}) }};
    }}
    if (url === "/api/update/progress") {{
        if (errorKind === "http") {{
            return {{ ok: false, status: 500, json: async () => ({{ detail: "Erro interno no atualizador" }}) }};
        }}
        throw new TypeError("Failed to fetch");
    }}
    return {{ ok: true, status: 200, json: async () => ({{}}) }};
}};
"""
            + "\n"
            + api_js
            + "\n"
            + updater_js
            + r"""
(async () => {
    env.document.dispatchEvent({ type: "DOMContentLoaded" });
    await env.advanceBy(2500);
    env.document.getElementById("upd-version-btn").click();
    await env.flushMicrotasks();
    env.document.getElementById("upd-apply").click();
    await env.flushMicrotasks();

    await env.advanceBy(7500);

    console.log(JSON.stringify({
        waitCalls: env.waitCalls.length,
        feedbacks: env.feedbacks,
        applyDisabled: env.document.getElementById("upd-apply").disabled,
        checkDisabled: env.document.getElementById("upd-check").disabled,
    }));
})();
"""
        )
        return _run_node(script)

    # Modo installed + erro HTTP 500 -> mantém erro vermelho e não reconecta
    http_case = _run_case("installed", "http")
    assert http_case["waitCalls"] == 0
    assert http_case["applyDisabled"] is False
    assert http_case["checkDisabled"] is False
    assert any(f["kind"] == "error" and "Erro interno no atualizador" in f["msg"] for f in http_case["feedbacks"])

    # Modo git + queda de rede -> mantém erro vermelho e não reconecta
    git_case = _run_case("git", "network")
    assert git_case["waitCalls"] == 0
    assert git_case["applyDisabled"] is False
    assert git_case["checkDisabled"] is False
    assert any(f["kind"] == "error" for f in git_case["feedbacks"])


def test_visibilitychange_triggers_immediate_poll_and_refresh_handles_installer_started():
    api_js = (JS_DIR / "api.js").read_text(encoding="utf-8")
    updater_js = (STATIC_DIR / "updater.js").read_text(encoding="utf-8")

    # Parte 1: visibilitychange dispara consulta imediata ao voltar a ficar visível
    script_vis = (
        _UPDATER_HARNESS_JS
        + r"""
const env = createUpdaterEnv();
let progressCalls = 0;

global.fetch = async (url, opts) => {
    if (url === "/api/update/status") {
        return {
            ok: true,
            status: 200,
            json: async () => ({
                repo: "MatheusAlves350/banido-studio-ai",
                local: { mode: "installed", version: "0.1.0" },
                update_available: true,
                can_apply: true,
                apply: { state: "idle", log: [] },
            }),
        };
    }
    if (url === "/api/update/apply" && opts && opts.method === "POST") {
        return { ok: true, status: 200, json: async () => ({ started: true, apply: { state: "running", log: [] } }) };
    }
    if (url === "/api/update/progress") {
        progressCalls += 1;
        return { ok: true, status: 200, json: async () => ({ state: "done", installer_started: true, log: ["Instalador aberto"] }) };
    }
    return { ok: true, status: 200, json: async () => ({}) };
};
"""
        + "\n"
        + api_js
        + "\n"
        + updater_js
        + r"""
(async () => {
    env.document.dispatchEvent({ type: "DOMContentLoaded" });
    await env.advanceBy(2500);
    env.document.getElementById("upd-version-btn").click();
    await env.flushMicrotasks();
    env.document.getElementById("upd-apply").click();
    await env.flushMicrotasks();

    // Aba oculta por 500ms (antes dos 1500ms do timer) -> nenhum poll ainda
    env.setHidden(true);
    await env.advanceBy(500);
    const beforeResume = progressCalls;

    // Volta a ficar visível -> consulta imediata sem esperar os 1000ms restantes
    env.setHidden(false);
    await env.flushMicrotasks();

    console.log(JSON.stringify({
        beforeResume,
        afterResume: progressCalls,
        waitCalls: env.waitCalls.map(c => c.timeoutMs),
    }));
})();
"""
    )
    out_vis = _run_node(script_vis)
    assert out_vis["beforeResume"] == 0
    assert out_vis["afterResume"] == 1
    assert out_vis["waitCalls"] == [15 * 60 * 1000]

    # Parte 2: refresh(false) com apply.state === "done" e installer_started === true aciona reconexão idempotente
    script_refresh = (
        _UPDATER_HARNESS_JS
        + r"""
const env = createUpdaterEnv();
let statusCalls = 0;

global.fetch = async (url) => {
    if (url === "/api/update/status") {
        statusCalls += 1;
        return {
            ok: true,
            status: 200,
            json: async () => ({
                repo: "MatheusAlves350/banido-studio-ai",
                local: { mode: "installed", version: "0.1.0" },
                update_available: true,
                can_apply: true,
                apply: { state: "done", installer_started: true, log: ["Abrindo instalador..."] },
            }),
        };
    }
    return { ok: true, status: 200, json: async () => ({}) };
};
"""
        + "\n"
        + api_js
        + "\n"
        + updater_js
        + r"""
(async () => {
    env.document.dispatchEvent({ type: "DOMContentLoaded" });
    await env.advanceBy(2500);

    // Reabrir o modal dispara refresh(false) de novo, mas não pode duplicar waitForServerAndReload
    env.document.getElementById("upd-version-btn").click();
    await env.flushMicrotasks();

    console.log(JSON.stringify({
        statusCalls,
        waitCalls: env.waitCalls.map(c => c.timeoutMs),
        checkDisabled: env.document.getElementById("upd-check").disabled,
        restartHidden: env.document.getElementById("upd-restart").hidden,
        bannerHidden: env.document.getElementById("upd-banner").hidden,
    }));
})();
"""
    )
    out_refresh = _run_node(script_refresh)
    assert out_refresh["statusCalls"] == 1
    assert out_refresh["waitCalls"] == [15 * 60 * 1000]
    assert out_refresh["checkDisabled"] is True
    assert out_refresh["restartHidden"] is True
    assert out_refresh["bannerHidden"] is False


def test_open_modal_before_initial_load_shows_loading_and_deduplicates_refresh():
    api_js = (JS_DIR / "api.js").read_text(encoding="utf-8")
    updater_js = (STATIC_DIR / "updater.js").read_text(encoding="utf-8")

    script = (
        _UPDATER_HARNESS_JS
        + r"""
const env = createUpdaterEnv();
let statusCalls = 0;
let resolveStatus = null;

global.fetch = (url) => {
    if (url === "/api/update/status") {
        statusCalls += 1;
        return new Promise((resolve) => {
            resolveStatus = () => resolve({
                ok: true,
                status: 200,
                json: async () => ({
                    repo: "MatheusAlves350/banido-studio-ai",
                    repo_url: "https://github.com/MatheusAlves350/banido-studio-ai",
                    checked_at: "2026-12-31 12:05:00",
                    local: { mode: "installed", version: "0.1.0" },
                    update_available: false,
                    reason: "Você já está na versão mais recente.",
                    can_apply: false,
                    commits: [],
                    apply: { state: "idle", log: [] },
                }),
            });
        });
    }
    return Promise.resolve({ ok: true, status: 200, json: async () => ({}) });
};
"""
        + "\n"
        + api_js
        + "\n"
        + updater_js
        + r"""
(async () => {
    env.document.dispatchEvent({ type: "DOMContentLoaded" });
    // Abre o modal imediatamente antes do timer inicial de 2500ms
    env.document.getElementById("upd-version-btn").click();
    await env.flushMicrotasks();

    const whileLoading = {
        statusCalls,
        localText: env.document.getElementById("upd-local").textContent,
        repoText: env.document.getElementById("upd-repo-link").textContent,
        repoHref: env.document.getElementById("upd-repo-link").href,
        checkedText: env.document.getElementById("upd-checked").textContent,
        summaryText: env.document.getElementById("upd-summary").textContent,
        checkDisabled: env.document.getElementById("upd-check").disabled,
        checkText: env.document.getElementById("upd-check").textContent,
    };

    // Avança 2500ms enquanto o primeiro refresh ainda está em voo -> deve deduplicar
    await env.advanceBy(2500);
    const statusCallsAfterTimer = statusCalls;

    // Resolve a primeira resposta
    resolveStatus();
    await env.flushMicrotasks();

    const afterLoaded = {
        statusCalls,
        localText: env.document.getElementById("upd-local").textContent,
        summaryText: env.document.getElementById("upd-summary").textContent,
        checkDisabled: env.document.getElementById("upd-check").disabled,
        checkText: env.document.getElementById("upd-check").textContent,
    };

    console.log(JSON.stringify({ whileLoading, statusCallsAfterTimer, afterLoaded }));
})();
"""
    )

    out = _run_node(script)
    loading = out["whileLoading"]
    assert loading["statusCalls"] == 1
    assert "Verificando" in loading["localText"]
    assert "Carregando" in loading["repoText"]
    assert loading["repoHref"] == ""
    assert "Verificando" in loading["checkedText"]
    assert "Verificando" in loading["summaryText"]
    assert loading["checkDisabled"] is True
    assert loading["checkText"] == "Verificando..."

    assert out["statusCallsAfterTimer"] == 1

    loaded = out["afterLoaded"]
    assert loaded["statusCalls"] == 1
    assert "0.1.0" in loaded["localText"]
    assert "versão mais recente" in loaded["summaryText"]
    assert loaded["checkDisabled"] is False
    assert loaded["checkText"] == "Verificar agora"
