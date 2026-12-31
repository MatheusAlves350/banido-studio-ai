"""Testes automatizados dos guardas de polling, transmissão banido:status e pausa por visibilidade."""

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


_FAKE_CLOCK_AND_DOM_JS = r"""
function createFakeEnv() {
    let now = 0;
    let nextTimerId = 1;
    const timers = new Map();
    let setIntervalCalls = 0;
    let clearTimeoutCalls = 0;

    function fakeSetTimeout(fn, delay = 0) {
        const id = nextTimerId++;
        timers.set(id, { id, fn, runAt: now + Math.max(0, Number(delay) || 0) });
        return id;
    }

    function fakeClearTimeout(id) {
        if (id != null && timers.delete(id)) {
            clearTimeoutCalls += 1;
        }
    }

    function fakeSetInterval() {
        setIntervalCalls += 1;
        throw new Error("setInterval nao deve ser usado nos loops de polling");
    }

    function fakeClearInterval(id) {
        fakeClearTimeout(id);
    }

    async function flushMicrotasks(rounds = 12) {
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
    const winListeners = new Map();
    const elements = new Map();

    function makeEl(id = "", tag = "div") {
        const listeners = new Map();
        const attrs = new Map();
        const classes = new Set();
        const el = {
            id,
            tagName: tag.toUpperCase(),
            style: {},
            dataset: {},
            children: [],
            innerHTML: "",
            innerText: "",
            textContent: "",
            value: "",
            checked: false,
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
                toggle(c, force) {
                    if (force === undefined) {
                        if (classes.has(c)) classes.delete(c); else classes.add(c);
                    } else if (force) classes.add(c);
                    else classes.delete(c);
                },
                contains(c) { return classes.has(c); },
            },
            setAttribute(k, v) { attrs.set(k, String(v)); },
            getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
            getBoundingClientRect() { return { top: 0, left: 0, width: 0, height: 0, bottom: 0, right: 0 }; },
            hasAttribute(k) { return attrs.has(k); },
            removeAttribute(k) { attrs.delete(k); },
            addEventListener(type, fn) {
                if (!listeners.has(type)) listeners.set(type, []);
                listeners.get(type).push(fn);
            },
            dispatchEvent(ev) {
                (listeners.get(ev.type) || []).forEach(fn => fn(ev));
                return true;
            },
            appendChild(child) {
                child.parentNode = el;
                el.children.push(child);
                return child;
            },
            insertBefore(child, ref) {
                child.parentNode = el;
                const idx = el.children.indexOf(ref);
                if (idx === -1) el.children.push(child);
                else el.children.splice(idx, 0, child);
                return child;
            },
            replaceChildren(...nodes) {
                el.children = [];
                nodes.forEach(n => {
                    if (n && n.isFragment) {
                        n.children.forEach(c => { c.parentNode = el; el.children.push(c); });
                    } else if (n) {
                        n.parentNode = el;
                        el.children.push(n);
                    }
                });
            },
            replaceWith() {},
            querySelector() { return null; },
            querySelectorAll() { return []; },
            closest() { return null; },
            contains() { return false; },
            showModal() { el.open = true; },
            close() {
                el.open = false;
                el.dispatchEvent({ type: "close" });
            },
            focus() {},
            remove() {},
        };
        if (id) elements.set(id, el);
        return el;
    }

    const body = makeEl("body", "body");

    const document = {
        hidden: false,
        body,
        activeElement: body,
        getElementById(id) {
            if (!elements.has(id)) makeEl(id);
            return elements.get(id);
        },
        createElement(tag) {
            return makeEl("", tag);
        },
        createDocumentFragment() {
            return {
                isFragment: true,
                children: [],
                appendChild(c) { this.children.push(c); return c; },
            };
        },
        querySelector() { return null; },
        querySelectorAll() { return []; },
        addEventListener(type, fn) {
            if (!docListeners.has(type)) docListeners.set(type, []);
            docListeners.get(type).push(fn);
        },
        dispatchEvent(ev) {
            (docListeners.get(ev.type) || []).forEach(fn => fn(ev));
            return true;
        },
    };

    class FakeCustomEvent {
        constructor(type, init = {}) {
            this.type = type;
            this.detail = init.detail;
        }
    }

    const window = {
        addEventListener(type, fn) {
            if (!winListeners.has(type)) winListeners.set(type, []);
            winListeners.get(type).push(fn);
        },
        dispatchEvent(ev) {
            (winListeners.get(ev.type) || []).forEach(fn => fn(ev));
            return true;
        },
    };

    function setHidden(hidden) {
        document.hidden = hidden;
        document.dispatchEvent({ type: "visibilitychange" });
    }

    global.setTimeout = fakeSetTimeout;
    global.clearTimeout = fakeClearTimeout;
    global.setInterval = fakeSetInterval;
    global.clearInterval = fakeClearInterval;
    global.document = document;
    global.window = window;
    global.CustomEvent = FakeCustomEvent;

    return {
        document,
        window,
        elements,
        makeEl,
        setHidden,
        advanceBy,
        flushMicrotasks,
        getStats: () => ({
            now,
            pendingTimers: timers.size,
            setIntervalCalls,
            clearTimeoutCalls,
        }),
    };
}
"""


def test_idle_rates_visibility_pause_and_shared_status_broadcast():
    state_js = (JS_DIR / "state.js").read_text(encoding="utf-8")
    status_js = (JS_DIR / "status.js").read_text(encoding="utf-8")
    avisos_js = (STATIC_DIR / "avisos.js").read_text(encoding="utf-8")
    fila_js = (STATIC_DIR / "fila.js").read_text(encoding="utf-8")

    script = (
        _FAKE_CLOCK_AND_DOM_JS
        + r"""
const env = createFakeEnv();
const toasts = [];
const dismissedToasts = [];
const loadVideosCalls = [];
const fetchVideoDetailsCalls = [];
const statusEvents = [];

function escapeHtml(s) { return String(s ?? ""); }
function formatDuration(s) { return `${s || 0}s`; }
function setupEventListeners() {}
function loadSettings() {}
function loadGameHistory() {}
function loadVideos(sync) { loadVideosCalls.push(sync); }
function fetchVideoDetails(id, inc) { fetchVideoDetailsCalls.push([id, inc]); }
function showToast(text, opts) { toasts.push({ text, opts }); }
function dismissToast(id) { dismissedToasts.push(id); }
function showInlineFeedback() {}
function confirmDialog() { return Promise.resolve(true); }
function openDialogModal(m) { m.open = true; }
function closeDialog(m) { m.close(); }
function createLabeledField({ control }) { return { wrapper: control }; }

let statusCalls = 0;
let queueCalls = 0;
let historyCalls = 0;
let currentStatus = { active_count: 0, active_jobs: [], total_jobs: 2, batch_audio_active: false };
let currentQueue = { items: [], settings: {}, pending_power: null };
let currentHistory = { jobs: [{ status: "completed", filename: "partida.mkv" }] };

global.fetch = async (url) => {
    if (url === "/api/status") {
        statusCalls += 1;
        return { ok: true, json: async () => ({ ...currentStatus }) };
    }
    if (url === "/api/queue") {
        queueCalls += 1;
        return { ok: true, json: async () => ({ ...currentQueue }) };
    }
    if (url === "/api/history?limit=1") {
        historyCalls += 1;
        return { ok: true, json: async () => ({ ...currentHistory }) };
    }
    return { ok: true, json: async () => ({}) };
};

async function apiJson(url) {
    const res = await fetch(url);
    return res.json();
}

window.addEventListener("banido:status", (ev) => statusEvents.push(ev.detail));
"""
        + "\n"
        + state_js
        + "\n"
        + status_js
        + "\n"
        + avisos_js
        + "\n"
        + fila_js
        + r"""
(async () => {
    const host = env.document.getElementById("btn-open-history");
    env.document.body.appendChild(host);

    env.document.dispatchEvent({ type: "DOMContentLoaded" });
    // Janela de 60s visível e ociosa (0ms até 59999ms: 20 ticks de 3s + 4 ticks de 15s)
    await env.advanceBy(59999);
    const idleVisible = {
        statusCalls,
        queueCalls,
        historyCalls,
        statusEvents: statusEvents.length,
        setIntervalCalls: env.getStats().setIntervalCalls,
    };

    // Alterna para aba oculta por 60s -> zero requisições
    statusCalls = 0;
    queueCalls = 0;
    env.setHidden(true);
    await env.advanceBy(60000);
    const hiddenCounts = {
        statusCalls,
        queueCalls,
        pendingTimers: env.getStats().pendingTimers,
    };

    // Retorna para a aba -> atualização imediata de status e fila
    env.setHidden(false);
    await env.flushMicrotasks();
    const afterResume = { statusCalls, queueCalls };

    // Job fica ativo, aba oculta, job conclui no backend, aba volta -> toast de conclusão aparece
    currentStatus = { active_count: 1, active_jobs: [{ elapsed_sec: 10 }], total_jobs: 3, batch_audio_active: true, batch_job: { progress_pct: 0.5, last_step: "Norm", elapsed_sec: 5 } };
    await pollServerStatus();
    env.setHidden(true);
    await env.advanceBy(15000);

    currentStatus = { active_count: 0, active_jobs: [], total_jobs: 3, batch_audio_active: false };
    currentQueue = { items: [], settings: {}, pending_power: { action: "shutdown", seconds_left: 45 } };
    activeVideoId = 7;
    env.setHidden(false);
    await env.flushMicrotasks();

    // Job falha na próxima transição -> toast de erro
    currentStatus = { active_count: 1, active_jobs: [{ elapsed_sec: 2 }], total_jobs: 4, batch_audio_active: false };
    await pollServerStatus();
    currentStatus = { active_count: 0, active_jobs: [], total_jobs: 4, batch_audio_active: false };
    currentHistory = { jobs: [{ status: "error", filename: "erro.mkv", error_friendly: "Sem VRAM" }] };
    await pollServerStatus();
    await env.flushMicrotasks();

    console.log(JSON.stringify({
        idleVisible,
        hiddenCounts,
        afterResume,
        toasts,
        batchAudioDoneSynced: loadVideosCalls.includes(true) && fetchVideoDetailsCalls.some(([id, inc]) => id === 7 && inc === true),
    }));
})();
"""
    )

    out = _run_node(script)
    assert out["idleVisible"]["statusCalls"] == 20
    assert out["idleVisible"]["queueCalls"] == 4
    assert out["idleVisible"]["historyCalls"] == 0
    assert out["idleVisible"]["statusEvents"] == 20
    assert out["idleVisible"]["setIntervalCalls"] == 0

    assert out["hiddenCounts"]["statusCalls"] == 0
    assert out["hiddenCounts"]["queueCalls"] == 0
    assert out["hiddenCounts"]["pendingTimers"] == 0

    assert out["afterResume"]["statusCalls"] == 1
    assert out["afterResume"]["queueCalls"] == 1

    toast_texts = [t["text"] for t in out["toasts"]]
    assert any("Processamento concluído: partida.mkv" in t for t in toast_texts)
    assert any("O processamento falhou: erro.mkv. Sem VRAM" in t for t in toast_texts)
    assert any("O PC vai desligar em 45 s." in t for t in toast_texts)
    assert out["batchAudioDoneSynced"] is True


def test_single_flight_under_4s_latency_for_all_pollers():
    state_js = (JS_DIR / "state.js").read_text(encoding="utf-8")
    status_js = (JS_DIR / "status.js").read_text(encoding="utf-8")
    utils_js = (JS_DIR / "utils.js").read_text(encoding="utf-8")
    api_js = (JS_DIR / "api.js").read_text(encoding="utf-8")
    videos_js = (JS_DIR / "videos.js").read_text(encoding="utf-8")
    cut_batch_js = (JS_DIR / "cut_batch.js").read_text(encoding="utf-8")
    fila_js = (STATIC_DIR / "fila.js").read_text(encoding="utf-8")

    script = (
        _FAKE_CLOCK_AND_DOM_JS
        + r"""
const env = createFakeEnv();
function setupEventListeners() {}
function loadSettings() {}
function loadGameHistory() {}
function loadVideos() {}
function showToast() {}
function dismissToast() {}
function showInlineFeedback() {}
function confirmDialog() { return Promise.resolve(true); }
function openDialogModal(m) { m.open = true; }
function closeDialog(m) { m.close(); }
function createLabeledField({ control }) { return { wrapper: control }; }
function describeCutVerification() { return ""; }
function renderCompletedVideo() {}

const inFlight = { status: 0, queue: 0, video: 0, logs: 0, batch: 0 };
const maxInFlight = { status: 0, queue: 0, video: 0, logs: 0, batch: 0 };
const totalCalls = { status: 0, queue: 0, video: 0, logs: 0, batch: 0 };

function delayedJson(key, payload, delayMs = 4000) {
    inFlight[key] += 1;
    totalCalls[key] += 1;
    if (inFlight[key] > maxInFlight[key]) maxInFlight[key] = inFlight[key];
    return new Promise((resolve) => {
        setTimeout(() => {
            inFlight[key] -= 1;
            resolve({ ok: true, json: async () => payload });
        }, delayMs);
    });
}

global.fetch = (url, opts) => {
    if (url === "/api/status") {
        return delayedJson("status", { active_count: 1, active_jobs: [{ elapsed_sec: 1 }], total_jobs: 1 });
    }
    if (url === "/api/queue") {
        return delayedJson("queue", { items: [], settings: {}, pending_power: null });
    }
    if (url.startsWith("/api/video/")) {
        return delayedJson("video", { id: 1, filename: "v.mkv", status: "processing", progress_pct: 0.5, size_gb: 1 });
    }
    if (url.startsWith("/api/logs/video/")) {
        return delayedJson("logs", { has_job: true, job: { id: 1, status: "running", elapsed_sec: 5, engine: "gemini" }, log_text: "ok" });
    }
    if (url === "/api/cut/batch" && opts && opts.method === "POST") {
        return Promise.resolve({ ok: true, json: async () => ({ job_id: "b1", state: "running", finished: 0, total: 1, ok: 0, failed: 0, items: [] }) });
    }
    if (url === "/api/cut/batch/b1") {
        return delayedJson("batch", { job_id: "b1", state: "running", finished: 0, total: 1, ok: 0, failed: 0, items: [] });
    }
    return Promise.resolve({ ok: true, json: async () => ({}) });
};

async function apiJson(url) {
    const res = await fetch(url);
    return res.json();
}
"""
        + "\n"
        + state_js
        + "\n"
        + api_js
        + "\n"
        + utils_js
        + "\n"
        + status_js
        + "\n"
        + videos_js
        + "\n"
        + cut_batch_js
        + "\n"
        + fila_js
        + r"""
(async () => {
    const host = env.document.getElementById("btn-open-history");
    env.document.body.appendChild(host);
    env.document.dispatchEvent({ type: "DOMContentLoaded" });
    await env.flushMicrotasks();

    // Chamadas manuais concorrentes durante atraso de 4s em /api/status
    pollServerStatus();
    pollServerStatus();

    // Inicia polling de vídeo (1.5s) e corte em lote (2s) com atraso de 4s
    allVideos = [{ id: 1, filename: "v.mkv", status: "processing", size_gb: 1 }];
    const selP = selectVideo(1);
    await env.advanceBy(8500);
    await selP;

    const cb = { checked: true, addEventListener() {} };
    registerBatchCard(cb, () => ({ startSec: 0, endSec: 10 }), "Corte 1");
    await startBatchCut();

    // Avança 12s com todos os endpoints levando 4s
    await env.advanceBy(12000);

    console.log(JSON.stringify({ maxInFlight, totalCalls, setIntervalCalls: env.getStats().setIntervalCalls }));
})();
"""
    )

    out = _run_node(script)
    assert out["setIntervalCalls"] == 0
    for key in ("status", "queue", "video", "logs", "batch"):
        assert out["totalCalls"][key] >= 2, f"Esperadas multiplas chamadas para {key}, obtido {out['totalCalls']}"
        assert out["maxInFlight"][key] == 1, f"Concorrencia indevida em {key}: {out['maxInFlight']}"


def test_videos_stale_response_guard_stop_helper_and_cut_batch_hidden_button():
    state_js = (JS_DIR / "state.js").read_text(encoding="utf-8")
    utils_js = (JS_DIR / "utils.js").read_text(encoding="utf-8")
    api_js = (JS_DIR / "api.js").read_text(encoding="utf-8")
    videos_js = (JS_DIR / "videos.js").read_text(encoding="utf-8")
    processing_js = (JS_DIR / "processing.js").read_text(encoding="utf-8")
    cut_batch_js = (JS_DIR / "cut_batch.js").read_text(encoding="utf-8")

    script = (
        _FAKE_CLOCK_AND_DOM_JS
        + r"""
const env = createFakeEnv();
let statusPollCalls = 0;
function setupEventListeners() {}
function loadSettings() {}
function loadGameHistory() {}
function loadVideos() {}
function pollServerStatus() { statusPollCalls += 1; }
function showToast() {}
function confirmDialog() { return Promise.resolve(true); }
function describeCutVerification() { return ""; }
function renderCompletedVideo() {}

let batchGetCalls = 0;
let batchState = "running";
let pendingResolveVideo1Details = null;
const pendingResolveVideo1Logs = [];

global.fetch = (url, opts) => {
    if (url.startsWith("/api/video/1")) {
        return new Promise((resolve) => {
            pendingResolveVideo1Details = () => resolve({
                ok: true,
                json: async () => ({ id: 1, filename: "video_antigo.mkv", status: "processing", progress_pct: 0.2, size_gb: 1 }),
            });
        });
    }
    if (url.startsWith("/api/logs/video/1")) {
        return new Promise((resolve) => {
            pendingResolveVideo1Logs.push(() => resolve({
                ok: true,
                json: async () => ({ has_job: true, job: { id: 1, status: "running", elapsed_sec: 1, engine: "gemini" }, log_text: "LOG_VIDEO_1" }),
            }));
        });
    }
    if (url.startsWith("/api/video/2")) {
        return Promise.resolve({
            ok: true,
            json: async () => ({ id: 2, filename: "video_novo.mkv", status: "processing", progress_pct: 0.7, size_gb: 2 }),
        });
    }
    if (url.startsWith("/api/logs/video/2")) {
        return Promise.resolve({
            ok: true,
            json: async () => ({ has_job: true, job: { id: 2, status: "running", elapsed_sec: 9, engine: "gemini" }, log_text: "LOG_VIDEO_2" }),
        });
    }
    if (url === "/api/reset/2" && opts && opts.method === "POST") {
        return Promise.resolve({ ok: true, json: async () => ({ ok: true }) });
    }
    if (url === "/api/cut/batch" && opts && opts.method === "POST") {
        return Promise.resolve({ ok: true, json: async () => ({ job_id: "job-cut", state: "running", finished: 0, total: 1, ok: 0, failed: 0, items: [] }) });
    }
    if (url === "/api/cut/batch/job-cut") {
        batchGetCalls += 1;
        return Promise.resolve({ ok: true, json: async () => ({ job_id: "job-cut", state: batchState, finished: batchState === "done" ? 1 : 0, total: 1, ok: batchState === "done" ? 1 : 0, failed: 0, items: [] }) });
    }
    return Promise.resolve({ ok: true, json: async () => ({}) });
};
"""
        + "\n"
        + state_js
        + "\n"
        + api_js
        + "\n"
        + utils_js
        + "\n"
        + videos_js
        + "\n"
        + processing_js
        + "\n"
        + cut_batch_js
        + r"""
(async () => {
    allVideos = [
        { id: 1, filename: "video_antigo.mkv", status: "processing", size_gb: 1 },
        { id: 2, filename: "video_novo.mkv", status: "processing", size_gb: 2 },
    ];

    // 1. Seleciona vídeo 1 (atrasado) e troca imediatamente para vídeo 2
    const p1 = selectVideo(1);
    const p1Logs = fetchVideoLogs(1);
    await env.flushMicrotasks();
    await selectVideo(2);

    // Agora as respostas atrasadas do vídeo 1 chegam
    pendingResolveVideo1Details();
    pendingResolveVideo1Logs.forEach(fn => fn());
    await p1;
    await p1Logs;

    const headerAfterStale = env.document.getElementById("active-video-header").innerHTML;
    const consoleAfterStale = env.document.getElementById("console-output").innerHTML;

    // 2. resetProcessing deve cancelar o polling de vídeo via stopVideoPolling (clearTimeout)
    const beforeResetClearCalls = env.getStats().clearTimeoutCalls;
    await resetProcessing(true);
    const clearCallsIncreased = env.getStats().clearTimeoutCalls > beforeResetClearCalls;
    stopVideoPolling();

    // 3. cut_batch: manter #btn-batch-export desabilitado mesmo com aba oculta e pausar polling
    const cb = { checked: true, addEventListener() {} };
    registerBatchCard(cb, () => ({ startSec: 1, endSec: 5 }), "Corte A");
    await startBatchCut();
    const btn = env.document.getElementById("btn-batch-export");
    const disabledWhileVisible = btn.disabled;

    env.setHidden(true);
    updateBatchButton();
    const disabledWhileHidden = btn.disabled;
    const batchCallsBeforeHiddenWait = batchGetCalls;
    await env.advanceBy(60000);
    const batchCallsDuringHidden = batchGetCalls - batchCallsBeforeHiddenWait;

    // Ao voltar para a aba visível, dispara atualização imediata; ao concluir, reabilita o botão
    batchState = "done";
    env.setHidden(false);
    await env.flushMicrotasks();
    const batchCallsAfterResume = batchGetCalls - batchCallsBeforeHiddenWait;
    const disabledAfterDone = btn.disabled;

    console.log(JSON.stringify({
        headerAfterStale,
        consoleAfterStale,
        clearCallsIncreased,
        disabledWhileVisible,
        disabledWhileHidden,
        batchCallsDuringHidden,
        batchCallsAfterResume,
        disabledAfterDone,
    }));
})();
"""
    )

    out = _run_node(script)
    assert "video_novo.mkv" in out["headerAfterStale"]
    assert "video_antigo.mkv" not in out["headerAfterStale"]
    assert "LOG_VIDEO_2" in out["consoleAfterStale"]
    assert "LOG_VIDEO_1" not in out["consoleAfterStale"]
    assert out["clearCallsIncreased"] is True
    assert out["disabledWhileVisible"] is True
    assert out["disabledWhileHidden"] is True
    assert out["batchCallsDuringHidden"] == 0
    assert out["batchCallsAfterResume"] == 1
    assert out["disabledAfterDone"] is False


def test_cut_batch_poll_retries_transient_errors_and_stops_on_limit_or_404():
    api_js = (JS_DIR / "api.js").read_text(encoding="utf-8")
    utils_js = (JS_DIR / "utils.js").read_text(encoding="utf-8")
    cut_batch_js = (JS_DIR / "cut_batch.js").read_text(encoding="utf-8")

    script = (
        _FAKE_CLOCK_AND_DOM_JS
        + r"""
const env = createFakeEnv();
const toasts = [];
let activeVideoId = 1;

function describeCutVerification() { return ""; }

let currentJobSeq = 0;
let pollCalls = 0;
let pollPlan = [];
let pendingRejectStale = null;

global.fetch = (url, opts) => {
    if (url === "/api/cut/batch" && opts && opts.method === "POST") {
        currentJobSeq += 1;
        const jobId = `job-${currentJobSeq}`;
        return Promise.resolve({
            ok: true,
            status: 200,
            headers: { get: () => "application/json" },
            json: async () => ({
                job_id: jobId,
                state: "running",
                finished: 0,
                total: 2,
                ok: 0,
                failed: 0,
                items: [],
            }),
        });
    }
    if (url.startsWith("/api/cut/batch/")) {
        pollCalls += 1;
        const step = pollPlan.shift() || { type: "running" };
        if (step.type === "network") {
            return Promise.reject(new TypeError("Failed to fetch"));
        }
        if (step.type === "http") {
            return Promise.resolve({
                ok: false,
                status: step.status,
                headers: { get: () => "application/json" },
                json: async () => ({ detail: step.detail || `HTTP ${step.status}` }),
            });
        }
        if (step.type === "pending_error") {
            return new Promise((_, reject) => {
                pendingRejectStale = () => reject(new TypeError("stale network error"));
            });
        }
        const jobId = url.split("/").pop();
        return Promise.resolve({
            ok: true,
            status: 200,
            headers: { get: () => "application/json" },
            json: async () => ({
                job_id: jobId,
                state: step.state || "running",
                finished: step.state === "done" ? 2 : 1,
                total: 2,
                ok: step.state === "done" ? 2 : 1,
                failed: 0,
                items: [],
            }),
        });
    }
    return Promise.resolve({ ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => ({}) });
};
"""
        + "\n"
        + api_js
        + "\n"
        + utils_js
        + "\n"
        + cut_batch_js
        + r"""
(async () => {
    showToast = (text, opts) => { toasts.push({ text, opts }); };
    const btn = env.document.getElementById("btn-batch-export");
    const cb = { checked: true, addEventListener() {} };
    registerBatchCard(cb, () => ({ startSec: 0, endSec: 15 }), "Corte 1");

    // 1. 4 falhas transitórias consecutivas -> continua ativo e botão desabilitado; 5ª resposta ok recupera e zera contador
    pollPlan = [
        { type: "network" },
        { type: "http", status: 503, detail: "Temporariamente indisponível" },
        { type: "network" },
        { type: "http", status: 500, detail: "Erro temporário" },
        { type: "running" },
        // Depois do sucesso, tolera mais 4 falhas transitórias e só encerra na 5ª consecutiva
        { type: "network" },
        { type: "network" },
        { type: "http", status: 502 },
        { type: "network" },
        { type: "http", status: 503 },
    ];
    await startBatchCut();
    await env.advanceBy(8000); // 4 polls falhando (2s, 4s, 6s, 8s)
    const after4Failures = {
        pollCalls,
        active: batchPollActive,
        disabled: btn.disabled,
        toastCount: toasts.length,
    };

    await env.advanceBy(2000); // 5º poll com sucesso (10s)
    const afterRecovery = {
        pollCalls,
        active: batchPollActive,
        disabled: btn.disabled,
        toastCount: toasts.length,
    };

    await env.advanceBy(8000); // mais 4 falhas consecutivas após recuperação (12s..18s)
    const after4MoreFailures = {
        pollCalls,
        active: batchPollActive,
        disabled: btn.disabled,
        toastCount: toasts.length,
    };

    await env.advanceBy(2000); // 5ª falha consecutiva (20s) -> encerra
    const callsAt5thFailure = pollCalls;
    await env.advanceBy(10000); // não deve mais fazer polling
    const after5thFailure = {
        pollCalls,
        stoppedPolling: pollCalls === callsAt5thFailure,
        active: batchPollActive,
        disabled: btn.disabled,
        toastCount: toasts.length,
        lastToast: toasts[toasts.length - 1]?.text || "",
    };

    // 2. Erro HTTP 404 encerra imediatamente na 1ª tentativa
    pollCalls = 0;
    pollPlan = [{ type: "http", status: 404, detail: "Lote não encontrado" }];
    await startBatchCut();
    await env.advanceBy(2000);
    const callsAfter404 = pollCalls;
    await env.advanceBy(10000);
    const after404 = {
        pollCalls,
        stoppedImmediately: callsAfter404 === 1 && pollCalls === 1,
        active: batchPollActive,
        disabled: btn.disabled,
        toastCount: toasts.length,
        lastToast: toasts[toasts.length - 1]?.text || "",
    };

    // 3. Erro atrasado após resetBatchCutState é descartado sem toast
    pollCalls = 0;
    pollPlan = [{ type: "pending_error" }];
    await startBatchCut();
    await env.advanceBy(2000);
    resetBatchCutState();
    pendingRejectStale();
    await env.flushMicrotasks();
    await env.advanceBy(6000);
    const afterStaleError = {
        toastCount: toasts.length,
        active: batchPollActive,
        pendingTimers: env.getStats().pendingTimers,
    };

    console.log(JSON.stringify({
        setIntervalCalls: env.getStats().setIntervalCalls,
        after4Failures,
        afterRecovery,
        after4MoreFailures,
        after5thFailure,
        after404,
        afterStaleError,
    }));
})();
"""
    )

    out = _run_node(script)
    assert out["setIntervalCalls"] == 0

    assert out["after4Failures"]["pollCalls"] == 4
    assert out["after4Failures"]["active"] is True
    assert out["after4Failures"]["disabled"] is True
    assert out["after4Failures"]["toastCount"] == 0

    assert out["afterRecovery"]["pollCalls"] == 5
    assert out["afterRecovery"]["active"] is True
    assert out["afterRecovery"]["disabled"] is True
    assert out["afterRecovery"]["toastCount"] == 0

    assert out["after4MoreFailures"]["pollCalls"] == 9
    assert out["after4MoreFailures"]["active"] is True
    assert out["after4MoreFailures"]["disabled"] is True
    assert out["after4MoreFailures"]["toastCount"] == 0

    assert out["after5thFailure"]["pollCalls"] == 10
    assert out["after5thFailure"]["stoppedPolling"] is True
    assert out["after5thFailure"]["active"] is False
    assert out["after5thFailure"]["disabled"] is False
    assert out["after5thFailure"]["toastCount"] == 1
    assert "Erro ao acompanhar a fila de cortes:" in out["after5thFailure"]["lastToast"]

    assert out["after404"]["stoppedImmediately"] is True
    assert out["after404"]["active"] is False
    assert out["after404"]["disabled"] is False
    assert out["after404"]["toastCount"] == 2
    assert "Erro ao acompanhar a fila de cortes:" in out["after404"]["lastToast"]

    assert out["afterStaleError"]["toastCount"] == 2
    assert out["afterStaleError"]["active"] is False
    assert out["afterStaleError"]["pendingTimers"] == 0


def test_wait_for_server_and_reload_single_flight_and_single_terminal_callback():
    utils_js = (JS_DIR / "utils.js").read_text(encoding="utf-8")

    script = (
        _FAKE_CLOCK_AND_DOM_JS
        + r"""
const env = createFakeEnv();
Date.now = () => env.getStats().now;

let reloadCalls = 0;
global.location = {
    reload() {
        reloadCalls += 1;
    },
};

let inFlight = 0;
let maxInFlight = 0;
let totalCalls = 0;
let responsePlan = [];

global.fetch = (url) => {
    if (url !== "/api/status") {
        return Promise.resolve({ ok: true, status: 200 });
    }
    inFlight += 1;
    totalCalls += 1;
    if (inFlight > maxInFlight) maxInFlight = inFlight;
    const step = responsePlan.shift() || { ok: false, error: true, delayMs: 2500 };
    return new Promise((resolve, reject) => {
        setTimeout(() => {
            inFlight -= 1;
            if (step.error) {
                reject(new TypeError("connection refused"));
            } else {
                resolve({ ok: Boolean(step.ok), status: step.status || (step.ok ? 200 : 500) });
            }
        }, step.delayMs ?? 2500);
    });
};
"""
        + "\n"
        + utils_js
        + r"""
(async () => {
    // Cenário 1: servidor cai e volta com /api/status lento (2500ms) -> reload único, concorrência máxima 1
    let timeoutCalls1 = 0;
    responsePlan = [
        { error: true, delayMs: 2500 },
        { ok: true, status: 200, delayMs: 2500 },
        { ok: true, status: 200, delayMs: 2500 },
    ];
    waitForServerAndReload(15000, () => {
        timeoutCalls1 += 1;
    });
    await env.advanceBy(20000);
    const reloadScenario = {
        totalCalls,
        maxInFlight,
        reloadCalls,
        timeoutCalls: timeoutCalls1,
        pendingTimers: env.getStats().pendingTimers,
        setIntervalCalls: env.getStats().setIntervalCalls,
    };

    // Cenário 2: servidor nunca volta com /api/status lento (2500ms) -> onTimeout único, zero reload
    inFlight = 0;
    maxInFlight = 0;
    totalCalls = 0;
    reloadCalls = 0;
    let timeoutCalls2 = 0;
    responsePlan = [
        { error: true, delayMs: 2500 },
        { error: true, delayMs: 2500 },
        { error: true, delayMs: 2500 },
    ];
    waitForServerAndReload(5000, () => {
        timeoutCalls2 += 1;
    });
    await env.advanceBy(20000);
    const timeoutScenario = {
        totalCalls,
        maxInFlight,
        reloadCalls,
        timeoutCalls: timeoutCalls2,
        pendingTimers: env.getStats().pendingTimers,
        setIntervalCalls: env.getStats().setIntervalCalls,
    };

    console.log(JSON.stringify({ reloadScenario, timeoutScenario }));
})();
"""
    )

    out = _run_node(script)

    r = out["reloadScenario"]
    assert r["setIntervalCalls"] == 0
    assert r["maxInFlight"] == 1
    assert r["totalCalls"] == 2
    assert r["reloadCalls"] == 1
    assert r["timeoutCalls"] == 0
    assert r["pendingTimers"] == 0

    t = out["timeoutScenario"]
    assert t["setIntervalCalls"] == 0
    assert t["maxInFlight"] == 1
    assert t["totalCalls"] == 2
    assert t["reloadCalls"] == 0
    assert t["timeoutCalls"] == 1
    assert t["pendingTimers"] == 0
