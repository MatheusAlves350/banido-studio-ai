"""Testes de regressão e desempenho do desacoplamento de timeupdate e sincronização O(1) das linhas de legenda."""

import json
import subprocess
from pathlib import Path

import pytest

STATIC_JS = Path(__file__).resolve().parent.parent / "app" / "static" / "js"


def _run_node(script: str) -> dict:
    res = subprocess.run(
        ["node"],
        input=script,
        encoding="utf-8",
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"Node falhou (exit {res.returncode}):\n{res.stderr}"
    return json.loads(res.stdout)


def _audio_dom_harness_js() -> str:
    return r"""
const rowMutationStats = {
    classToggleCalls: 0,
    playTextWrites: 0,
    playDisabledWrites: 0,
    playAriaPressedWrites: 0,
    playAriaLabelWrites: 0,
    mutatedRowIndices: new Set(),
};

function resetRowMutationStats() {
    rowMutationStats.classToggleCalls = 0;
    rowMutationStats.playTextWrites = 0;
    rowMutationStats.playDisabledWrites = 0;
    rowMutationStats.playAriaPressedWrites = 0;
    rowMutationStats.playAriaLabelWrites = 0;
    rowMutationStats.mutatedRowIndices.clear();
}

let trackingRowMutations = false;

class MockFragment {
    constructor() {
        this.isFragment = true;
        this.children = [];
    }
    appendChild(child) {
        this.children.push(child);
        return child;
    }
}

class MockElement {
    constructor(tag, id = "") {
        this.tagName = String(tag || "div").toUpperCase();
        this.id = id;
        this.className = "";
        this._textContent = "";
        this._innerHTML = "";
        this.value = "";
        this.max = "";
        this.checked = false;
        this._disabled = false;
        this.hidden = false;
        this.type = "";
        this.title = "";
        this.dataset = {};
        this.style = {};
        this.attributes = {};
        this.children = [];
        this.parentNode = null;
        this.listeners = {};
        this.querySelectorAllCalls = 0;
        this.querySelectorCalls = 0;
        this._classes = new Set();
        this.classList = {
            add: (...cls) => cls.forEach(c => this._classes.add(c)),
            remove: (...cls) => cls.forEach(c => this._classes.delete(c)),
            contains: (c) => this._classes.has(c),
            toggle: (c, force) => {
                if (trackingRowMutations && this.className.includes("transcript-row")) {
                    rowMutationStats.classToggleCalls++;
                    if (this.dataset.segmentIndex !== undefined) {
                        rowMutationStats.mutatedRowIndices.add(Number(this.dataset.segmentIndex));
                    }
                }
                const next = force === undefined ? !this._classes.has(c) : Boolean(force);
                if (next) this._classes.add(c);
                else this._classes.delete(c);
                return next;
            },
        };
    }
    get textContent() {
        return this._textContent;
    }
    set textContent(val) {
        if (trackingRowMutations && this.dataset && this.dataset.act === "play") {
            rowMutationStats.playTextWrites++;
            const rowIdx = this._ownerRow?.dataset?.segmentIndex;
            if (rowIdx !== undefined) rowMutationStats.mutatedRowIndices.add(Number(rowIdx));
        }
        this._textContent = String(val);
    }
    get disabled() {
        return this._disabled;
    }
    set disabled(val) {
        if (trackingRowMutations && this.dataset && this.dataset.act === "play") {
            rowMutationStats.playDisabledWrites++;
            const rowIdx = this._ownerRow?.dataset?.segmentIndex;
            if (rowIdx !== undefined) rowMutationStats.mutatedRowIndices.add(Number(rowIdx));
        }
        this._disabled = Boolean(val);
    }
    set innerHTML(val) {
        this._innerHTML = String(val);
    }
    get innerHTML() {
        return this._innerHTML;
    }
    appendChild(child) {
        if (child && child.isFragment) {
            for (const c of child.children) {
                c.parentNode = this;
                this.children.push(c);
            }
        } else if (child) {
            child.parentNode = this;
            this.children.push(child);
        }
        return child;
    }
    replaceChildren(...args) {
        this.children = [];
        for (const arg of args) {
            if (arg && arg.isFragment) {
                for (const c of arg.children) {
                    c.parentNode = this;
                    this.children.push(c);
                }
            } else if (arg) {
                arg.parentNode = this;
                this.children.push(arg);
            }
        }
    }
    addEventListener(type, fn) {
        if (!this.listeners[type]) this.listeners[type] = [];
        this.listeners[type].push(fn);
    }
    dispatch(type, ev = {}) {
        for (const fn of this.listeners[type] || []) {
            fn(ev);
        }
    }
    setAttribute(k, v) {
        if (trackingRowMutations && this.dataset && this.dataset.act === "play") {
            if (k === "aria-pressed") rowMutationStats.playAriaPressedWrites++;
            if (k === "aria-label") rowMutationStats.playAriaLabelWrites++;
            const rowIdx = this._ownerRow?.dataset?.segmentIndex;
            if (rowIdx !== undefined) rowMutationStats.mutatedRowIndices.add(Number(rowIdx));
        }
        this.attributes[k] = String(v);
    }
    getAttribute(k) {
        return this.attributes[k] ?? null;
    }
    removeAttribute(k) {
        delete this.attributes[k];
        if (k === "src") this.src = "";
    }
    closest() {
        return null;
    }
    focus() {}
    scrollIntoView() {}
    querySelector(sel) {
        this.querySelectorCalls++;
        if (sel === ".transcript-row-text") {
            if (!this._textBox) this._textBox = new MockElement("div");
            return this._textBox;
        }
        if (sel === ".transcript-row-body") {
            if (!this._bodySpan) this._bodySpan = new MockElement("span");
            return this._bodySpan;
        }
        if (sel === '[data-act="play"]') {
            const actions = this.children.find(c => c.className === "transcript-row-actions");
            if (!actions) return null;
            const btn = actions.children.find(c => c.dataset && c.dataset.act === "play") || null;
            if (btn) btn._ownerRow = this;
            return btn;
        }
        const rowMatch = sel.match(/^\.transcript-row\[data-segment-index="(\d+)"\]$/);
        if (rowMatch) {
            const targetIdx = rowMatch[1];
            return this.children.find(
                c => c.className.includes("transcript-row") && c.dataset.segmentIndex === targetIdx
            ) || null;
        }
        return null;
    }
    querySelectorAll(sel) {
        this.querySelectorAllCalls++;
        if (sel === ".transcript-row") {
            return this.children.filter(c => c.className.includes("transcript-row"));
        }
        return [];
    }
}

class MockAudioElement extends MockElement {
    constructor(id = "transcript-audio-el") {
        super("audio", id);
        this.src = "";
        this.paused = true;
        this.ended = false;
        this.duration = 0;
        this.currentTime = 0;
    }
    async play() {
        this.paused = false;
        this.ended = false;
        this.dispatch("play");
    }
    pause() {
        this.paused = true;
        this.dispatch("pause");
    }
    load() {}
}

function createMockDocument(knownIds = []) {
    const byId = new Map();
    for (const id of knownIds) {
        byId.set(id, id === "transcript-audio-el" ? new MockAudioElement(id) : new MockElement("div", id));
    }
    return {
        byId,
        getElementById(id) {
            return byId.get(id) || null;
        },
        createElement(tag) {
            return new MockElement(tag);
        },
        createDocumentFragment() {
            return new MockFragment();
        },
        createTextNode(text) {
            return { nodeType: 3, textContent: String(text) };
        },
    };
}
"""


def test_timeupdate_nao_varre_linhas_e_sincronizacao_em_o1():
    utils_js = (STATIC_JS / "utils.js").read_text(encoding="utf-8")
    transcript_js = (STATIC_JS / "transcript.js").read_text(encoding="utf-8")

    node_code = (
        _audio_dom_harness_js()
        + r"""
const { performance } = require("perf_hooks");

global.document = createMockDocument([
    "transcript-count-badge",
    "transcript-overlap-badge",
    "transcript-overlap-only",
    "transcript-speaker-filter",
    "transcript-explorer-body",
    "transcript-search-input",
    "transcript-results-list",
    "transcript-match-count",
    "transcript-pagination",
    "btn-transcript-load-more",
    "transcript-audio-bar",
    "transcript-audio-label",
    "transcript-audio-el",
    "btn-transcript-audio-toggle",
    "transcript-audio-seek",
    "transcript-audio-time",
]);
global.document.getElementById("transcript-explorer-body").style.display = "block";
global.activeSegments = [];
global.activeVideoId = 55;
global.activePreviewUrls = [];
global.getSegmentEdit = () => null;
global.startTranscriptEdit = () => {};

let blobCounter = 0;
global.URL = {
    createObjectURL: () => `blob:mock-${++blobCounter}`,
    revokeObjectURL: () => {},
};
global.fetch = async () => ({
    ok: true,
    status: 200,
    blob: async () => ({ size: 128 }),
});
"""
        + utils_js
        + "\n"
        + (STATIC_JS / "api.js").read_text(encoding="utf-8")
        + "\n"
        + transcript_js
        + r"""
(async () => {
    const totalRows = 3000;
    const segments = [];
    for (let i = 0; i < totalRows; i++) {
        segments.push({
            start: i * 2,
            end: i * 2 + 1.5,
            speaker: i % 2 === 0 ? "Matheus" : "Rafael",
            text: `Fala numero ${i} da gravacao longa`,
        });
    }

    setupTranscriptExplorer(segments);
    while (lastRenderedMatchCount < totalRows) {
        loadMoreTranscriptResults();
    }

    const list = document.getElementById("transcript-results-list");
    const audioEl = document.getElementById("transcript-audio-el");
    const seekEl = document.getElementById("transcript-audio-seek");
    const timeEl = document.getElementById("transcript-audio-time");

    // Prepara contexto de acessibilidade opcional (compatibilidade com PR #298)
    const row10 = list.children[10];
    const playBtn10 = row10.querySelector('[data-act="play"]');
    playBtn10.dataset.a11yContext = "fala de Matheus em 00:00:20";

    const row2500 = list.children[2500];
    const playBtn2500 = row2500.querySelector('[data-act="play"]');
    playBtn2500.dataset.a11yContext = "fala de Matheus em 01:23:20";

    // Inicia reprodução da fala 10
    await playTranscriptSegment(segments[10], 10);
    audioEl.duration = 25;
    audioEl.dispatch("loadedmetadata");
    const afterLoadedMetaSeekMax = seekEl.max;
    const afterLoadedMetaTime = timeEl.textContent;

    // 1. 100 disparos consecutivos de timeupdate com 3.000 linhas renderizadas
    list.querySelectorAllCalls = 0;
    resetRowMutationStats();
    trackingRowMutations = true;

    const t0 = performance.now();
    for (let tick = 1; tick <= 100; tick++) {
        audioEl.currentTime = (tick / 100) * 20;
        audioEl.dispatch("timeupdate");
    }
    const timeupdateMsPerTick = (performance.now() - t0) / 100;

    trackingRowMutations = false;
    const timeupdateQsaCalls = list.querySelectorAllCalls;
    const timeupdateRowMutations = {
        classToggleCalls: rowMutationStats.classToggleCalls,
        playTextWrites: rowMutationStats.playTextWrites,
        playDisabledWrites: rowMutationStats.playDisabledWrites,
        playAriaPressedWrites: rowMutationStats.playAriaPressedWrites,
        mutatedCount: rowMutationStats.mutatedRowIndices.size,
    };
    const afterTimeupdateSeekVal = seekEl.value;
    const afterTimeupdateTime = timeEl.textContent;

    // Arrastar controle deslizante atualiza currentTime e relógio sem varrer linhas
    list.querySelectorAllCalls = 0;
    resetRowMutationStats();
    trackingRowMutations = true;
    seekEl.value = "12";
    seekEl.dispatch("input");
    trackingRowMutations = false;
    const seekInputCurrentTime = audioEl.currentTime;
    const seekInputTimeText = timeEl.textContent;
    const seekInputQsaCalls = list.querySelectorAllCalls;
    const seekInputMutatedCount = rowMutationStats.mutatedRowIndices.size;

    // 2. Troca de fala da linha 10 para a linha 2500 (com cache para medir transição direta)
    // Primeiro carrega e testa transição real de 10 -> 2500
    list.querySelectorAllCalls = 0;
    resetRowMutationStats();
    trackingRowMutations = true;
    await playTranscriptSegment(segments[2500], 2500);
    trackingRowMutations = false;

    const switchQsaCalls = list.querySelectorAllCalls;
    const switchMutatedIndices = Array.from(rowMutationStats.mutatedRowIndices).sort((a, b) => a - b);
    const row10AfterSwitch = {
        isPlaying: row10.classList.contains("is-playing"),
        text: playBtn10.textContent,
        disabled: playBtn10.disabled,
        ariaPressed: playBtn10.getAttribute("aria-pressed"),
        ariaLabel: playBtn10.getAttribute("aria-label"),
    };
    const row2500AfterSwitch = {
        isPlaying: row2500.classList.contains("is-playing"),
        text: playBtn2500.textContent,
        disabled: playBtn2500.disabled,
        ariaPressed: playBtn2500.getAttribute("aria-pressed"),
        ariaLabel: playBtn2500.getAttribute("aria-label"),
    };

    // 3. Pausar fala 2500 atualiza apenas linha 2500
    list.querySelectorAllCalls = 0;
    resetRowMutationStats();
    trackingRowMutations = true;
    audioEl.pause();
    trackingRowMutations = false;
    const pauseQsaCalls = list.querySelectorAllCalls;
    const pauseMutatedIndices = Array.from(rowMutationStats.mutatedRowIndices).sort((a, b) => a - b);
    const row2500AfterPause = {
        isPlaying: row2500.classList.contains("is-playing"),
        text: playBtn2500.textContent,
        ariaPressed: playBtn2500.getAttribute("aria-pressed"),
    };

    // 4. Retomar e encerrar (ended)
    await audioEl.play();
    list.querySelectorAllCalls = 0;
    resetRowMutationStats();
    trackingRowMutations = true;
    audioEl.paused = true;
    audioEl.ended = true;
    audioEl.dispatch("ended");
    trackingRowMutations = false;
    const endedQsaCalls = list.querySelectorAllCalls;
    const endedMutatedIndices = Array.from(rowMutationStats.mutatedRowIndices).sort((a, b) => a - b);
    const row2500AfterEnded = {
        isPlaying: row2500.classList.contains("is-playing"),
        text: playBtn2500.textContent,
        ariaPressed: playBtn2500.getAttribute("aria-pressed"),
    };

    // 4b. Estado Carregando... em O(1) ao solicitar fala ainda não cacheada
    let resolvePendingFetch;
    const origFetch = global.fetch;
    global.fetch = () => new Promise(resolve => {
        resolvePendingFetch = () => resolve({
            ok: true,
            status: 200,
            blob: async () => ({ size: 128 }),
        });
    });
    const row500 = list.children[500];
    const playBtn500 = row500.querySelector('[data-act="play"]');
    playBtn500.dataset.a11yContext = "fala de Matheus em 00:16:40";

    list.querySelectorAllCalls = 0;
    resetRowMutationStats();
    trackingRowMutations = true;
    const pendingPlayPromise = playTranscriptSegment(segments[500], 500);
    const loadingQsaCalls = list.querySelectorAllCalls;
    const loadingMutatedIndices = Array.from(rowMutationStats.mutatedRowIndices).sort((a, b) => a - b);
    const row500WhileLoading = {
        text: playBtn500.textContent,
        disabled: playBtn500.disabled,
        ariaPressed: playBtn500.getAttribute("aria-pressed"),
        ariaLabel: playBtn500.getAttribute("aria-label"),
    };
    resolvePendingFetch();
    await pendingPlayPromise;
    trackingRowMutations = false;
    global.fetch = origFetch;
    const row500AfterLoading = {
        isPlaying: row500.classList.contains("is-playing"),
        text: playBtn500.textContent,
        disabled: playBtn500.disabled,
        ariaPressed: playBtn500.getAttribute("aria-pressed"),
        ariaLabel: playBtn500.getAttribute("aria-label"),
    };

    // 5. Re-renderizar por filtro durante reprodução mantém destaque coerente
    audioEl.ended = false;
    await playTranscriptSegment(segments[2500], 2500);
    document.getElementById("transcript-search-input").value = "2500";
    renderTranscriptResults();
    const filteredRow = list.children[0];
    const filteredPlayBtn = filteredRow.querySelector('[data-act="play"]');
    const filteredRowState = {
        idx: Number(filteredRow.dataset.segmentIndex),
        isPlaying: filteredRow.classList.contains("is-playing"),
        text: filteredPlayBtn.textContent,
        ariaPressed: filteredPlayBtn.getAttribute("aria-pressed"),
    };

    // 6. resetTranscriptAudioPlayer limpa destaque apenas da linha ativa
    list.querySelectorAllCalls = 0;
    resetRowMutationStats();
    trackingRowMutations = true;
    resetTranscriptAudioPlayer();
    trackingRowMutations = false;
    const resetQsaCalls = list.querySelectorAllCalls;
    const resetMutatedIndices = Array.from(rowMutationStats.mutatedRowIndices).sort((a, b) => a - b);
    const filteredRowAfterReset = {
        isPlaying: filteredRow.classList.contains("is-playing"),
        text: filteredPlayBtn.textContent,
        ariaPressed: filteredPlayBtn.getAttribute("aria-pressed"),
    };

    console.log(JSON.stringify({
        renderedRows: list.children.length,
        afterLoadedMetaSeekMax,
        afterLoadedMetaTime,
        timeupdateMsPerTick,
        timeupdateQsaCalls,
        timeupdateRowMutations,
        afterTimeupdateSeekVal,
        afterTimeupdateTime,
        seekInputCurrentTime,
        seekInputTimeText,
        seekInputQsaCalls,
        seekInputMutatedCount,
        switchQsaCalls,
        switchMutatedIndices,
        row10AfterSwitch,
        row2500AfterSwitch,
        pauseQsaCalls,
        pauseMutatedIndices,
        row2500AfterPause,
        endedQsaCalls,
        endedMutatedIndices,
        row2500AfterEnded,
        loadingQsaCalls,
        loadingMutatedIndices,
        row500WhileLoading,
        row500AfterLoading,
        filteredRowState,
        resetQsaCalls,
        resetMutatedIndices,
        filteredRowAfterReset,
    }));
})();
"""
    )

    out = _run_node(node_code)

    assert out["afterLoadedMetaSeekMax"] == "25"
    assert out["afterLoadedMetaTime"] == "0:00 / 0:25"

    # Critério: 100 disparos consecutivos de timeupdate com 3.000 linhas -> 0 querySelectorAll e 0 mutações em linhas
    assert out["timeupdateQsaCalls"] == 0
    assert out["timeupdateRowMutations"] == {
        "classToggleCalls": 0,
        "playTextWrites": 0,
        "playDisabledWrites": 0,
        "playAriaPressedWrites": 0,
        "mutatedCount": 0,
    }
    assert out["afterTimeupdateSeekVal"] == "20"
    assert out["afterTimeupdateTime"] == "0:20 / 0:25"

    # Arrastar controle deslizante atualiza tempo sem varrer linhas
    assert out["seekInputCurrentTime"] == 12
    assert out["seekInputTimeText"] == "0:12 / 0:25"
    assert out["seekInputQsaCalls"] == 0
    assert out["seekInputMutatedCount"] == 0

    # Troca entre duas falas com 3.000 linhas altera apenas as 2 linhas envolvidas
    assert out["switchQsaCalls"] == 0
    assert out["switchMutatedIndices"] == [10, 2500]
    assert out["row10AfterSwitch"] == {
        "isPlaying": False,
        "text": "Ouvir",
        "disabled": False,
        "ariaPressed": "false",
        "ariaLabel": "Ouvir fala de Matheus em 00:00:20",
    }
    assert out["row2500AfterSwitch"] == {
        "isPlaying": True,
        "text": "Ouvindo",
        "disabled": False,
        "ariaPressed": "true",
        "ariaLabel": "Ouvindo fala de Matheus em 01:23:20",
    }

    # Pausar altera apenas a linha ativa
    assert out["pauseQsaCalls"] == 0
    assert out["pauseMutatedIndices"] == [2500]
    assert out["row2500AfterPause"] == {
        "isPlaying": False,
        "text": "Ouvir",
        "ariaPressed": "false",
    }

    # Ended altera apenas a linha ativa
    assert out["endedQsaCalls"] == 0
    assert out["endedMutatedIndices"] == [2500]
    assert out["row2500AfterEnded"] == {
        "isPlaying": False,
        "text": "Ouvir",
        "ariaPressed": "false",
    }

    # Carregando... atualiza apenas as linhas envolvidas em O(1)
    assert out["loadingQsaCalls"] == 0
    assert out["loadingMutatedIndices"] == [500, 2500]
    assert out["row500WhileLoading"] == {
        "text": "Carregando...",
        "disabled": True,
        "ariaPressed": "false",
        "ariaLabel": "Carregando... fala de Matheus em 00:16:40",
    }
    assert out["row500AfterLoading"] == {
        "isPlaying": True,
        "text": "Ouvindo",
        "disabled": False,
        "ariaPressed": "true",
        "ariaLabel": "Ouvindo fala de Matheus em 00:16:40",
    }

    # Filtro durante reprodução preserva destaque coerente
    assert out["filteredRowState"] == {
        "idx": 2500,
        "isPlaying": True,
        "text": "Ouvindo",
        "ariaPressed": "true",
    }

    # Reset limpa destaque apenas da linha ativa
    assert out["resetQsaCalls"] == 0
    assert out["resetMutatedIndices"] == [2500]
    assert out["filteredRowAfterReset"] == {
        "isPlaying": False,
        "text": "Ouvir",
        "ariaPressed": "false",
    }


@pytest.mark.benchmark
def test_benchmark_timeupdate_3000_linhas():
    utils_js = (STATIC_JS / "utils.js").read_text(encoding="utf-8")
    transcript_js = (STATIC_JS / "transcript.js").read_text(encoding="utf-8")

    node_code = (
        _audio_dom_harness_js()
        + r"""
const { performance } = require("perf_hooks");

global.document = createMockDocument([
    "transcript-count-badge",
    "transcript-overlap-badge",
    "transcript-overlap-only",
    "transcript-speaker-filter",
    "transcript-explorer-body",
    "transcript-search-input",
    "transcript-results-list",
    "transcript-match-count",
    "transcript-pagination",
    "btn-transcript-load-more",
    "transcript-audio-bar",
    "transcript-audio-label",
    "transcript-audio-el",
    "btn-transcript-audio-toggle",
    "transcript-audio-seek",
    "transcript-audio-time",
]);
global.document.getElementById("transcript-explorer-body").style.display = "block";
global.activeSegments = [];
global.activeVideoId = 55;
global.activePreviewUrls = [];
global.getSegmentEdit = () => null;
global.startTranscriptEdit = () => {};
global.URL = { createObjectURL: () => "blob:bench", revokeObjectURL: () => {} };
global.fetch = async () => ({ ok: true, status: 200, blob: async () => ({ size: 128 }) });
"""
        + utils_js
        + "\n"
        + (STATIC_JS / "api.js").read_text(encoding="utf-8")
        + "\n"
        + transcript_js
        + r"""
(async () => {
    const segments = [];
    for (let i = 0; i < 3000; i++) {
        segments.push({ start: i * 2, end: i * 2 + 1.5, speaker: "Host", text: `Fala ${i}` });
    }
    setupTranscriptExplorer(segments);
    while (lastRenderedMatchCount < 3000) {
        loadMoreTranscriptResults();
    }
    const audioEl = document.getElementById("transcript-audio-el");
    await playTranscriptSegment(segments[0], 0);
    audioEl.duration = 25;

    // Aquecimento
    for (let i = 0; i < 50; i++) {
        audioEl.currentTime = (i % 20) + 0.1;
        audioEl.dispatch("timeupdate");
    }

    const runs = 1000;
    const t0 = performance.now();
    for (let i = 0; i < runs; i++) {
        audioEl.currentTime = (i % 20) + 0.25;
        audioEl.dispatch("timeupdate");
    }
    const msPerTick = (performance.now() - t0) / runs;
    console.log(JSON.stringify({ msPerTick }));
})();
"""
    )

    out = _run_node(node_code)
    assert out["msPerTick"] < 0.01, f"Esperado < 0,01 ms/tick, obtido {out['msPerTick']:.6f} ms/tick"
