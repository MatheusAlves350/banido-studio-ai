"""Testes JS (Node VM) para rascunhos locais de corte, precisão em centésimos e retomada de lote."""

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


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_format_seconds_precise_e_parse_timestamp():
    utils_js = (REPO_ROOT / "app" / "static" / "js" / "utils.js").read_text(encoding="utf-8")
    script = f"""
const vm = require("vm");
const assert = require("assert");
const sandbox = {{ console, Math, Number, String, Array, Object, Intl, Map, WeakMap, Set }};
vm.runInNewContext({json.dumps(utils_js)}, sandbox);

const fmt = sandbox.formatSecondsPrecise;
const parse = sandbox.parseTimestampToSeconds;

assert.strictEqual(fmt(0), "00:00:00");
assert.strictEqual(fmt(10), "00:00:10");
assert.strictEqual(fmt(10 + 1 / 30), "00:00:10.03");
assert.strictEqual(fmt(10 + 2 / 30), "00:00:10.07");
assert.strictEqual(fmt(862.33), "00:14:22.33");
assert.strictEqual(fmt(908.67), "00:15:08.67");
assert.strictEqual(fmt(59.996), "00:01:00");
assert.strictEqual(fmt(-5), "00:00:00");
assert.strictEqual(fmt(NaN), "00:00:00");

assert.ok(Math.abs(parse("00:14:22.33") - 862.33) < 1e-6);
assert.ok(Math.abs(parse("00:15:08") - 908) < 1e-6);
assert.ok(Math.abs(parse(fmt(862.33)) - 862.33) < 1e-6);

console.log(JSON.stringify({{ ok: true }}));
"""
    assert _run_node(script)["ok"] is True


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_rascunhos_locais_restaurar_precisao_e_lote_ativo():
    utils_js = (REPO_ROOT / "app" / "static" / "js" / "utils.js").read_text(encoding="utf-8")
    highlights_js = (REPO_ROOT / "app" / "static" / "js" / "highlights.js").read_text(encoding="utf-8")
    cut_batch_js = (REPO_ROOT / "app" / "static" / "js" / "cut_batch.js").read_text(encoding="utf-8")
    clip_preview_js = (REPO_ROOT / "app" / "static" / "js" / "clip_preview.js").read_text(encoding="utf-8")

    harness = r"""
const vm = require("vm");
const assert = require("assert");

class FakeElement {
    constructor(tag) {
        this.tagName = tag.toUpperCase();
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
        this.open = false;
        this.paused = true;
        this.currentTime = 0;
        this.duration = 20;
        this.playbackRate = 1;
        this.src = "";
        this.style = {};
        this.dataset = {};
        this.attrs = {};
        this.children = [];
        this.listeners = {};
        this.classList = {
            _set: new Set(),
            add(c) { this._set.add(c); },
            remove(c) { this._set.delete(c); },
            toggle(c, force) {
                if (force === undefined) {
                    if (this._set.has(c)) this._set.delete(c);
                    else this._set.add(c);
                } else if (force) this._set.add(c);
                else this._set.delete(c);
            },
            contains(c) { return this._set.has(c); },
        };
    }
    set innerHTML(html) {
        this._innerHTML = String(html);
        this.children = [];
        if (this._innerHTML.includes("hl-range-label")) {
            const range = new FakeElement("span");
            range.className = "hl-range-label";
            const edited = new FakeElement("span");
            edited.className = "hl-edited-badge";
            edited.hidden = true;
            this.children.push(range, edited);
        }
    }
    get innerHTML() { return this._innerHTML; }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    getAttribute(k) { return this.attrs[k] ?? null; }
    removeAttribute(k) { delete this.attrs[k]; if (k === "src") this.src = ""; }
    append(...nodes) {
        for (const n of nodes) {
            if (typeof n !== "string") this.children.push(n);
        }
    }
    appendChild(n) { this.children.push(n); return n; }
    prepend(n) { this.children.unshift(n); return n; }
    replaceChildren(...nodes) { this.children = [...nodes]; }
    remove() { this.removed = true; }
    addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
    dispatch(type, evt = {}) {
        const event = {
            preventDefault() {},
            stopPropagation() {},
            target: this,
            ...evt,
        };
        for (const fn of (this.listeners[type] || [])) fn(event);
        return event;
    }
    querySelector(sel) {
        const cls = sel.startsWith(".") ? sel.slice(1) : sel;
        return findAll(this, el => (el.className || "").split(/\s+/).includes(cls))[0] || null;
    }
    querySelectorAll(sel) {
        const cls = sel.startsWith(".") ? sel.slice(1) : sel;
        return findAll(this, el => (el.className || "").split(/\s+/).includes(cls));
    }
    getBoundingClientRect() { return { left: 0, width: 200, top: 0, height: 20 }; }
    play() { this.paused = false; return Promise.resolve(); }
    pause() { this.paused = true; }
    load() {}
    focus() {}
}

function findAll(node, pred, out = []) {
    if (pred(node)) out.push(node);
    for (const c of (node.children || [])) findAll(c, pred, out);
    return out;
}

const els = {};
const registerEl = (id, tag = "div") => {
    const el = new FakeElement(tag);
    el.id = id;
    els[id] = el;
    return el;
};

const body = new FakeElement("body");
registerEl("highlights-grid", "div");
registerEl("btn-batch-select-all", "button");
registerEl("btn-batch-export", "button");
registerEl("btn-batch-cancel", "button").hidden = true;
registerEl("batch-active-notice", "div").hidden = true;
registerEl("batch-active-notice-text", "span");
registerEl("btn-batch-goto-video", "button");
registerEl("batch-cut-status", "p");
registerEl("batch-cut-list", "ul");
registerEl("manual-cut-start", "input").value = "00:01:00";
registerEl("manual-cut-end", "input").value = "00:01:30";
registerEl("manual-cut-title", "input").value = "Manual";
registerEl("manual-cut-feedback", "p");

const storageMap = new Map();
let throwStorage = false;
const fakeStorage = {
    getItem(k) {
        if (throwStorage) throw new Error("QuotaExceededError");
        return storageMap.has(k) ? storageMap.get(k) : null;
    },
    setItem(k, v) {
        if (throwStorage) throw new Error("QuotaExceededError");
        storageMap.set(k, String(v));
    },
    removeItem(k) {
        if (throwStorage) throw new Error("QuotaExceededError");
        storageMap.delete(k);
    },
};

const toasts = [];
let selectedVideoCalls = [];
let activeBatchResponse = { active: null };
let postBatchBehavior = "ok";

const sandbox = {
    console, Math, Number, String, Array, Object, Promise, Intl, Map, WeakMap, Set,
    AbortController, URLSearchParams, encodeURIComponent,
    setTimeout: (fn) => { return 1; },
    clearTimeout: () => {},
    setInterval: () => 1,
    clearInterval: () => {},
    localStorage: fakeStorage,
    activeVideoId: 1,
    activeSegments: [],
    activePreviewUrls: [],
    allVideos: [
        { id: 1, filename: "2026-11-20 21-00-00 - Overwatch 2.mkv", duration_sec: 300 },
        { id: 2, filename: "2026-11-19 20-00-00 - Forza Horizon 5.mkv", duration_sec: 300 },
    ],
    BANIDO_API_TOKEN: "tok",
    studioConfig: { clips_dir: "Cortes" },
    formatSecondsToHHMMSS(s) {
        const total = Math.max(0, Math.floor(s));
        const h = String(Math.floor(total / 3600)).padStart(2, "0");
        const m = String(Math.floor((total % 3600) / 60)).padStart(2, "0");
        const sec = String(total % 60).padStart(2, "0");
        return `${h}:${m}:${sec}`;
    },
    showToast(msg, opts) { toasts.push({ msg, opts }); },
    formatApiError(e) { return e && e.message ? e.message : String(e); },
    selectVideo(id) { selectedVideoCalls.push(id); },
    openDialogModal(d) { d.open = true; },
    closeDialog(d) { d.open = false; d.dispatch("close"); },
    fetch() {
        return Promise.resolve({
            ok: true,
            status: 206,
            headers: { get: () => "30" },
            body: { cancel: () => Promise.resolve() },
        });
    },
    apiJson(path, opts) {
        if (path === "/api/cut/batch/active") {
            return Promise.resolve(activeBatchResponse);
        }
        if (path === "/api/cut/batch" && opts && opts.method === "POST") {
            if (postBatchBehavior === "409") {
                const err = new Error("Já existe uma fila em andamento");
                err.status = 409;
                return Promise.reject(err);
            }
            return Promise.resolve(activeBatchResponse);
        }
        return Promise.resolve({});
    },
    document: {
        body,
        hidden: false,
        getElementById: (id) => els[id] || null,
        querySelectorAll: () => [],
        createElement: (tag) => new FakeElement(tag),
        addEventListener: () => {},
    },
    window: {
        addEventListener: () => {},
        removeEventListener: () => {},
    },
};

vm.runInNewContext(UTILS_SRC, sandbox);
sandbox.openDialogModal = (d) => { d.open = true; };
sandbox.closeDialog = (d) => { d.open = false; d.dispatch("close"); };
sandbox.showToast = (msg, opts) => { toasts.push({ msg, opts }); };
vm.runInNewContext(CLIP_PREVIEW_SRC, sandbox);
vm.runInNewContext(CUT_BATCH_SRC, sandbox);
vm.runInNewContext(HIGHLIGHTS_SRC, sandbox);

(async () => {
    sandbox.setupBatchCutBar();

    const highlights = [
        { start: "00:01:00", end: "00:01:30", title: "Jogada 1", score: 90 },
        { start: "00:02:00", end: "00:02:40", title: "Jogada 2", score: 85 },
    ];

    // 1. Render inicial: sem Editado / sem Restaurar
    sandbox.renderHighlights(1, highlights, 300, 30);
    const grid = els["highlights-grid"];
    let card1 = grid.children[0];
    assert.strictEqual(card1.querySelector(".hl-range-label").textContent, "00:01:00 até 00:01:30 (30s)");
    assert.strictEqual(card1.querySelector(".hl-edited-badge").hidden, true);
    let btnRestore = findAll(card1, el => el.textContent === "Restaurar")[0];
    assert.strictEqual(btnRestore.hidden, true);

    // 2. Ajustar -5s no início e marcar Incluir no lote
    const btnStartMinus5 = findAll(card1, el => el.textContent === "-5s")[0];
    btnStartMinus5.dispatch("click");
    const chkBatch = findAll(card1, el => el.tagName === "INPUT" && el.type === "checkbox")[0];
    chkBatch.checked = true;
    chkBatch.dispatch("change");

    assert.strictEqual(card1.querySelector(".hl-range-label").textContent, "00:00:55 até 00:01:30 (35s)");
    assert.strictEqual(card1.querySelector(".hl-edited-badge").hidden, false);
    assert.strictEqual(btnRestore.hidden, false);
    assert.strictEqual(els["btn-batch-export"].textContent, "Exportar selecionados (1)");

    // 3. Re-render (simula trocar de vídeo / confirmSpeakerName / rebuildVoiceBank): preserva rascunho e lote
    sandbox.renderHighlights(1, highlights, 300, 30);
    card1 = grid.children[0];
    assert.strictEqual(card1.querySelector(".hl-range-label").textContent, "00:00:55 até 00:01:30 (35s)");
    assert.strictEqual(card1.querySelector(".hl-edited-badge").hidden, false);
    const chkAfterReload = findAll(card1, el => el.tagName === "INPUT" && el.type === "checkbox")[0];
    assert.strictEqual(chkAfterReload.checked, true);
    assert.strictEqual(els["btn-batch-export"].textContent, "Exportar selecionados (1)");

    // 4. Clicar em Restaurar remove rascunho, oculta Editado/Restaurar e volta aos tempos originais
    btnRestore = findAll(card1, el => el.textContent === "Restaurar")[0];
    btnRestore.dispatch("click");
    assert.strictEqual(card1.querySelector(".hl-range-label").textContent, "00:01:00 até 00:01:30 (30s)");
    assert.strictEqual(card1.querySelector(".hl-edited-badge").hidden, true);
    assert.strictEqual(btnRestore.hidden, true);
    assert.strictEqual(storageMap.get("banido_cut_drafts_v1_1"), undefined);

    // 5. Degradação segura quando localStorage lança erro
    throwStorage = true;
    sandbox.renderHighlights(1, highlights, 300, 30);
    findAll(grid.children[0], el => el.textContent === "-5s")[0].dispatch("click");
    throwStorage = false;

    // 6. Pré-visualizar no corte manual: +1 quadro em 30fps atualiza rótulo em 0.03s e grava HH:MM:SS.cc nos inputs
    body.children = [];
    sandbox.previewManualCut();
    const dialog = body.children[0];
    const rangeLabel = findAll(dialog, el => el.className.includes("clip-preview-range"))[0];
    const plusFrameBtns = findAll(dialog, el => el.textContent === "+1 quadro");
    plusFrameBtns[0].dispatch("click");
    assert.ok(rangeLabel.textContent.startsWith("00:01:00.03 até 00:01:30"), `Rótulo inesperado: ${rangeLabel.textContent}`);
    const applyBtn = findAll(dialog, el => el.textContent === "Usar estes tempos")[0];
    applyBtn.dispatch("click");
    assert.strictEqual(els["manual-cut-start"].value, "00:01:00.03");
    assert.strictEqual(els["manual-cut-end"].value, "00:01:30");

    // 7. Fila ativa em outro vídeo: mostra aviso compacto com Ver gravação e mantém lista vazia
    sandbox.activeVideoId = 1;
    activeBatchResponse = {
        job_id: "job123",
        video_id: 2,
        video_filename: "2026-11-19 20-00-00 - Forza Horizon 5.mkv",
        state: "running",
        total: 4,
        finished: 2,
        ok: 2,
        failed: 0,
        items: [{ start_sec: 10.33, end_sec: 20.67, title: "Drift", status: "running" }],
    };
    await sandbox.syncActiveBatchCut();
    assert.strictEqual(els["batch-active-notice"].hidden, false);
    assert.ok(els["batch-active-notice-text"].textContent.includes("Forza Horizon 5"));
    assert.ok(els["batch-active-notice-text"].textContent.includes("2 de 4 cortes"));
    assert.strictEqual(els["batch-cut-list"].children.length, 0);
    assert.strictEqual(els["btn-batch-cancel"].hidden, true);
    assert.strictEqual(els["btn-batch-export"].disabled, true);

    // Clicar em Ver gravação chama selectVideo(2)
    els["btn-batch-goto-video"].dispatch("click");
    assert.deepStrictEqual(selectedVideoCalls, [2]);

    // 8. Voltando ao vídeo 2: reconecta progresso (com centésimos) e exibe Cancelar fila
    sandbox.activeVideoId = 2;
    await sandbox.syncActiveBatchCut();
    assert.strictEqual(els["batch-active-notice"].hidden, true);
    assert.strictEqual(els["btn-batch-cancel"].hidden, false);
    assert.strictEqual(els["batch-cut-list"].children.length, 1);
    assert.ok(els["batch-cut-list"].children[0].textContent.includes("00:00:10.33 até 00:00:20.67"));

    // 9. HTTP 409 ao iniciar lote chama syncActiveBatchCut e reconecta sem toast de erro
    sandbox.resetBatchCutState();
    sandbox.renderHighlights(2, highlights, 300, 30);
    const chk2 = findAll(els["highlights-grid"].children[0], el => el.tagName === "INPUT" && el.type === "checkbox")[0];
    chk2.checked = true;
    chk2.dispatch("change");
    postBatchBehavior = "409";
    toasts.length = 0;
    await sandbox.startBatchCut();
    assert.strictEqual(els["btn-batch-cancel"].hidden, false);
    assert.strictEqual(toasts.length, 1);
    assert.strictEqual(toasts[0].opts.kind, "info");

    console.log(JSON.stringify({ ok: true }));
})().catch(err => {
    console.error(err);
    process.exit(1);
});
"""
    script = (
        f"const UTILS_SRC = {json.dumps(utils_js)};\n"
        f"const CLIP_PREVIEW_SRC = {json.dumps(clip_preview_js)};\n"
        f"const CUT_BATCH_SRC = {json.dumps(cut_batch_js)};\n"
        f"const HIGHLIGHTS_SRC = {json.dumps(highlights_js)};\n"
        f"{harness}"
    )
    assert _run_node(script)["ok"] is True
