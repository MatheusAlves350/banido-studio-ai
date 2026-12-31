"""Testes de regressão para paralelização de requisições em videos.js e processing.js.

Executa os scripts reais do frontend em Node com `apiJson` instrumentado e relógio
simulado para validar a redução de ondas sequenciais, preservação do curto-circuito
de logs em vídeos concluídos, ausência de chamadas duplicadas de mosaicos, tolerância
a falhas parciais e descarte de respostas antigas em trocas rápidas de vídeo.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS_DIR = Path(__file__).resolve().parent.parent / "app" / "static" / "js"


def _run_node(script: str) -> dict:
    if not shutil.which("node"):
        pytest.skip("node ausente no ambiente")
    res = subprocess.run(
        ["node"],
        input=script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=30,
    )
    assert res.returncode == 0, f"Node falhou:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    lines = [line for line in res.stdout.splitlines() if line.strip()]
    return json.loads(lines[-1])


def _load_js(*names: str) -> str:
    return "\n".join((JS_DIR / name).read_text(encoding="utf-8") for name in names)


_HARNESS_PREFIX = r"""
function createWaterfallEnv() {
    let now = 0;
    let nextTimerId = 1;
    const timers = new Map();

    function fakeSetTimeout(fn, delay = 0) {
        const id = nextTimerId++;
        timers.set(id, { id, fn, runAt: now + Math.max(0, Number(delay) || 0) });
        return id;
    }

    function fakeClearTimeout(id) {
        if (id != null) timers.delete(id);
    }

    async function flushMicrotasks(rounds = 20) {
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
            isConnected: true,
            scrollTop: 0,
            scrollHeight: 0,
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
                el.children.push(child);
                return child;
            },
            append(...nodes) {
                nodes.forEach(n => {
                    if (n && n.isFragment) {
                        el.children.push(...n.children);
                    } else if (n !== undefined && n !== null) {
                        el.children.push(n);
                    }
                });
            },
            replaceChildren(...nodes) {
                el.children = [];
                nodes.forEach(n => {
                    if (n && n.isFragment) {
                        el.children.push(...n.children);
                    } else if (n) {
                        el.children.push(n);
                    }
                });
            },
            querySelector() { return makeEl("", "input"); },
            querySelectorAll() { return []; },
            closest() { return null; },
            focus() {},
        };
        if (id) elements.set(id, el);
        return el;
    }

    const document = {
        hidden: false,
        body: makeEl("body", "body"),
        getElementById(id) {
            if (/^(?:title-option|radio-option)-\d+$/.test(String(id || ""))) {
                return elements.get(id) || null;
            }
            if (!elements.has(id)) makeEl(id);
            return elements.get(id);
        },
        createElement(tag) {
            return makeEl("", tag);
        },
        createTextNode(text) {
            return { nodeType: 3, textContent: String(text) };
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

    const window = {
        addEventListener() {},
        dispatchEvent() { return true; },
    };

    global.setTimeout = fakeSetTimeout;
    global.clearTimeout = fakeClearTimeout;
    global.document = document;
    global.window = window;

    // Stubs mínimos de UI/auxiliares fora do escopo de rede
    global.STATUS_LABELS = {
        processing: "Processando",
        completed: "Pronto",
        error: "Erro",
        unprocessed: "Novo",
    };
    global.TITLE_STYLE_LABELS = ["Direto"];
    global.showToast = () => {};
    global.dismissToast = () => {};
    global.showInlineFeedback = () => {};
    global.reportLoadError = () => {};
    global.formatApiError = (e) => String(e && e.message ? e.message : e);
    global.confirmDialog = async () => true;
    global.resetBatchCutState = () => {};
    global.renderSpeakers = () => {};
    global.renderHighlights = () => {};
    global.renderChapters = () => {};
    global.renderTopics = () => {};
    global.showGlossarySuggestions = () => {};
    global.setupTranscriptExplorer = () => {};
    global.renderThumbnails = () => {};
    global.renderPublishPack = () => {};
    global.transcriptEdits = {};
    global.pollServerStatus = () => apiJson("/api/status");

    const requests = [];
    let handler = async () => ({});

    global.apiJson = (url, opts = {}) => {
        const method = (opts && opts.method) || "GET";
        const body = opts && opts.body ? opts.body : null;
        const entry = { url, method, body, startAt: now, endAt: null };
        requests.push(entry);
        return new Promise((resolve, reject) => {
            Promise.resolve()
                .then(() => handler(url, opts, entry))
                .then((res) => {
                    const delay = res && typeof res === "object" && "__delay" in res ? res.__delay : 50;
                    const payload = res && typeof res === "object" && "__payload" in res ? res.__payload : res;
                    const err = res && typeof res === "object" && "__error" in res ? res.__error : null;
                    fakeSetTimeout(() => {
                        entry.endAt = now;
                        if (err) reject(err);
                        else resolve(payload);
                    }, delay);
                })
                .catch((err) => {
                    entry.endAt = now;
                    reject(err);
                });
        });
    };

    function clearRequests() {
        requests.length = 0;
    }

    function countWaves(list = requests) {
        return new Set(list.map(r => r.startAt)).size;
    }

    return {
        document,
        requests,
        clearRequests,
        countWaves,
        advanceBy,
        flushMicrotasks,
        setHandler(fn) { handler = fn; },
        getNow: () => now,
        getPendingTimerDelays: () => Array.from(timers.values()).map(t => t.runAt - now),
    };
}
const env = createWaterfallEnv();
"""


def test_select_video_processing_and_poll_tick_run_in_single_wave():
    scripts = _load_js("state.js", "utils.js", "videos.js", "tokens.js", "mosaics.js", "validation.js")
    script = (
        _HARNESS_PREFIX
        + "\n"
        + scripts
        + r"""
(async () => {
    env.document.getElementById("select-engine").value = "gemini";
    env.document.getElementById("select-active-model").value = "gemini-2.5-flash";

    allVideos = [
        { id: 1, filename: "2026-01-01 10-00-00.mkv", status: "processing", size_gb: 2.0 },
    ];

    env.setHandler((url) => {
        if (url.startsWith("/api/video/1")) {
            return {
                __delay: 50,
                __payload: {
                    id: 1,
                    filename: "2026-01-01 10-00-00.mkv",
                    status: "processing",
                    size_gb: 2.0,
                    progress_pct: 0.4,
                    progress_msg: "Transcrevendo...",
                    latest_job: { id: 11, status: "running", elapsed_sec: 12, engine: "gemini" },
                },
            };
        }
        if (url.startsWith("/api/logs/video/1")) {
            return {
                __delay: 80,
                __payload: {
                    has_job: true,
                    job: { id: 11, status: "running", elapsed_sec: 12, engine: "gemini" },
                    log_text: "Linha 1\nLinha 2",
                },
            };
        }
        if (url.startsWith("/api/ai/estimate/1")) {
            return {
                __delay: 50,
                __payload: { total_tokens: 12000, limit_tokens: 1000000, level: "ok" },
            };
        }
        return { __delay: 50, __payload: {} };
    });

    // 1. selectVideo em vídeo processing deve disparar detalhes, estimativa e logs na mesma onda
    env.clearRequests();
    const selPromise = selectVideo(1);
    await env.advanceBy(100);
    await selPromise;
    const selectReqs = env.requests.slice();
    const selectWaves = env.countWaves(selectReqs);

    // 2. runVideoPollTick deve disparar detalhes e logs na mesma onda, manter videoPollInFlight
    //    ativo até a requisição mais lenta (80ms) e só então reagendar 1500ms.
    env.clearRequests();
    await env.advanceBy(1470); // 1500ms após fetchVideoDetails terminar em t=50 -> dispara em t=1550
    const inFlightMidTick = videoPollInFlight;
    await env.advanceBy(60); // termina logs (80ms)
    const inFlightAfterTick = videoPollInFlight;
    const tickReqs = env.requests.slice();
    const tickWaves = env.countWaves(tickReqs);
    const rescheduledDelays = env.getPendingTimerDelays();
    stopVideoPolling();

    console.log(JSON.stringify({
        selectWaves,
        selectUrls: selectReqs.map(r => r.url),
        tickWaves,
        tickUrls: tickReqs.map(r => r.url),
        inFlightMidTick,
        inFlightAfterTick,
        rescheduledDelays,
    }));
})();
"""
    )

    out = _run_node(script)
    assert out["selectWaves"] == 1
    assert any(u.startswith("/api/video/1?include_data=1") for u in out["selectUrls"])
    assert any(u.startswith("/api/logs/video/1?tail=250") for u in out["selectUrls"])
    assert any(u.startswith("/api/ai/estimate/1") for u in out["selectUrls"])

    assert out["tickWaves"] == 1
    assert "/api/video/1?include_data=0" in out["tickUrls"]
    assert "/api/logs/video/1?tail=250" in out["tickUrls"]
    assert out["inFlightMidTick"] is True
    assert out["inFlightAfterTick"] is False
    assert 1500 in out["rescheduledDelays"]


def test_completed_video_avoids_logs_and_duplicate_mosaics_and_stale_status_recovers():
    scripts = _load_js("state.js", "utils.js", "videos.js", "tokens.js", "mosaics.js", "validation.js")
    script = (
        _HARNESS_PREFIX
        + "\n"
        + scripts
        + r"""
(async () => {
    env.document.getElementById("select-engine").value = "gemini";
    env.document.getElementById("select-active-model").value = "gemini-2.5-flash";

    allVideos = [
        { id: 2, filename: "2026-01-02 20-00-00.mkv", status: "completed", size_gb: 3.1 },
        { id: 3, filename: "2026-01-03 20-00-00.mkv", status: "unprocessed", size_gb: 1.4 },
    ];

    env.setHandler((url) => {
        if (url.startsWith("/api/video/2")) {
            return {
                __delay: 50,
                __payload: {
                    id: 2,
                    filename: "2026-01-02 20-00-00.mkv",
                    status: "completed",
                    size_gb: 3.1,
                    latest_job: { id: 20, status: "completed", elapsed_sec: 90, engine: "gemini" },
                    data: { title_options: ["Partida Epica"] },
                },
            };
        }
        if (url === "/api/mosaics/2") {
            return {
                __delay: 50,
                __payload: { files: [{ url: "/mosaics/m1.jpg", name: "m1.jpg", label: "Mosaico 1" }] },
            };
        }
        if (url.startsWith("/api/validate-metadata/2")) {
            return { __delay: 50, __payload: { ok: true, issues: [] } };
        }
        if (url.startsWith("/api/ai/estimate/")) {
            return { __delay: 50, __payload: { total_tokens: 8000, limit_tokens: 1000000, level: "ok" } };
        }
        if (url.startsWith("/api/video/3")) {
            // Cache em allVideos dizia unprocessed, mas servidor já está processing
            return {
                __delay: 50,
                __payload: {
                    id: 3,
                    filename: "2026-01-03 20-00-00.mkv",
                    status: "processing",
                    size_gb: 1.4,
                    progress_pct: 0.25,
                    progress_msg: "Extraindo áudio...",
                },
            };
        }
        if (url.startsWith("/api/logs/video/3")) {
            return {
                __delay: 50,
                __payload: {
                    has_job: true,
                    job: { id: 30, status: "running", elapsed_sec: 4, engine: "gemini" },
                    log_text: "LOG_STALE_RECOVERED",
                },
            };
        }
        return { __delay: 50, __payload: {} };
    });

    // 1. Vídeo concluído: 2 ondas, zero chamadas a /api/logs/video/2, exatamente 1 chamada a /api/mosaics/2
    env.clearRequests();
    const p2 = selectVideo(2);
    await env.advanceBy(200);
    await p2;
    const completedReqs = env.requests.slice();

    // 2. Status desatualizado em allVideos (unprocessed -> processing): logs ainda são buscados após detalhes
    env.clearRequests();
    const p3 = selectVideo(3);
    await env.advanceBy(200);
    await p3;
    stopVideoPolling();
    const staleReqs = env.requests.slice();
    const staleConsoleHtml = env.document.getElementById("console-output").innerHTML;

    console.log(JSON.stringify({
        completedWaves: env.countWaves(completedReqs),
        completedUrls: completedReqs.map(r => r.url),
        completedLogCalls: completedReqs.filter(r => r.url.startsWith("/api/logs/video/")).length,
        completedMosaicCalls: completedReqs.filter(r => r.url === "/api/mosaics/2").length,
        completedValidationUrl: (completedReqs.find(r => r.url.startsWith("/api/validate-metadata/2")) || {}).url || "",
        completedValidationTitle: ((completedReqs.find(r => r.url.startsWith("/api/validate-metadata/2")) || {}).body || {}).title || "",
        staleUrls: staleReqs.map(r => r.url),
        staleConsoleHtml,
    }));
})();
"""
    )

    out = _run_node(script)
    assert out["completedWaves"] == 2
    assert out["completedLogCalls"] == 0
    assert out["completedMosaicCalls"] == 1
    assert out["completedValidationUrl"] == "/api/validate-metadata/2"
    assert out["completedValidationTitle"] == "Partida Epica"
    assert any(u.startswith("/api/logs/video/3?tail=250") for u in out["staleUrls"])
    assert "LOG_STALE_RECOVERED" in out["staleConsoleHtml"]


def test_processing_post_actions_and_finish_polling_parallel_waves():
    scripts = _load_js("state.js", "utils.js", "videos.js", "processing.js", "tokens.js", "mosaics.js", "validation.js")
    script = (
        _HARNESS_PREFIX
        + "\n"
        + scripts
        + r"""
(async () => {
    env.document.getElementById("select-engine").value = "gemini";
    env.document.getElementById("select-active-model").value = "gemini-2.5-flash";
    env.document.getElementById("custom-game-input").value = "Valorant";
    env.document.getElementById("custom-title-input").value = "Novo Titulo";

    let videoStatus = "unprocessed";
    allVideos = [
        { id: 5, filename: "partida.mkv", status: "unprocessed", size_gb: 1.5, audio_normalized: false, game_name: "Valorant" },
    ];

    env.setHandler((url, opts) => {
        if (url === "/api/process/5" && opts.method === "POST") {
            videoStatus = "processing";
            return { __delay: 50, __payload: { ok: true } };
        }
        if (url === "/api/normalize-audio/5" && opts.method === "POST") {
            videoStatus = "processing";
            return { __delay: 50, __payload: { ok: true } };
        }
        if (url === "/api/reanalyze-ai/5" && opts.method === "POST") {
            videoStatus = "processing";
            return { __delay: 50, __payload: { ok: true } };
        }
        if (url === "/api/reset/5" && opts.method === "POST") {
            videoStatus = "unprocessed";
            return { __delay: 50, __payload: { ok: true } };
        }
        if (url === "/api/rename/5" && opts.method === "POST") {
            videoStatus = "completed";
            return { __delay: 50, __payload: { new_name: "Valorant - Novo Titulo.mkv" } };
        }
        if (url.startsWith("/api/video/5")) {
            return {
                __delay: 50,
                __payload: {
                    id: 5,
                    filename: "partida.mkv",
                    status: videoStatus,
                    size_gb: 1.5,
                    latest_job: videoStatus === "completed"
                        ? { id: 50, status: "completed", elapsed_sec: 30, engine: "gemini" }
                        : null,
                    data: videoStatus === "completed" ? { title_options: ["Novo Titulo"] } : {},
                },
            };
        }
        if (url.startsWith("/api/logs/video/5")) {
            return {
                __delay: 50,
                __payload: {
                    has_job: videoStatus === "processing",
                    job: { id: 50, status: "running", elapsed_sec: 3, engine: "gemini" },
                    log_text: "OK",
                },
            };
        }
        if (url.startsWith("/api/videos")) {
            return { __delay: 50, __payload: { videos: [{ id: 5, filename: "partida.mkv", status: videoStatus, size_gb: 1.5 }] } };
        }
        if (url === "/api/games") {
            return { __delay: 50, __payload: { games: [{ name: "Valorant" }] } };
        }
        if (url === "/api/status") {
            return { __delay: 50, __payload: { active_count: 0, total_jobs: 1 } };
        }
        if (url === "/api/mosaics/5") {
            return { __delay: 50, __payload: { files: [] } };
        }
        if (url.startsWith("/api/validate-metadata/5")) {
            return { __delay: 50, __payload: { ok: true, issues: [] } };
        }
        if (url.startsWith("/api/ai/estimate/5")) {
            return { __delay: 50, __payload: { total_tokens: 1000, limit_tokens: 1000000, level: "ok" } };
        }
        return { __delay: 50, __payload: {} };
    });

    async function measurePostAction(fn) {
        env.clearRequests();
        const p = fn();
        await env.advanceBy(400);
        await p;
        stopVideoPolling();
        const postIdx = env.requests.findIndex(r => r.method === "POST");
        const afterPost = env.requests.slice(postIdx + 1);
        return {
            waves: env.countWaves(afterPost),
            urls: afterPost.map(r => r.url),
        };
    }

    activeVideoId = 5;
    const startRes = await measurePostAction(() => startProcessing());
    const normRes = await measurePostAction(() => normalizeVideoAudio());
    const reanalyzeRes = await measurePostAction(() => reanalyzeAiOnly());
    const resetRes = await measurePostAction(() => resetProcessing(true));

    // applyRename em vídeo concluído: 2 ondas pós-POST, sem logs e sem mosaicos duplicados
    videoStatus = "completed";
    allVideos = [{ id: 5, filename: "partida.mkv", status: "completed", size_gb: 1.5, game_name: "Valorant" }];
    env.document.getElementById("custom-title-input").value = "Novo Titulo";
    const renameRes = await measurePostAction(() => applyRename());

    // _finishVideoPolling: logs, status e histórico de jogos em paralelo (1 onda)
    activeVideoId = 5;
    activeVideoStatus = "processing";
    startVideoPolling(5);
    env.clearRequests();
    const finishP = _finishVideoPolling(5);
    await env.advanceBy(150);
    await finishP;
    const finishReqs = env.requests.slice();

    console.log(JSON.stringify({
        startRes,
        normRes,
        reanalyzeRes,
        resetRes,
        renameRes,
        finishWaves: env.countWaves(finishReqs),
        finishUrls: finishReqs.map(r => r.url),
    }));
})();
"""
    )

    out = _run_node(script)
    assert out["startRes"]["waves"] == 1
    assert out["normRes"]["waves"] == 1
    assert out["reanalyzeRes"]["waves"] == 1
    assert out["resetRes"]["waves"] == 1
    assert "/api/video/5?include_data=1" in out["resetRes"]["urls"]
    assert "/api/videos?sync=1" in out["resetRes"]["urls"]
    assert "/api/status" in out["resetRes"]["urls"]

    assert out["renameRes"]["waves"] == 2
    assert out["renameRes"]["urls"].count("/api/mosaics/5") == 1
    assert not any(u.startswith("/api/logs/video/") for u in out["renameRes"]["urls"])

    assert out["finishWaves"] == 1
    assert "/api/status" in out["finishUrls"]
    assert "/api/games" in out["finishUrls"]
    assert any(u.startswith("/api/logs/video/5") for u in out["finishUrls"])


def test_rapid_video_switch_and_partial_network_failure():
    scripts = _load_js("state.js", "utils.js", "videos.js", "processing.js", "tokens.js", "mosaics.js", "validation.js")
    script = (
        _HARNESS_PREFIX
        + "\n"
        + scripts
        + r"""
(async () => {
    env.document.getElementById("select-engine").value = "gemini";
    env.document.getElementById("select-active-model").value = "gemini-2.5-flash";

    allVideos = [
        { id: 10, filename: "video_antigo.mkv", status: "completed", size_gb: 1.0 },
        { id: 20, filename: "video_novo.mkv", status: "completed", size_gb: 2.0 },
    ];

    env.setHandler((url) => {
        // Vídeo 10 responde bem mais devagar (200ms) que vídeo 20 (30ms)
        if (url.startsWith("/api/video/10")) {
            return {
                __delay: 200,
                __payload: {
                    id: 10,
                    filename: "video_antigo.mkv",
                    status: "completed",
                    size_gb: 1.0,
                    latest_job: null,
                    data: { title_options: ["Titulo Antigo"] },
                },
            };
        }
        if (url === "/api/mosaics/10") {
            return {
                __delay: 220,
                __payload: { files: [{ url: "/mosaics/antigo.jpg", name: "antigo.jpg", label: "Mosaico Antigo" }] },
            };
        }
        if (url.startsWith("/api/ai/estimate/10")) {
            return { __delay: 220, __payload: { total_tokens: 999999, limit_tokens: 1000000, level: "estoura" } };
        }
        if (url.startsWith("/api/video/20")) {
            return {
                __delay: 30,
                __payload: {
                    id: 20,
                    filename: "video_novo.mkv",
                    status: "completed",
                    size_gb: 2.0,
                    latest_job: null,
                    data: { title_options: ["Titulo Novo"] },
                },
            };
        }
        if (url === "/api/mosaics/20") {
            // Simula falha parcial no endpoint secundário de mosaicos para vídeo 20
            return { __delay: 30, __error: new Error("falha temporaria nos mosaicos") };
        }
        if (url.startsWith("/api/ai/estimate/20")) {
            return { __delay: 30, __payload: { total_tokens: 5000, limit_tokens: 1000000, level: "ok" } };
        }
        if (url.startsWith("/api/validate-metadata/20")) {
            return { __delay: 30, __payload: { ok: true, issues: [] } };
        }
        return { __delay: 30, __payload: {} };
    });

    const pOld = selectVideo(10);
    await env.advanceBy(10);
    const pNew = selectVideo(20);
    await env.advanceBy(300);
    await Promise.allSettled([pOld, pNew]);

    console.log(JSON.stringify({
        activeVideoId,
        headerHtml: env.document.getElementById("active-video-header").innerHTML,
        titleValue: env.document.getElementById("custom-title-input").value,
        tokenText: env.document.getElementById("ai-token-estimate").textContent,
        mosaicsHidden: env.document.getElementById("claude-mosaic-files").hidden,
        mosaicItems: env.document.getElementById("claude-mosaic-list").children.length,
        validationText: env.document.getElementById("yt-validation").textContent,
    }));
})();
"""
    )

    out = _run_node(script)
    assert out["activeVideoId"] == 20
    assert "video_novo.mkv" in out["headerHtml"]
    assert "video_antigo.mkv" not in out["headerHtml"]
    assert out["titleValue"] == "Titulo Novo"
    assert "5.000" in out["tokenText"] or "5,000" in out["tokenText"]
    assert "999" not in out["tokenText"]
    assert out["mosaicsHidden"] is True
    assert out["mosaicItems"] == 0
    assert "dentro das regras do YouTube" in out["validationText"]
