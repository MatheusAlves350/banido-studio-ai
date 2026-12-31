"""Verificações automatizadas WCAG 2.1/2.2 Nível AA SC 4.1.3 (Mensagens de Status).

Valida:
- Atributos ``role="status"`` e ``aria-atomic="true"`` nos contêineres dinâmicos em
  ``app/static/index.html``, ``app/static/fila.js``, ``app/static/obs.js`` e
  ``app/static/js/clip_preview.js``.
- Guardrail de ``showInlineFeedback`` em ``app/static/js/utils.js`` (ARIA22 / ARIA19)
  e atraso de quadro ao sair de ``hidden`` ou ``display: none``.
- Atraso de quadro em ``#batch-audio-status`` (``app/static/js/status.js``).
- Controle de frequência de anúncios em ``#fila-power-banner`` (marcos de tempo) e
  em ``.clip-preview-range`` durante o arraste contínuo das alças.
"""

from __future__ import annotations

import functools
import http.server
import json
import re
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = REPO_ROOT / "app" / "static"


def _run_node_json(script: str) -> dict:
    res = subprocess.run(
        ["node"],
        input=script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert res.returncode == 0, f"Falha no Node:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    lines = [line for line in res.stdout.splitlines() if line.strip()]
    assert lines, f"Saída vazia do Node.\nSTDERR:\n{res.stderr}"
    return json.loads(lines[-1])


def _extract_tag_by_id(html: str, element_id: str) -> str:
    match = re.search(rf'<[a-zA-Z0-9-]+\b[^>]*\bid="{re.escape(element_id)}"[^>]*>', html)
    assert match is not None, f"Elemento #{element_id} não encontrado em index.html"
    return match.group(0)


def test_index_html_expoe_regioes_live_em_batch_status_e_transcript_count():
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    for element_id in ("batch-audio-status", "transcript-match-count"):
        tag = _extract_tag_by_id(html, element_id)
        assert 'role="status"' in tag, f'#{element_id} deve declarar role="status": {tag}'
        assert 'aria-atomic="true"' in tag, f'#{element_id} deve declarar aria-atomic="true": {tag}'


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_show_inline_feedback_guardrail_e_atraso_de_quadro():
    utils_js = (STATIC_DIR / "js" / "utils.js").read_text(encoding="utf-8")
    script = (
        f"const UTILS_SRC = {json.dumps(utils_js)};\n"
        + r"""
const vm = require("vm");
const assert = require("assert");

class FakeEl {
    constructor(id, { hidden = true, role = null, ariaLive = null, ariaAtomic = null, setup = false } = {}) {
        this.id = id;
        this.hidden = hidden;
        this.textContent = "";
        this.style = {};
        this.attrs = {};
        if (role !== null) this.attrs.role = role;
        if (ariaLive !== null) this.attrs["aria-live"] = ariaLive;
        if (ariaAtomic !== null) this.attrs["aria-atomic"] = ariaAtomic;
        this._classes = new Set(setup ? ["setup-feedback"] : ["inline-feedback"]);
        this.className = Array.from(this._classes).join(" ");
        this.classList = {
            contains: (cls) => this._classes.has(cls),
            toggle: (cls, on) => { if (on) this._classes.add(cls); else this._classes.delete(cls); },
        };
    }
    getAttribute(k) { return Object.hasOwn(this.attrs, k) ? this.attrs[k] : null; }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    removeAttribute(k) { delete this.attrs[k]; }
}

const rafQueue = [];
const elements = {};
const sandbox = {
    console,
    WeakMap,
    Set,
    String,
    Boolean,
    Object,
    Array,
    requestAnimationFrame(fn) { rafQueue.push(fn); return rafQueue.length; },
    document: {
        getElementById: (id) => elements[id] || null,
    },
    window: {},
};
vm.runInNewContext(UTILS_SRC, sandbox);

// 1. Elemento sem atributos ARIA recebe role="status" e aria-atomic="true",
//    e adia a escrita do primeiro texto por um quadro ao sair de hidden.
const plainEl = new FakeEl("plain-fb", { hidden: true });
sandbox.showInlineFeedback(plainEl, "Erro ao salvar", "error");
assert.strictEqual(plainEl.getAttribute("role"), "status");
assert.strictEqual(plainEl.getAttribute("aria-atomic"), "true");
assert.strictEqual(plainEl.hidden, false);
assert.strictEqual(plainEl.textContent, "", "Primeiro texto deve aguardar o próximo quadro após remover hidden");
assert.strictEqual(rafQueue.length, 1);

rafQueue.shift()();
assert.strictEqual(plainEl.textContent, "Erro ao salvar");

// 2. Atualização enquanto já visível escreve imediatamente
sandbox.showInlineFeedback(plainEl, "Tente novamente", "warn");
assert.strictEqual(plainEl.textContent, "Tente novamente");

// 3. Chamada rápida (mostrar -> limpar antes do rAF) não escreve texto obsoleto
const raceEl = new FakeEl("race-fb", { hidden: true });
sandbox.showInlineFeedback(raceEl, "Salvando...", "info");
sandbox.showInlineFeedback(raceEl, "");
while (rafQueue.length) rafQueue.shift()();
assert.strictEqual(raceEl.hidden, true);
assert.strictEqual(raceEl.textContent, "");

// 4. Elemento com role="alert" ou aria-live="assertive" preserva semântica existente
const alertEl = new FakeEl("alert-fb", { hidden: false, role: "alert" });
sandbox.showInlineFeedback(alertEl, "Falha crítica", "error");
assert.strictEqual(alertEl.getAttribute("role"), "alert");
assert.strictEqual(alertEl.getAttribute("aria-atomic"), "true");

const assertiveEl = new FakeEl("assertive-fb", { hidden: false, ariaLive: "assertive", ariaAtomic: "false" });
sandbox.showInlineFeedback(assertiveEl, "Aviso urgente", "warn");
assert.strictEqual(assertiveEl.getAttribute("role"), null);
assert.strictEqual(assertiveEl.getAttribute("aria-live"), "assertive");
assert.strictEqual(assertiveEl.getAttribute("aria-atomic"), "false");

console.log(JSON.stringify({ ok: true }));
"""
    )
    out = _run_node_json(script)
    assert out["ok"] is True


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_status_js_adia_texto_de_batch_audio_status_ao_sair_de_display_none():
    state_js = (STATIC_DIR / "js" / "state.js").read_text(encoding="utf-8")
    status_js = (STATIC_DIR / "js" / "status.js").read_text(encoding="utf-8")
    script = (
        f"const STATE_SRC = {json.dumps(state_js)};\n"
        f"const STATUS_SRC = {json.dumps(status_js)};\n"
        + r"""
const vm = require("vm");
const assert = require("assert");

function makeEl(id, display = "") {
    const classes = new Set();
    return {
        id,
        style: { display },
        innerText: "",
        textContent: "",
        innerHTML: "",
        classList: {
            add: (...c) => c.forEach(x => classes.add(x)),
            remove: (...c) => c.forEach(x => classes.delete(x)),
            contains: (c) => classes.has(c),
        },
    };
}

const elements = {
    "btn-normalize-batch": makeEl("btn-normalize-batch"),
    "batch-audio-status": makeEl("batch-audio-status", "none"),
    "connection-status": makeEl("connection-status"),
    "server-pulse-dot": makeEl("server-pulse-dot"),
    "history-count-badge": makeEl("history-count-badge"),
};

const rafQueue = [];
let payload = {
    active_count: 0,
    active_jobs: [],
    total_jobs: 1,
    batch_audio_active: true,
    batch_job: { progress_pct: 0.25, last_step: "Normalizando vídeo 1/4", elapsed_sec: 12 },
};

const sandbox = {
    console,
    Math,
    Boolean,
    String,
    Object,
    Array,
    Promise,
    CustomEvent: class CustomEvent { constructor(t, o) { this.type = t; this.detail = o?.detail; } },
    requestAnimationFrame(fn) { rafQueue.push(fn); return rafQueue.length; },
    document: { getElementById: (id) => elements[id] || null },
    window: { dispatchEvent() {} },
    escapeHtml: (s) => String(s ?? ""),
    formatDuration: (s) => `${s || 0}s`,
    loadVideos() {},
    fetchVideoDetails() {},
    apiJson: async () => payload,
};

vm.runInNewContext(STATE_SRC + "\n" + STATUS_SRC, sandbox);

(async () => {
    const el = elements["batch-audio-status"];
    await sandbox.pollServerStatus();
    assert.strictEqual(el.style.display, "block");
    assert.strictEqual(el.innerText, "", "Primeira exibição deve aguardar o próximo quadro");
    assert.strictEqual(rafQueue.length, 1);

    rafQueue.shift()();
    assert.strictEqual(el.innerText, "Normalizando vídeo 1/4 (12s)");

    // Próximo poll já visível atualiza diretamente
    payload = {
        ...payload,
        batch_job: { progress_pct: 0.5, last_step: "Normalizando vídeo 2/4", elapsed_sec: 24 },
    };
    await sandbox.pollServerStatus();
    assert.strictEqual(el.innerText, "Normalizando vídeo 2/4 (24s)");

    // Ao encerrar, oculta e limpa o texto
    payload = { active_count: 0, active_jobs: [], total_jobs: 1, batch_audio_active: false };
    await sandbox.pollServerStatus();
    assert.strictEqual(el.style.display, "none");
    assert.strictEqual(el.innerText, "");

    console.log(JSON.stringify({ ok: true }));
})().catch(err => {
    console.error(err);
    process.exit(1);
});
"""
    )
    out = _run_node_json(script)
    assert out["ok"] is True


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_fila_js_e_obs_js_expoem_regioes_live_e_marcos_no_power_banner():
    fila_js = (STATIC_DIR / "fila.js").read_text(encoding="utf-8")
    obs_js = (STATIC_DIR / "obs.js").read_text(encoding="utf-8")
    script = (
        f"const FILA_SRC = {json.dumps(fila_js)};\n"
        f"const OBS_SRC = {json.dumps(obs_js)};\n"
        + r"""
const vm = require("vm");
const assert = require("assert");

function parseTagAttrs(html, id) {
    const re = new RegExp(`<([a-z0-9-]+)\\b[^>]*\\bid="${id}"[^>]*>`, "i");
    const m = html.match(re);
    if (!m) return null;
    const tag = m[0];
    const attrs = {};
    for (const am of tag.matchAll(/([a-zA-Z0-9:-]+)(?:="([^"]*)")?/g)) {
        if (am[1] !== m[1]) attrs[am[1]] = am[2] ?? "";
    }
    return attrs;
}

class FakeEl {
    constructor(tag, id = "") {
        this.tagName = tag.toUpperCase();
        this.id = id;
        this.className = "";
        this.hidden = false;
        this.disabled = false;
        this.open = false;
        this.value = "none";
        this.textContent = "";
        this._innerHTML = "";
        this.innerHtmlWrites = 0;
        this.classList = { add() {}, remove() {}, toggle() {}, contains() { return false; } };
        this.attrs = {};
        this.listeners = {};
        this.children = [];
        this.parentNode = null;
    }
    get innerHTML() { return this._innerHTML; }
    set innerHTML(v) {
        this._innerHTML = String(v);
        if (this._innerHTML) this.innerHtmlWrites += 1;
    }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    getAttribute(k) { return Object.hasOwn(this.attrs, k) ? this.attrs[k] : null; }
    addEventListener(t, fn) { (this.listeners[t] ||= []).push(fn); }
    click() { for (const fn of (this.listeners.click || [])) fn({ target: this }); }
    appendChild(c) { c.parentNode = this; this.children.push(c); return c; }
    insertBefore(c) { c.parentNode = this; this.children.push(c); return c; }
    querySelector(sel) {
        if (sel.startsWith("#")) return byId.get(sel.slice(1)) || null;
        return null;
    }
    querySelectorAll() { return []; }
    replaceWith() {}
}

const byId = new Map();
const rafQueue = [];
const docListeners = {};
const hostBtn = new FakeEl("button", "btn-open-history");
const hostParent = new FakeEl("div");
hostParent.appendChild(hostBtn);
byId.set("btn-open-history", hostBtn);

let queueSnap = { items: [], settings: {}, pending_power: null };
let filaModalHtml = "";
let obsModalHtml = "";

const document = {
    hidden: false,
    body: {
        appendChild(el) {
            if (el.id) byId.set(el.id, el);
            if (el.id === "fila-modal") {
                filaModalHtml = el.innerHTML;
                for (const id of [
                    "fila-power-banner", "fila-feedback", "fila-close", "fila-add", "fila-clear",
                    "fila-cancel", "fila-start-now", "fila-toggle-pause", "fila-pick-pending", "fila-pick-none",
                    "fila-items", "fila-videos", "fila-start-info", "fila-time-slot", "fila-after-slot",
                ]) {
                    const child = new FakeEl("div", id);
                    const parsed = parseTagAttrs(filaModalHtml, id);
                    if (parsed) {
                        child.attrs = { ...parsed };
                        child.hidden = Object.hasOwn(parsed, "hidden");
                    }
                    byId.set(id, child);
                }
            }
            if (el.id === "obs-modal") {
                obsModalHtml = el.innerHTML;
                for (const id of [
                    "obs-feedback", "obs-body", "obs-close", "obs-cancel", "obs-apply", "obs-undo",
                ]) {
                    const child = new FakeEl("div", id);
                    const parsed = parseTagAttrs(obsModalHtml, id);
                    if (parsed) {
                        child.attrs = { ...parsed };
                        child.hidden = Object.hasOwn(parsed, "hidden");
                    }
                    byId.set(id, child);
                }
            }
            return el;
        },
    },
    createElement(tag) {
        const el = new FakeEl(tag);
        Object.defineProperty(el, "id", {
            get() { return this._id || ""; },
            set(v) { this._id = v; if (v) byId.set(v, this); },
        });
        return el;
    },
    getElementById(id) { return byId.get(id) || null; },
    querySelectorAll() { return []; },
    querySelector() { return null; },
    addEventListener(t, fn) { (docListeners[t] ||= []).push(fn); },
};

const sandbox = {
    console,
    Math,
    Number,
    String,
    Boolean,
    Array,
    Object,
    Set,
    Promise,
    setTimeout: () => 1,
    clearTimeout: () => {},
    requestAnimationFrame(fn) { rafQueue.push(fn); return rafQueue.length; },
    document,
    allVideos: [],
    escapeHtml: (s) => String(s ?? ""),
    formatApiError: (e) => String(e?.message || e),
    showInlineFeedback() {},
    showToast() {},
    dismissToast() {},
    confirmDialog: async () => true,
    openDialogModal(d) { d.open = true; },
    closeDialog(d) { d.open = false; },
    createLabeledField({ id, control }) {
        if (id) byId.set(id, control);
        return { wrapper: control };
    },
    apiJson: async (url) => {
        if (url === "/api/queue") return queueSnap;
        if (url === "/api/obs/state") return { found: false, message: "OBS ausente", roles: [], layouts: [], sources: [], can_undo: false };
        return {};
    },
};

vm.runInNewContext(FILA_SRC, sandbox);
vm.runInNewContext(OBS_SRC, sandbox);

(async () => {
    for (const fn of (docListeners.DOMContentLoaded || [])) fn();

    // Abre o modal do OBS e verifica #obs-feedback
    byId.get("btn-open-obs").click();
    await new Promise(r => setImmediate(r));
    const obsFeedback = byId.get("obs-feedback");
    assert.strictEqual(obsFeedback.getAttribute("role"), "status");
    assert.strictEqual(obsFeedback.getAttribute("aria-atomic"), "true");

    // Abre o modal da Fila e verifica #fila-feedback e #fila-power-banner
    queueSnap = { items: [], settings: {}, pending_power: { action: "shutdown", seconds_left: 58 } };
    byId.get("btn-open-fila").click();
    await new Promise(r => setImmediate(r));

    const filaFeedback = byId.get("fila-feedback");
    assert.strictEqual(filaFeedback.getAttribute("role"), "status");
    assert.strictEqual(filaFeedback.getAttribute("aria-atomic"), "true");

    const banner = byId.get("fila-power-banner");
    assert.strictEqual(banner.getAttribute("role"), "status");
    assert.strictEqual(banner.getAttribute("aria-atomic"), "true");
    assert.strictEqual(banner.hidden, false);
    assert.strictEqual(banner.innerHTML, "", "Primeira exibição do banner deve aguardar rAF");
    assert.strictEqual(rafQueue.length, 1);

    rafQueue.shift()();
    assert.ok(banner.innerHTML.includes("desligar em 58 s."));
    assert.strictEqual(banner.innerHtmlWrites, 1);

    // Ticks intermediários (55s, 48s, 35s) NÃO reescrevem o banner
    for (const sec of [55, 48, 35]) {
        queueSnap = { items: [], settings: {}, pending_power: { action: "shutdown", seconds_left: sec } };
        byId.get("btn-open-fila").click();
        await new Promise(r => setImmediate(r));
    }
    assert.strictEqual(banner.innerHtmlWrites, 1, "Não deve anunciar a cada tick de polling");

    // Marco de 30s dispara atualização
    queueSnap = { items: [], settings: {}, pending_power: { action: "shutdown", seconds_left: 30 } };
    byId.get("btn-open-fila").click();
    await new Promise(r => setImmediate(r));
    assert.strictEqual(banner.innerHtmlWrites, 2);
    assert.ok(banner.innerHTML.includes("desligar em 30 s."));

    // Marco intermediário 27s não reescreve
    queueSnap = { items: [], settings: {}, pending_power: { action: "shutdown", seconds_left: 27 } };
    byId.get("btn-open-fila").click();
    await new Promise(r => setImmediate(r));
    assert.strictEqual(banner.innerHtmlWrites, 2);

    // Marco de 10s dispara atualização
    queueSnap = { items: [], settings: {}, pending_power: { action: "shutdown", seconds_left: 10 } };
    byId.get("btn-open-fila").click();
    await new Promise(r => setImmediate(r));
    assert.strictEqual(banner.innerHtmlWrites, 3);
    assert.ok(banner.innerHTML.includes("desligar em 10 s."));

    console.log(JSON.stringify({ ok: true }));
})().catch(err => {
    console.error(err);
    process.exit(1);
});
"""
    )
    out = _run_node_json(script)
    assert out["ok"] is True


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_clip_preview_expoe_regioes_live_e_silencia_arraste_continuo():
    clip_preview_js = (STATIC_DIR / "js" / "clip_preview.js").read_text(encoding="utf-8")
    script = (
        f"const CLIP_PREVIEW_SRC = {json.dumps(clip_preview_js)};\n"
        + r"""
const vm = require("vm");
const assert = require("assert");

class FakeElement {
    constructor(tag) {
        this.tagName = tag.toUpperCase();
        this.className = "";
        this.textContent = "";
        this.title = "";
        this.style = {};
        this.attrs = {};
        this.children = [];
        this.listeners = {};
        this.hidden = false;
        this.disabled = false;
        this.open = false;
        this.paused = true;
        this.currentTime = 0;
        this.duration = 20;
        this.playbackRate = 1;
        this.src = "";
    }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    getAttribute(k) { return Object.hasOwn(this.attrs, k) ? this.attrs[k] : null; }
    removeAttribute(k) { delete this.attrs[k]; if (k === "src") this.src = ""; }
    append(...nodes) { for (const n of nodes) if (typeof n !== "string") this.children.push(n); }
    appendChild(n) { this.children.push(n); return n; }
    prepend(n) { this.children.unshift(n); return n; }
    replaceChildren(...nodes) { this.children = [...nodes]; }
    remove() {}
    addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
    dispatch(type, evt = {}) {
        const event = {
            preventDefault() {},
            stopPropagation() {},
            target: this,
            ...evt,
        };
        for (const fn of (this.listeners[type] || [])) fn(event);
    }
    getBoundingClientRect() { return { left: 100, width: 200, top: 0, height: 40 }; }
    play() { this.paused = false; return Promise.resolve(); }
    pause() { this.paused = true; }
    load() {}
}

function findAll(node, pred, out = []) {
    if (pred(node)) out.push(node);
    for (const c of (node.children || [])) findAll(c, pred, out);
    return out;
}

const body = new FakeElement("body");
const windowListeners = {};
const rafQueue = [];

const sandbox = {
    console,
    Math,
    Number,
    String,
    Array,
    Object,
    Promise,
    AbortController,
    encodeURIComponent,
    URLSearchParams,
    setInterval,
    clearInterval,
    requestAnimationFrame(fn) { rafQueue.push(fn); return rafQueue.length; },
    BANIDO_API_TOKEN: "tok",
    activeSegments: [],
    formatSecondsToHHMMSS(s) {
        const total = Math.max(0, Math.floor(s));
        const h = String(Math.floor(total / 3600)).padStart(2, "0");
        const m = String(Math.floor((total % 3600) / 60)).padStart(2, "0");
        const sec = String(total % 60).padStart(2, "0");
        return `${h}:${m}:${sec}`;
    },
    openDialogModal(d) { d.open = true; },
    closeDialog(d) { d.open = false; d.dispatch("close"); },
    document: { body, createElement: (tag) => new FakeElement(tag) },
    window: {
        addEventListener(t, fn) { (windowListeners[t] ||= []).push(fn); },
        removeEventListener(t, fn) { windowListeners[t] = (windowListeners[t] || []).filter(x => x !== fn); },
        dispatch(t, evt) { for (const fn of [...(windowListeners[t] || [])]) fn(evt); },
    },
    fetch: () => new Promise(() => {}),
};

vm.runInNewContext(CLIP_PREVIEW_SRC, sandbox);

sandbox.openClipPreview({
    videoId: 1,
    title: "Jogada",
    startSec: 10,
    endSec: 20,
    totalDurationSec: 120,
    fps: 30,
});

const dialog = body.children[0];
const rangeLabel = findAll(dialog, el => el.className.includes("clip-preview-range"))[0];
const statusEl = findAll(dialog, el => el.className.includes("clip-preview-status"))[0];
const startHandle = findAll(dialog, el => el.className.includes("is-start"))[0];

assert.strictEqual(rangeLabel.getAttribute("role"), "status");
assert.strictEqual(rangeLabel.getAttribute("aria-atomic"), "true");
assert.strictEqual(statusEl.getAttribute("role"), "status");
assert.strictEqual(statusEl.getAttribute("aria-atomic"), "true");

// Durante o arraste da alça, aria-live="off" evita anúncios excessivos
startHandle.dispatch("pointerdown", { button: 0, pointerId: 1, clientX: 140 });
assert.strictEqual(rangeLabel.getAttribute("aria-live"), "off");
sandbox.window.dispatch("pointermove", { pointerId: 1, clientX: 160 });
assert.strictEqual(rangeLabel.getAttribute("aria-live"), "off");

// Ao soltar a alça, remove aria-live="off" e anuncia o intervalo final no próximo quadro
sandbox.window.dispatch("pointerup", { pointerId: 1 });
assert.strictEqual(rangeLabel.getAttribute("aria-live"), null);
assert.strictEqual(rafQueue.length, 1);
rafQueue.shift()();
assert.ok(rangeLabel.textContent.includes("até"));

console.log(JSON.stringify({ ok: true }));
"""
    )
    out = _run_node_json(script)
    assert out["ok"] is True


def _iniciar_servidor_estatico():
    class Handler(http.server.SimpleHTTPRequestHandler):
        def do_GET(self):
            caminho = self.path.split("?", 1)[0]
            if caminho == "/":
                self.path = "/index.html"
                return super().do_GET()
            if caminho.startswith("/static/"):
                self.path = caminho[len("/static") :]
                return super().do_GET()
            if caminho.startswith("/api/"):
                if caminho == "/api/setup":
                    corpo = b'{"needs_setup": false}'
                elif caminho == "/api/queue":
                    corpo = (
                        b'{"items": [], "settings": {}, "pending_power": {"action": "shutdown", "seconds_left": 55}}'
                    )
                elif caminho == "/api/obs/state":
                    corpo = b'{"found": false, "message": "OBS ausente", "roles": [], "layouts": [], "sources": [], "can_undo": false}'
                elif caminho == "/api/status":
                    corpo = b'{"active_count": 0, "active_jobs": [], "total_jobs": 0, "batch_audio_active": false}'
                elif caminho == "/api/videos":
                    corpo = b"[]"
                else:
                    corpo = b"{}"
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(corpo)))
                self.end_headers()
                self.wfile.write(corpo)
                return
            self.send_error(404)

        def log_message(self, format, *args):  # noqa: A002
            pass

    handler = functools.partial(Handler, directory=str(STATIC_DIR))
    servidor = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=servidor.serve_forever, daemon=True)
    thread.start()
    return servidor, thread


def test_regioes_live_no_dom_real_via_playwright():
    playwright_sync = pytest.importorskip("playwright.sync_api")
    servidor, thread = _iniciar_servidor_estatico()
    porta = servidor.server_address[1]
    try:
        with playwright_sync.sync_playwright() as p:
            try:
                browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            except Exception as exc:
                pytest.skip(f"Chromium do Playwright indisponível: {exc}")
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                page.add_init_script(
                    """() => {
                        window.localStorage.setItem("banido_tour_visto", "1");
                        window.localStorage.setItem(
                            "banido_dicas_vistas",
                            JSON.stringify(["inicio", "processar", "vozes", "publicar"])
                        );
                    }"""
                )
                page.goto(f"http://127.0.0.1:{porta}/", wait_until="networkidle")

                static_attrs = page.evaluate(
                    """() => ({
                        batchStatus: {
                            role: document.getElementById("batch-audio-status")?.getAttribute("role"),
                            atomic: document.getElementById("batch-audio-status")?.getAttribute("aria-atomic"),
                        },
                        transcriptCount: {
                            role: document.getElementById("transcript-match-count")?.getAttribute("role"),
                            atomic: document.getElementById("transcript-match-count")?.getAttribute("aria-atomic"),
                        },
                        connectionLive: {
                            role: document.getElementById("connection-status-live")?.getAttribute("role"),
                            atomic: document.getElementById("connection-status-live")?.getAttribute("aria-atomic"),
                        },
                        setupSummary: {
                            role: document.getElementById("setup-summary")?.getAttribute("role"),
                            atomic: document.getElementById("setup-summary")?.getAttribute("aria-atomic"),
                        },
                        errorContainer: {
                            role: document.getElementById("error-container")?.getAttribute("role"),
                            atomic: document.getElementById("error-container")?.getAttribute("aria-atomic"),
                        },
                        aiWarningBox: {
                            role: document.getElementById("ai-warning-box")?.getAttribute("role"),
                            atomic: document.getElementById("ai-warning-box")?.getAttribute("aria-atomic"),
                        },
                        packSaveStatus: {
                            role: document.getElementById("pack-save-status")?.getAttribute("role"),
                            atomic: document.getElementById("pack-save-status")?.getAttribute("aria-atomic"),
                        },
                        settingsDirtySummary: {
                            role: document.getElementById("settings-dirty-summary")?.getAttribute("role"),
                            atomic: document.getElementById("settings-dirty-summary")?.getAttribute("aria-atomic"),
                        },
                        settingsRestartNotice: {
                            role: document.getElementById("settings-restart-notice")?.getAttribute("role"),
                            atomic: document.getElementById("settings-restart-notice")?.getAttribute("aria-atomic"),
                        },
                    })"""
                )
                assert static_attrs["batchStatus"] == {"role": "status", "atomic": "true"}
                assert static_attrs["transcriptCount"] == {"role": "status", "atomic": "true"}
                assert static_attrs["connectionLive"] == {"role": "status", "atomic": "true"}
                assert static_attrs["setupSummary"] == {"role": "status", "atomic": "true"}
                assert static_attrs["errorContainer"] == {"role": "alert", "atomic": "true"}
                assert static_attrs["aiWarningBox"] == {"role": "alert", "atomic": "true"}
                assert static_attrs["packSaveStatus"] == {"role": "status", "atomic": "true"}
                assert static_attrs["settingsDirtySummary"] == {"role": "status", "atomic": "true"}
                assert static_attrs["settingsRestartNotice"] == {"role": "status", "atomic": "true"}

                # Toast não deve declarar role="status" em .toast-item (canal único via announceStatus)
                toast_check = page.evaluate(
                    """() => {
                        const notified = [];
                        const origAriaNotify = document.ariaNotify;
                        if (typeof origAriaNotify === "function") {
                            document.ariaNotify = (msg) => { notified.push(String(msg)); };
                        }
                        try {
                            const toastEl = window.showToast("Alterações salvas", { kind: "ok", durationMs: 60000 });
                            const liveText = (document.getElementById("toast-live")?.textContent || "").trim();
                            const res = {
                                itemRole: toastEl?.getAttribute("role") ?? null,
                                announced: notified.length ? notified[notified.length - 1] : liveText,
                            };
                            if (toastEl && typeof window.dismissToast === "function") {
                                window.dismissToast(toastEl, { restoreFocus: false });
                            }
                            return res;
                        } finally {
                            if (typeof origAriaNotify === "function") {
                                document.ariaNotify = origAriaNotify;
                            }
                        }
                    }"""
                )
                assert toast_check["itemRole"] is None
                assert toast_check["announced"] == "Alterações salvas"

                # Guardrail showInlineFeedback em nó sem atributos ARIA
                guardrail = page.evaluate(
                    """() => new Promise(resolve => {
                        const p = document.createElement("p");
                        p.hidden = true;
                        document.body.appendChild(p);
                        window.showInlineFeedback(p, "Erro ao salvar", "error");
                        const immediateText = p.textContent;
                        requestAnimationFrame(() => {
                            const result = {
                                role: p.getAttribute("role"),
                                atomic: p.getAttribute("aria-atomic"),
                                immediateText,
                                afterRafText: p.textContent,
                                hidden: p.hidden,
                            };
                            p.remove();
                            resolve(result);
                        });
                    })"""
                )
                assert guardrail == {
                    "role": "status",
                    "atomic": "true",
                    "immediateText": "",
                    "afterRafText": "Erro ao salvar",
                    "hidden": False,
                }
            finally:
                browser.close()
    finally:
        servidor.shutdown()
        servidor.server_close()
        thread.join(timeout=2)


def test_index_html_expoe_novas_regioes_live_e_alertas():
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    expected = {
        "connection-status-live": "status",
        "setup-summary": "status",
        "error-container": "alert",
        "ai-warning-box": "alert",
        "pack-save-status": "status",
        "settings-dirty-summary": "status",
        "settings-restart-notice": "status",
    }
    for element_id, expected_role in expected.items():
        tag = _extract_tag_by_id(html, element_id)
        assert f'role="{expected_role}"' in tag, f'#{element_id} deve declarar role="{expected_role}": {tag}'
        assert 'aria-atomic="true"' in tag, f'#{element_id} deve declarar aria-atomic="true": {tag}'


def test_modulos_js_declaram_regioes_live_em_templates_dinamicos():
    transcript_edit_js = (STATIC_DIR / "js" / "transcript_edit.js").read_text(encoding="utf-8")
    assert 'data-role="msg" role="status" aria-atomic="true"' in transcript_edit_js

    obs_js = (STATIC_DIR / "obs.js").read_text(encoding="utf-8")
    assert '<div id="obs-running-warn" class="obs-warn" role="alert" aria-atomic="true"' in obs_js
    assert '<p id="obs-mode-warn" class="obs-warn" role="status" aria-atomic="true"' in obs_js
    assert '<div id="obs-diff" class="obs-diff" role="status" aria-atomic="true">' in obs_js

    updater_js = (STATIC_DIR / "updater.js").read_text(encoding="utf-8")
    assert 'banner.setAttribute("role", "status");' in updater_js
    assert 'banner.setAttribute("aria-atomic", "true");' in updater_js
    assert '<p id="upd-summary" class="upd-summary" role="status" aria-atomic="true"></p>' in updater_js


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_reveal_live_region_atraso_de_quadro_e_cancelamento():
    utils_js = (STATIC_DIR / "js" / "utils.js").read_text(encoding="utf-8")
    script = (
        f"const UTILS_SRC = {json.dumps(utils_js)};\n"
        + r"""
const vm = require("vm");
const assert = require("assert");

class FakeEl {
    constructor(id, { hidden = false, display = "" } = {}) {
        this.id = id;
        this.hidden = hidden;
        this.style = { display };
        this.textContent = "";
        this.attrs = {};
    }
    getAttribute(k) { return Object.hasOwn(this.attrs, k) ? this.attrs[k] : null; }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    removeAttribute(k) { delete this.attrs[k]; }
}

const rafQueue = [];
const sandbox = {
    console,
    WeakMap,
    Set,
    String,
    Boolean,
    Object,
    Array,
    requestAnimationFrame(fn) { rafQueue.push(fn); return rafQueue.length; },
    document: { getElementById: () => null },
    window: {},
};
vm.runInNewContext(UTILS_SRC, sandbox);

// 1. Modo display: none -> block com callback de escrita e limpeza
const box = new FakeEl("err-box", { display: "none" });
let rendered = "antigo";
sandbox.revealLiveRegion(box, () => { rendered = "Falha no FFmpeg"; }, {
    role: "alert",
    hideMode: "display",
    display: "block",
    clear: () => { rendered = ""; },
});
assert.strictEqual(box.getAttribute("role"), "alert");
assert.strictEqual(box.getAttribute("aria-atomic"), "true");
assert.strictEqual(box.style.display, "block");
assert.strictEqual(rendered, "", "Conteúdo deve ficar limpo até o próximo quadro");
assert.strictEqual(rafQueue.length, 1);

rafQueue.shift()();
assert.strictEqual(rendered, "Falha no FFmpeg");

// 2. Ocultar antes do rAF cancela anúncio obsoleto
const race = new FakeEl("race-box", { hidden: true });
sandbox.revealLiveRegion(race, "Salvando...", { role: "status" });
assert.strictEqual(race.hidden, false);
assert.strictEqual(race.textContent, "");
sandbox.revealLiveRegion(race, "", { role: "status" });
while (rafQueue.length) rafQueue.shift()();
assert.strictEqual(race.hidden, true);
assert.strictEqual(race.textContent, "");

console.log(JSON.stringify({ ok: true }));
"""
    )
    out = _run_node_json(script)
    assert out["ok"] is True


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_show_toast_sem_role_status_duplicado_usa_apenas_announce_status():
    utils_js = (STATIC_DIR / "js" / "utils.js").read_text(encoding="utf-8")
    script = (
        f"const UTILS_SRC = {json.dumps(utils_js)};\n"
        + r"""
const vm = require("vm");
const assert = require("assert");

class FakeNode {
    constructor(tag, id = "") {
        this.tagName = tag.toUpperCase();
        this.id = id;
        this.className = "";
        this.dataset = {};
        this.style = {};
        this.attrs = {};
        this.children = [];
        this._text = "";
        this.classList = {
            contains: (c) => this.className.split(/\s+/).includes(c),
            add: (c) => { if (!this.classList.contains(c)) this.className = `${this.className} ${c}`.trim(); },
            remove: (c) => { this.className = this.className.split(/\s+/).filter(x => x !== c).join(" "); },
        };
    }
    get textContent() { return this._text; }
    set textContent(v) { this._text = String(v ?? ""); }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    getAttribute(k) { return Object.hasOwn(this.attrs, k) ? this.attrs[k] : null; }
    removeAttribute(k) { delete this.attrs[k]; }
    appendChild(child) { this.children.push(child); return child; }
    addEventListener() {}
    querySelectorAll() { return []; }
    querySelector() { return null; }
    matches() { return false; }
    contains() { return false; }
    getBoundingClientRect() { return { height: 40, width: 200 }; }
}

const byId = new Map();
const region = new FakeNode("div", "toast-region");
const live = new FakeNode("div", "toast-live");
live.setAttribute("aria-live", "polite");
live.setAttribute("aria-atomic", "true");
byId.set("toast-region", region);
byId.set("toast-live", live);

let liveWrites = 0;
const origDesc = Object.getOwnPropertyDescriptor(FakeNode.prototype, "textContent");
Object.defineProperty(live, "textContent", {
    get() { return origDesc.get.call(this); },
    set(v) { liveWrites += 1; origDesc.set.call(this, v); },
});

const sandbox = {
    console,
    WeakMap,
    Set,
    String,
    Boolean,
    Object,
    Array,
    setTimeout: () => 1,
    clearTimeout: () => {},
    document: {
        body: new FakeNode("body"),
        activeElement: null,
        getElementById: (id) => byId.get(id) || null,
        createElement: (tag) => new FakeNode(tag),
        querySelector: () => null,
        querySelectorAll: () => [],
    },
    window: {},
};
vm.runInNewContext(UTILS_SRC, sandbox);

const toast1 = sandbox.showToast("Pacote salvo", { kind: "ok" });
assert.strictEqual(toast1.getAttribute("role"), null, ".toast-item não deve declarar role='status'");
assert.strictEqual(liveWrites, 1);
assert.strictEqual(live.textContent.trim(), "Pacote salvo");

const toast2 = sandbox.showToast("Corte marcado", {
    kind: "ok",
    actionLabel: "Ir para corte",
    onAction: () => {},
});
assert.strictEqual(toast2.getAttribute("role"), null);
assert.strictEqual(liveWrites, 2);
assert.strictEqual(live.textContent.trim(), "Corte marcado Ações disponíveis.");

console.log(JSON.stringify({ ok: true }));
"""
    )
    out = _run_node_json(script)
    assert out["ok"] is True


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_connection_status_anuncia_somente_transicoes_de_estado():
    state_js = (STATIC_DIR / "js" / "state.js").read_text(encoding="utf-8")
    status_js = (STATIC_DIR / "js" / "status.js").read_text(encoding="utf-8")
    script = (
        f"const STATE_SRC = {json.dumps(state_js)};\n"
        f"const STATUS_SRC = {json.dumps(status_js)};\n"
        + r"""
const vm = require("vm");
const assert = require("assert");

function makeEl(id, display = "") {
    const classes = new Set();
    return {
        id,
        style: { display },
        innerText: "",
        textContent: "",
        innerHTML: "",
        classList: {
            add: (...c) => c.forEach(x => classes.add(x)),
            remove: (...c) => c.forEach(x => classes.delete(x)),
            contains: (c) => classes.has(c),
        },
    };
}

const liveAnnouncements = [];
const liveEl = makeEl("connection-status-live");
let liveText = "";
Object.defineProperty(liveEl, "textContent", {
    get() { return liveText; },
    set(v) { liveText = String(v ?? ""); liveAnnouncements.push(liveText); },
});

const elements = {
    "btn-normalize-batch": makeEl("btn-normalize-batch"),
    "batch-audio-status": makeEl("batch-audio-status", "none"),
    "connection-status": makeEl("connection-status"),
    "connection-status-live": liveEl,
    "server-pulse-dot": makeEl("server-pulse-dot"),
    "history-count-badge": makeEl("history-count-badge"),
};

let nextResponse = { active_count: 0, active_jobs: [], total_jobs: 0, batch_audio_active: false };
let shouldThrow = false;

const sandbox = {
    console,
    Math,
    Boolean,
    String,
    Object,
    Array,
    Promise,
    CustomEvent: class CustomEvent { constructor(t, o) { this.type = t; this.detail = o?.detail; } },
    document: { getElementById: (id) => elements[id] || null },
    window: { dispatchEvent() {} },
    escapeHtml: (s) => String(s ?? ""),
    formatDuration: (s) => `${s || 0}s`,
    formatEta: (s) => (s ? `${s}s` : ""),
    loadVideos() {},
    fetchVideoDetails() {},
    apiJson: async () => {
        if (shouldThrow) throw new Error("offline");
        return nextResponse;
    },
};

vm.runInNewContext(STATE_SRC + "\n" + STATUS_SRC, sandbox);

(async () => {
    // connecting -> ready
    await sandbox.pollServerStatus();
    assert.strictEqual(elements["connection-status"].innerText, "Pronto");
    assert.deepStrictEqual(liveAnnouncements, ["Pronto"]);

    // ready -> ready (não repete)
    await sandbox.pollServerStatus();
    assert.deepStrictEqual(liveAnnouncements, ["Pronto"]);

    // ready -> processing (anuncia transição uma vez)
    nextResponse = {
        active_count: 1,
        active_jobs: [{ last_step: "Transcrevendo", elapsed_sec: 10, eta_sec: 60 }],
        total_jobs: 1,
        batch_audio_active: false,
    };
    await sandbox.pollServerStatus();
    assert.strictEqual(elements["connection-status"].innerText, "Processando (10s • Restam 60s)");
    assert.deepStrictEqual(liveAnnouncements, ["Pronto", "Processando"]);

    // processing -> processing com cronômetro/ETA atualizado (atualiza visual, não anuncia)
    nextResponse = {
        active_count: 1,
        active_jobs: [{ last_step: "Transcrevendo", elapsed_sec: 25, eta_sec: 45 }],
        total_jobs: 1,
        batch_audio_active: false,
    };
    await sandbox.pollServerStatus();
    assert.strictEqual(elements["connection-status"].innerText, "Processando (25s • Restam 45s)");
    assert.deepStrictEqual(liveAnnouncements, ["Pronto", "Processando"]);

    // processing -> disconnected (anuncia uma vez)
    shouldThrow = true;
    await sandbox.pollServerStatus();
    assert.strictEqual(elements["connection-status"].innerText, "Desconectado: abra o Banido Studio novamente");
    assert.deepStrictEqual(liveAnnouncements, [
        "Pronto",
        "Processando",
        "Desconectado: abra o Banido Studio novamente",
    ]);

    // disconnected -> disconnected (não repete)
    await sandbox.pollServerStatus();
    assert.strictEqual(liveAnnouncements.length, 3);

    // disconnected -> ready (anuncia reconexão)
    shouldThrow = false;
    nextResponse = { active_count: 0, active_jobs: [], total_jobs: 1, batch_audio_active: false };
    await sandbox.pollServerStatus();
    assert.deepStrictEqual(liveAnnouncements, [
        "Pronto",
        "Processando",
        "Desconectado: abra o Banido Studio novamente",
        "Pronto",
    ]);

    console.log(JSON.stringify({ ok: true }));
})().catch(err => {
    console.error(err);
    process.exit(1);
});
"""
    )
    out = _run_node_json(script)
    assert out["ok"] is True


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_regioes_ocultas_adiam_conteudo_por_um_quadro():
    utils_js = (STATIC_DIR / "js" / "utils.js").read_text(encoding="utf-8")
    state_js = (STATIC_DIR / "js" / "state.js").read_text(encoding="utf-8")
    videos_js = (STATIC_DIR / "js" / "videos.js").read_text(encoding="utf-8")
    pacote_js = (STATIC_DIR / "pacote.js").read_text(encoding="utf-8")
    updater_js = (STATIC_DIR / "updater.js").read_text(encoding="utf-8")
    settings_js = (STATIC_DIR / "js" / "settings.js").read_text(encoding="utf-8")
    script = (
        f"const UTILS_SRC = {json.dumps(utils_js)};\n"
        f"const STATE_SRC = {json.dumps(state_js)};\n"
        f"const VIDEOS_SRC = {json.dumps(videos_js)};\n"
        f"const PACOTE_SRC = {json.dumps(pacote_js)};\n"
        f"const UPDATER_SRC = {json.dumps(updater_js)};\n"
        f"const SETTINGS_SRC = {json.dumps(settings_js)};\n"
        + r"""
const vm = require("vm");
const assert = require("assert");

class FakeEl {
    constructor(tag, id = "") {
        this.tagName = tag.toUpperCase();
        this.id = id;
        this.hidden = false;
        this.disabled = false;
        this.open = false;
        this.value = "";
        this.className = "";
        this.dataset = {};
        this.style = { display: "" };
        this.attrs = {};
        this.innerText = "";
        this.textContent = "";
        this.innerHTML = "";
        this.children = [];
        this.listeners = {};
        this.classList = {
            add: (...c) => c.forEach(x => { if (!this.className.split(/\s+/).includes(x)) this.className = `${this.className} ${x}`.trim(); }),
            remove: (...c) => { this.className = this.className.split(/\s+/).filter(x => !c.includes(x)).join(" "); },
            contains: (c) => this.className.split(/\s+/).includes(c),
            toggle: (c, on) => {
                const enable = on === undefined ? !this.classList.contains(c) : Boolean(on);
                if (enable) this.classList.add(c);
                else this.classList.remove(c);
            },
        };
    }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    getAttribute(k) { return Object.hasOwn(this.attrs, k) ? this.attrs[k] : null; }
    removeAttribute(k) { delete this.attrs[k]; }
    appendChild(child) { this.children.push(child); return child; }
    insertBefore(child) { this.children.unshift(child); return child; }
    replaceChildren() { this.children = []; }
    addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); }
    querySelector(sel) {
        if (sel === "strong") return this._strong || null;
        if (sel.startsWith("#")) return this._bySel?.[sel] || null;
        return null;
    }
    querySelectorAll() { return []; }
}

// 1. #error-container e #ai-warning-box (videos.js)
{
    const rafQueue = [];
    const els = {};
    const reg = (id, display = "") => {
        const el = new FakeEl("div", id);
        el.style.display = display;
        els[id] = el;
        return el;
    };
    reg("progress-container", "none");
    reg("results-container", "none");
    reg("error-container", "none");
    reg("btn-start-process");
    reg("btn-normalize-audio");
    reg("btn-reanalyze-ai", "none");
    reg("btn-reset-process", "none");
    reg("error-title");
    reg("error-msg");
    reg("error-todo").hidden = true;
    reg("error-tech").hidden = true;
    reg("error-tech-text");
    reg("error-contextual-actions");
    reg("btn-retry-now");
    reg("ai-warning-box", "none");
    reg("ai-warning-text");
    reg("games-summary-card", "none");
    reg("detected-main-game");
    reg("detected-other-games-wrap", "none");
    reg("detected-other-games-list");

    const ctx = {
        console,
        WeakMap,
        Set,
        Map,
        String,
        Boolean,
        Object,
        Array,
        Promise,
        requestAnimationFrame(fn) { rafQueue.push(fn); return rafQueue.length; },
        document: {
            getElementById: (id) => els[id] || (els[id] = new FakeEl("div", id)),
            createElement: (tag) => new FakeEl(tag),
            querySelector: () => null,
            querySelectorAll: () => [],
        },
        window: {},
        setConsoleExpanded() {},
        applyWorkspaceLayoutForStatus() {},
        revokeAllPreviewUrls() {},
        renderSpeakers() {},
        renderChapters() {},
        renderTopics() {},
        renderHighlights() {},
        renderPublishPack() {},
        setupTranscriptExplorer() {},
        showGlossarySuggestions() {},
    };
    vm.runInNewContext(UTILS_SRC + "\n" + STATE_SRC + "\n" + VIDEOS_SRC, ctx);

    ctx._renderIdleState({
        id: 1,
        status: "error",
        has_video_data: false,
        progress_msg: "Falha ao abrir arquivo",
    });
    assert.strictEqual(els["error-container"].style.display, "block");
    assert.strictEqual(els["error-title"].innerText, "", "#error-container deve aguardar um quadro antes de escrever");
    assert.strictEqual(els["error-msg"].innerText, "");
    assert.strictEqual(rafQueue.length, 1);

    rafQueue.shift()();
    assert.strictEqual(els["error-title"].innerText, "O processamento falhou:");
    assert.strictEqual(els["error-msg"].innerText, "Falha ao abrir arquivo");

    // #ai-warning-box ao sair de display: none
    ctx.renderCompletedVideo({
        id: 2,
        status: "completed",
        data: { ai_warning: "Cota do Gemini excedida." },
    });
    assert.strictEqual(els["ai-warning-box"].style.display, "block");
    assert.strictEqual(els["ai-warning-text"].innerText, "", "#ai-warning-box deve aguardar um quadro");
    assert.strictEqual(rafQueue.length, 1);

    rafQueue.shift()();
    assert.strictEqual(els["ai-warning-text"].innerText, "Cota do Gemini excedida.");
}

// 2. #pack-save-status (pacote.js)
{
    const rafQueue = [];
    const els = {};
    for (const id of [
        "pack-save-status", "pack-desc", "pack-tags", "pack-chapters", "pack-title-input",
        "pack-title-count", "pack-desc-count", "pack-tags-count", "pack-chapters-count",
        "pack-empty", "btn-pack-save", "btn-pack-reset",
        "pack-desc-edited", "pack-tags-edited", "pack-chapters-edited",
    ]) {
        els[id] = new FakeEl("div", id);
    }
    els["pack-save-status"].hidden = true;

    const ctx = {
        console,
        WeakMap,
        Set,
        Map,
        String,
        Boolean,
        Object,
        Array,
        Promise,
        setTimeout: () => 1,
        clearTimeout: () => {},
        requestAnimationFrame(fn) { rafQueue.push(fn); return rafQueue.length; },
        updateStatusBadge() {},
        document: {
            getElementById: (id) => els[id] || null,
            addEventListener() {},
            querySelector: () => null,
            querySelectorAll: () => [],
        },
        window: {},
    };
    ctx.window = ctx;
    vm.runInNewContext(UTILS_SRC + "\n" + PACOTE_SRC, ctx);

    ctx.renderPublishPack({
        youtube_description: "Descrição",
        youtube_tags_csv: "tag1, tag2",
        chapters: [],
    });
    assert.strictEqual(els["pack-save-status"].hidden, false);
    assert.strictEqual(els["pack-save-status"].textContent, "", "#pack-save-status deve aguardar um quadro");
    assert.strictEqual(rafQueue.length, 1);

    rafQueue.shift()();
    assert.strictEqual(els["pack-save-status"].textContent, "Salvo");
}

// 3. #upd-banner (updater.js)
{
    const rafQueue = [];
    const main = new FakeEl("main");
    const footer = new FakeEl("div");
    const els = {};
    const bannerStrong = new FakeEl("strong");
    const bannerDetail = new FakeEl("span", "upd-banner-detail");
    els["upd-banner-detail"] = bannerDetail;
    const domReadyFns = [];
    const timeouts = [];

    const ctx = {
        console,
        WeakMap,
        Set,
        Map,
        String,
        Boolean,
        Object,
        Array,
        Promise,
        setTimeout: (fn) => { timeouts.push(fn); return timeouts.length; },
        clearTimeout: () => {},
        setInterval: () => 1,
        requestAnimationFrame(fn) { rafQueue.push(fn); return rafQueue.length; },
        localStorage: { getItem: () => null, setItem() {} },
        apiJson: async () => ({
            local: { mode: "installed", version: "1.0.0" },
            update_available: true,
            latest_version: "1.1.0",
            can_apply: true,
            apply: { state: "idle" },
        }),
        document: {
            body: new FakeEl("body"),
            readyState: "complete",
            getElementById: (id) => els[id] || null,
            createElement: (tag) => {
                const el = new FakeEl(tag);
                if (tag === "div") {
                    el._strong = bannerStrong;
                    el._bySel = {
                        "#upd-banner-open": new FakeEl("button"),
                        "#upd-banner-dismiss": new FakeEl("button"),
                    };
                } else if (tag === "dialog") {
                    el._bySel = {
                        "#upd-close": new FakeEl("button"),
                        "#upd-check": new FakeEl("button"),
                        "#upd-apply": new FakeEl("button"),
                        "#upd-restart": new FakeEl("button"),
                    };
                }
                const origIdDesc = { value: "" };
                Object.defineProperty(el, "id", {
                    get() { return origIdDesc.value; },
                    set(v) { origIdDesc.value = v; if (v) els[v] = el; },
                });
                return el;
            },
            querySelector: (sel) => {
                if (sel === ".main-content") return main;
                if (sel === ".sidebar-footer") return footer;
                return null;
            },
            querySelectorAll: () => [],
            addEventListener(ev, fn) { if (ev === "DOMContentLoaded") domReadyFns.push(fn); },
        },
        window: {},
    };
    ctx.window = ctx;
    vm.runInNewContext(UTILS_SRC + "\n" + UPDATER_SRC, ctx);
    domReadyFns.forEach(fn => fn());
    timeouts.forEach(fn => fn());

    (async () => {
        await Promise.resolve();
        await Promise.resolve();
        await Promise.resolve();
        const banner = els["upd-banner"];
        assert.ok(banner, "#upd-banner deveria ser criado");
        assert.strictEqual(banner.getAttribute("role"), "status");
        assert.strictEqual(banner.getAttribute("aria-atomic"), "true");
        assert.strictEqual(banner.hidden, false);
        assert.strictEqual(bannerDetail.textContent, "", "#upd-banner deve aguardar um quadro antes de gravar o texto");
        assert.strictEqual(rafQueue.length, 1);

        rafQueue.shift()();
        assert.strictEqual(bannerStrong.textContent, "Nova versão disponível.");
        assert.strictEqual(bannerDetail.textContent, "Versão 1.1.0 pronta para instalar.");

        // 4. #settings-restart-notice (settings.js)
        const sRaf = [];
        const sEls = {
            "settings-dirty-summary": new FakeEl("p", "settings-dirty-summary"),
            "settings-restart-notice": new FakeEl("p", "settings-restart-notice"),
            "btn-discard-settings": new FakeEl("button", "btn-discard-settings"),
        };
        sEls["settings-restart-notice"].hidden = true;
        sEls["settings-restart-notice"].textContent = "Alterações em Pastas e Transcrição exigem reiniciar o programa ao salvar.";
        const sCtx = {
            console,
            WeakMap,
            Set,
            String,
            Boolean,
            Object,
            Array,
            requestAnimationFrame(fn) { sRaf.push(fn); return sRaf.length; },
            document: {
                getElementById: (id) => sEls[id] || null,
                querySelector: () => null,
                querySelectorAll: () => [],
            },
            window: {
                BanidoEnvSettings: { getDirtyCount: () => 1 },
            },
        };
        vm.runInNewContext(UTILS_SRC + "\n" + SETTINGS_SRC, sCtx);
        sCtx.updateSettingsDirtyState();
        assert.strictEqual(sEls["settings-restart-notice"].hidden, false);
        assert.strictEqual(sEls["settings-restart-notice"].textContent, "", "#settings-restart-notice deve aguardar um quadro");
        assert.strictEqual(sRaf.length, 1);
        sRaf.shift()();
        assert.strictEqual(
            sEls["settings-restart-notice"].textContent,
            "Alterações em Pastas e Transcrição exigem reiniciar o programa ao salvar."
        );

        console.log(JSON.stringify({ ok: true }));
    })().catch(err => {
        console.error(err);
        process.exit(1);
    });
}
"""
    )
    out = _run_node_json(script)
    assert out["ok"] is True
