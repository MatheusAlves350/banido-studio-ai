"""Testes JS (Node VM) para condição de corrida na prévia de áudio de destaques."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


def _run_node(script: str) -> dict:
    res = subprocess.run(
        ["node"],
        input=script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert res.returncode == 0, f"Node falhou:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    lines = [line for line in res.stdout.strip().splitlines() if line.strip()]
    return json.loads(lines[-1])


def _build_node_script(scenario_js: str) -> str:
    utils_js = (REPO_ROOT / "app" / "static" / "js" / "utils.js").read_text(encoding="utf-8")
    api_js = (REPO_ROOT / "app" / "static" / "js" / "api.js").read_text(encoding="utf-8")
    highlights_js = (REPO_ROOT / "app" / "static" / "js" / "highlights.js").read_text(encoding="utf-8")

    harness = r"""
const vm = require("vm");
const assert = require("assert");

class FakeElement {
    constructor(tag, isRoot = false) {
        this.tagName = tag.toUpperCase();
        this._isRoot = isRoot;
        this.parentNode = null;
        this.id = "";
        this.className = "";
        this.textContent = "";
        this._innerHTML = "";
        this.value = "";
        this.title = "";
        this.type = "";
        this.checked = false;
        this.disabled = false;
        this.hidden = false;
        this.controls = false;
        this.preload = "";
        this.paused = true;
        this.currentTime = 0;
        this.src = "";
        this.style = {};
        this.dataset = {};
        this.attrs = {};
        this.children = [];
        this.listeners = {};
        this.playCalls = 0;
    }
    get isConnected() {
        let cur = this;
        while (cur) {
            if (cur._isRoot) return true;
            cur = cur.parentNode;
        }
        return false;
    }
    set innerHTML(html) {
        this._innerHTML = String(html);
        for (const c of this.children) c.parentNode = null;
        this.children = [];
        if (this._innerHTML.includes("hl-range-label")) {
            const range = new FakeElement("span");
            range.className = "hl-range-label";
            const edited = new FakeElement("span");
            edited.className = "hl-edited-badge";
            edited.hidden = true;
            const titleInput = new FakeElement("input");
            titleInput.className = "highlight-title-input";
            this.append(range, edited, titleInput);
        }
    }
    get innerHTML() { return this._innerHTML; }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    getAttribute(k) { return this.attrs[k] ?? null; }
    removeAttribute(k) { delete this.attrs[k]; if (k === "src") this.src = ""; }
    append(...nodes) {
        for (const n of nodes) {
            if (n && typeof n !== "string") {
                n.parentNode = this;
                this.children.push(n);
            }
        }
    }
    appendChild(n) {
        if (n) {
            n.parentNode = this;
            this.children.push(n);
        }
        return n;
    }
    replaceChildren(...nodes) {
        for (const c of this.children) c.parentNode = null;
        this.children = [];
        this.append(...nodes);
    }
    addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
    click() {
        const results = [];
        for (const fn of (this.listeners.click || [])) {
            results.push(fn({ preventDefault() {}, stopPropagation() {}, target: this }));
        }
        return Promise.all(results);
    }
    querySelector(sel) {
        return findAll(this, el => matchesSelector(el, sel))[0] || null;
    }
    querySelectorAll(sel) {
        return findAll(this, el => matchesSelector(el, sel));
    }
    play() {
        this.playCalls += 1;
        this.paused = false;
        return Promise.resolve();
    }
    pause() { this.paused = true; }
}

function matchesSelector(el, sel) {
    if (sel.startsWith(".")) {
        const cls = sel.slice(1);
        return (el.className || "").split(/\s+/).includes(cls);
    }
    return el.tagName === sel.toUpperCase();
}

function findAll(node, pred, out = []) {
    if (pred(node)) out.push(node);
    for (const c of (node.children || [])) findAll(c, pred, out);
    return out;
}

function createDeferred() {
    let resolve;
    let reject;
    const promise = new Promise((res, rej) => {
        resolve = res;
        reject = rej;
    });
    return { promise, resolve, reject };
}

function flushMicrotasks() {
    return new Promise(res => setImmediate(res));
}

function createEnv() {
    const grid = new FakeElement("div", true);
    grid.id = "highlights-grid";
    const elementsById = { "highlights-grid": grid };
    const toasts = [];
    const createdBlobUrls = [];
    const revokedBlobUrls = [];
    const fetchCalls = [];
    const pendingFetches = [];
    let blobSeq = 0;

    const sandbox = {
        console,
        Math,
        Number,
        String,
        Array,
        Object,
        Date,
        Promise,
        Intl,
        Map,
        WeakMap,
        Set,
        Error,
        activeVideoId: "video-A",
        activePreviewUrls: [],
        localStorage: {
            _store: new Map(),
            getItem(k) { return this._store.has(k) ? this._store.get(k) : null; },
            setItem(k, v) { this._store.set(k, String(v)); },
            removeItem(k) { this._store.delete(k); },
        },
        document: {
            getElementById(id) { return elementsById[id] || null; },
            createElement(tag) { return new FakeElement(tag); },
            querySelector() { return null; },
            querySelectorAll() { return []; },
        },
        URL: {
            createObjectURL(blob) {
                const u = `blob:fake-${++blobSeq}`;
                createdBlobUrls.push({ url: u, blob });
                return u;
            },
            revokeObjectURL(u) {
                revokedBlobUrls.push(u);
            },
        },
        fetch(url) {
            fetchCalls.push(url);
            const d = createDeferred();
            pendingFetches.push({ url, deferred: d });
            return d.promise;
        },
        apiErrorFromResponse: async (res) => new Error(`HTTP ${res.status}`),
        formatApiError: (e) => (e && e.message) ? e.message : String(e),
        showToast(msg, opts) {
            toasts.push({ msg, opts });
        },
        resetBatchCards() {},
        registerBatchCard() {},
        updateBatchButton() {},
        openClipPreview() {},
        cutHighlight() {},
        getCutExportOptions() {
            return {
                orientation: "landscape",
                vertical_layout: "blur",
                cam_corner: "top-right",
                container: "mkv",
                naming: "title_only",
            };
        },
    };

    vm.runInNewContext(UTILS_JS, sandbox);
    vm.runInNewContext(API_JS, sandbox);
    vm.runInNewContext(HIGHLIGHTS_JS, sandbox);

    function switchVideo(nextVideoId, highlights = [{ start: "00:00:10", end: "00:00:25", title: "Corte B" }]) {
        sandbox.activeVideoId = nextVideoId;
        while (sandbox.activePreviewUrls.length > 0) {
            sandbox.URL.revokeObjectURL(sandbox.activePreviewUrls.pop());
        }
        sandbox.renderHighlights(nextVideoId, highlights, 120, 30);
    }

    function getPreviewControls() {
        const btns = grid.querySelectorAll("button").filter(b => b.textContent.includes("Ouvir") || b.textContent.includes("Carregando"));
        const audios = grid.querySelectorAll("audio");
        return { btnPrev: btns[0], audioPrev: audios[0] };
    }

    return {
        sandbox,
        grid,
        toasts,
        createdBlobUrls,
        revokedBlobUrls,
        fetchCalls,
        pendingFetches,
        switchVideo,
        getPreviewControls,
    };
}
"""
    return (
        f"const UTILS_JS = {json.dumps(utils_js)};\n"
        f"const HIGHLIGHTS_JS = {json.dumps(highlights_js)};\n"
        f"const API_JS = {json.dumps(api_js)};\n"
        + harness
        + "\n(async () => {\n"
        + scenario_js
        + "\nconsole.log(JSON.stringify({ ok: true }));\n"
        + "})().catch(err => { console.error(err); process.exit(1); });\n"
    )


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_troca_de_video_com_fetch_ou_blob_pendente_nao_cria_url_nem_toca_audio():
    scenario = r"""
// Cenário 1A: troca de vídeo enquanto fetch() ainda está pendente
{
    const env = createEnv();
    env.sandbox.renderHighlights("video-A", [{ start: "00:00:10", end: "00:00:25", title: "Corte A" }], 120, 30);
    const { btnPrev: btnA, audioPrev: audioA } = env.getPreviewControls();
    assert.strictEqual(audioA.isConnected, true);

    const clickPromise = btnA.click();
    assert.strictEqual(env.pendingFetches.length, 1);
    assert.strictEqual(btnA.disabled, true);

    env.switchVideo("video-B");
    assert.strictEqual(audioA.isConnected, false);
    assert.strictEqual(btnA.isConnected, false);

    let blobCalled = false;
    env.pendingFetches[0].deferred.resolve({
        ok: true,
        status: 200,
        blob: async () => {
            blobCalled = true;
            return { size: 128 };
        },
    });
    await clickPromise;
    await flushMicrotasks();

    assert.strictEqual(blobCalled, true); // apiBlob() lê o corpo antes; o que importa é não criar URL nem tocar
    assert.strictEqual(env.createdBlobUrls.length, 0);
    assert.strictEqual(env.sandbox.activePreviewUrls.length, 0);
    assert.strictEqual(audioA.playCalls, 0);
    assert.strictEqual(audioA.src, "");
    assert.strictEqual(env.toasts.length, 0);
    assert.strictEqual(btnA.disabled, true);
}

// Cenário 1B: troca de vídeo enquanto res.blob() ainda está pendente
{
    const env = createEnv();
    env.sandbox.renderHighlights("video-A", [{ start: "00:00:10", end: "00:00:25", title: "Corte A" }], 120, 30);
    const { btnPrev: btnA, audioPrev: audioA } = env.getPreviewControls();

    const clickPromise = btnA.click();
    const blobDeferred = createDeferred();
    env.pendingFetches[0].deferred.resolve({
        ok: true,
        status: 200,
        blob: () => blobDeferred.promise,
    });
    await flushMicrotasks();

    env.switchVideo("video-B");
    assert.strictEqual(audioA.isConnected, false);

    blobDeferred.resolve({ size: 256 });
    await clickPromise;
    await flushMicrotasks();

    assert.strictEqual(env.createdBlobUrls.length, 0);
    assert.strictEqual(env.sandbox.activePreviewUrls.length, 0);
    assert.strictEqual(audioA.playCalls, 0);
    assert.strictEqual(audioA.src, "");
    assert.strictEqual(env.toasts.length, 0);
    assert.strictEqual(btnA.disabled, true);
}

// Cenário 1C: re-renderização do mesmo vídeo (activeVideoId igual, mas card antigo fora do DOM)
{
    const env = createEnv();
    env.sandbox.renderHighlights("video-A", [{ start: "00:00:10", end: "00:00:25", title: "Corte A" }], 120, 30);
    const { btnPrev: btnOld, audioPrev: audioOld } = env.getPreviewControls();

    const clickPromise = btnOld.click();
    env.sandbox.renderHighlights("video-A", [{ start: "00:00:10", end: "00:00:25", title: "Corte A" }], 120, 30);
    assert.strictEqual(audioOld.isConnected, false);

    env.pendingFetches[0].deferred.resolve({
        ok: true,
        status: 200,
        blob: async () => ({ size: 64 }),
    });
    await clickPromise;
    await flushMicrotasks();

    assert.strictEqual(env.createdBlobUrls.length, 0);
    assert.strictEqual(env.sandbox.activePreviewUrls.length, 0);
    assert.strictEqual(audioOld.playCalls, 0);
    assert.strictEqual(env.toasts.length, 0);
    assert.strictEqual(btnOld.disabled, true);
}
"""
    assert _run_node(_build_node_script(scenario))["ok"] is True


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_falha_http_ou_rede_apos_troca_de_video_nao_exibe_toast():
    scenario = r"""
// Cenário 2A: erro de rede após troca de vídeo
{
    const env = createEnv();
    env.sandbox.renderHighlights("video-A", [{ start: "00:00:10", end: "00:00:25", title: "Corte A" }], 120, 30);
    const { btnPrev: btnA, audioPrev: audioA } = env.getPreviewControls();

    const clickPromise = btnA.click();
    env.switchVideo("video-B");

    env.pendingFetches[0].deferred.reject(new Error("Falha de rede"));
    await clickPromise;
    await flushMicrotasks();

    assert.strictEqual(env.toasts.length, 0);
    assert.strictEqual(audioA.playCalls, 0);
    assert.strictEqual(btnA.textContent, "Carregando prévia...");
    assert.strictEqual(btnA.disabled, true);
}

// Cenário 2B: erro HTTP (!res.ok) após troca de vídeo
{
    const env = createEnv();
    env.sandbox.renderHighlights("video-A", [{ start: "00:00:10", end: "00:00:25", title: "Corte A" }], 120, 30);
    const { btnPrev: btnA } = env.getPreviewControls();

    const clickPromise = btnA.click();
    env.switchVideo("video-B");

    env.pendingFetches[0].deferred.resolve({
        ok: false,
        status: 500,
        blob: async () => ({ size: 0 }),
    });
    await clickPromise;
    await flushMicrotasks();

    assert.strictEqual(env.toasts.length, 0);
    assert.strictEqual(env.createdBlobUrls.length, 0);
    assert.strictEqual(btnA.textContent, "Carregando prévia...");
    assert.strictEqual(btnA.disabled, true);
}
"""
    assert _run_node(_build_node_script(scenario))["ok"] is True


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_fluxo_normal_no_mesmo_video_cria_blob_registra_e_reproduz():
    scenario = r"""
const env = createEnv();
env.sandbox.activeVideoId = "video-B";
env.sandbox.renderHighlights("video-B", [{ start: "00:00:15", end: "00:00:35", title: "Corte B" }], 120, 30);
const { btnPrev: btnB, audioPrev: audioB } = env.getPreviewControls();
assert.strictEqual(btnB.textContent, "Ouvir prévia");
assert.strictEqual(audioB.isConnected, true);

const clickPromise = btnB.click();
assert.strictEqual(btnB.disabled, true);
assert.strictEqual(btnB.textContent, "Carregando prévia...");
assert.strictEqual(env.pendingFetches.length, 1);

env.pendingFetches[0].deferred.resolve({
    ok: true,
    status: 200,
    blob: async () => ({ size: 512 }),
});
await clickPromise;
await flushMicrotasks();

assert.strictEqual(env.createdBlobUrls.length, 1);
assert.deepStrictEqual(env.sandbox.activePreviewUrls, ["blob:fake-1"]);
assert.strictEqual(audioB.src, "blob:fake-1");
assert.strictEqual(audioB.style.display, "block");
assert.strictEqual(audioB.playCalls, 1);
assert.strictEqual(btnB.textContent, "Ouvir de novo");
assert.strictEqual(btnB.disabled, false);
assert.strictEqual(env.toasts.length, 0);

// Segundo clique usa cache local (loadedKey) sem novo fetch
audioB.currentTime = 7;
await btnB.click();
assert.strictEqual(env.fetchCalls.length, 1);
assert.strictEqual(audioB.currentTime, 0);
assert.strictEqual(audioB.playCalls, 2);
"""
    assert _run_node(_build_node_script(scenario))["ok"] is True
