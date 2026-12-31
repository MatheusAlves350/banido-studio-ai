"""Testes de regressão e benchmark da busca otimizada na transcrição."""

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


def _dom_harness_js() -> str:
    return r"""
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
        this.textContent = "";
        this._innerHTML = "";
        this.value = "";
        this.checked = false;
        this.disabled = false;
        this.hidden = false;
        this.type = "";
        this.title = "";
        this.dataset = {};
        this.style = {};
        this.attributes = {};
        this.children = [];
        this.listeners = {};
        this.appendChildCalls = 0;
        this.replaceChildrenCalls = 0;
        this.lastReplaceArgs = [];
        this._classes = new Set();
        this.classList = {
            add: (...cls) => cls.forEach(c => this._classes.add(c)),
            remove: (...cls) => cls.forEach(c => this._classes.delete(c)),
            contains: (c) => this._classes.has(c),
            toggle: (c, force) => {
                const next = force === undefined ? !this._classes.has(c) : Boolean(force);
                if (next) this._classes.add(c);
                else this._classes.delete(c);
                return next;
            },
        };
    }
    set innerHTML(val) {
        this._innerHTML = String(val);
    }
    get innerHTML() {
        return this._innerHTML;
    }
    appendChild(child) {
        this.appendChildCalls++;
        if (child && child.isFragment) {
            this.children.push(...child.children);
        } else {
            this.children.push(child);
        }
        return child;
    }
    insertBefore(child) {
        this.children.unshift(child);
        return child;
    }
    replaceChildren(...args) {
        this.replaceChildrenCalls++;
        this.lastReplaceArgs = args;
        this.children = [];
        for (const arg of args) {
            if (arg && arg.isFragment) {
                this.children.push(...arg.children);
            } else if (arg) {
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
        this.attributes[k] = String(v);
    }
    closest() {
        return null;
    }
    focus() {}
    scrollIntoView() {}
    querySelector(sel) {
        if (sel === ".transcript-row-text") {
            if (!this._textBox) this._textBox = new MockElement("div");
            return this._textBox;
        }
        if (sel === ".transcript-row-actions") {
            return this.children.find(c => c.className === "transcript-row-actions") || new MockElement("div");
        }
        if (sel === "textarea") {
            if (!this._textarea) this._textarea = new MockElement("textarea");
            return this._textarea;
        }
        if (sel === "[data-role=msg]") {
            if (!this._msg) this._msg = new MockElement("small");
            return this._msg;
        }
        return null;
    }
}

function createMockDocument(knownIds = []) {
    const byId = new Map();
    for (const id of knownIds) {
        byId.set(id, new MockElement("div", id));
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
    };
}
"""


def test_debounce_coalescing_e_cancelamento_eventos():
    utils_js = (STATIC_JS / "utils.js").read_text(encoding="utf-8")
    transcript_js = (STATIC_JS / "transcript.js").read_text(encoding="utf-8")
    events_js = (STATIC_JS / "events.js").read_text(encoding="utf-8")

    node_code = (
        _dom_harness_js()
        + r"""
const timers = new Map();
let nextTimerId = 1;
let clearedCount = 0;
global.setTimeout = (fn, delay) => {
    const id = nextTimerId++;
    timers.set(id, { fn, delay });
    return id;
};
global.clearTimeout = (id) => {
    if (timers.delete(id)) clearedCount++;
};

const requiredEventIds = [
    "btn-refresh", "video-search", "custom-game-input", "session-context-input",
    "btn-toggle-transcript", "transcript-explorer-body", "transcript-search-input",
    "transcript-speaker-filter", "transcript-overlap-only", "transcript-results-list",
    "transcript-match-count", "transcript-count-badge", "transcript-overlap-badge",
    "select-engine", "btn-start-process", "btn-normalize-audio", "btn-normalize-batch",
    "btn-reanalyze-ai", "btn-retry-ai-only", "btn-reset-process", "btn-retry-process",
    "btn-show-log-from-err", "btn-toggle-console-body", "btn-copy-log",
    "btn-apply-rename", "btn-embed-chapters", "btn-copy-yt-tags", "btn-copy-yt-desc",
    "btn-copy-claude-prompt", "btn-import-claude-response", "btn-open-history",
    "btn-topbar-history", "btn-refresh-history", "btn-close-history", "btn-copy-history-log",
    "btn-open-settings", "btn-close-settings", "btn-save-settings",
    "btn-test-google-key", "btn-test-nvidia-key",
];
global.document = createMockDocument(requiredEventIds);
global.document.getElementById("transcript-explorer-body").style.display = "block";
global.localStorage = { getItem: () => null, setItem: () => {} };
for (const fnName of [
    "setupBatchCutBar", "filterVideos", "startProcessing", "normalizeVideoAudio",
    "toggleBatchAudioNormalize", "reanalyzeAiOnly", "resetProcessing", "applyRename",
    "embedChaptersIntoMkv", "copyClaudePrompt", "importClaudeResponse",
    "openHistoryModal", "saveSettings", "getSegmentEdit", "startTranscriptEdit",
]) {
    global[fnName] = () => {};
}
global.activeSegments = [];
global.activeVideoId = 1;
"""
        + utils_js
        + "\n"
        + transcript_js
        + "\n"
        + events_js
        + r"""
let renderCalls = 0;
const origRender = renderTranscriptResults;
renderTranscriptResults = function wrappedRender() {
    renderCalls++;
    return origRender();
};

setupEventListeners();
setupTranscriptExplorer([
    { start: 1, end: 2, speaker: "Ana", text: "alpha primeiro" },
    { start: 3, end: 4, speaker: "Beto", text: "beta segundo", overlap: true },
    { start: 5, end: 6, speaker: "Ana", text: "gama final" },
]);

const initialRenders = renderCalls;
const searchInp = document.getElementById("transcript-search-input");
const speakerSel = document.getElementById("transcript-speaker-filter");
const overlapChk = document.getElementById("transcript-overlap-only");
const btnToggle = document.getElementById("btn-toggle-transcript");
const body = document.getElementById("transcript-explorer-body");

// 1. Coalescência de 4 teclas rápidas dentro da janela de 150ms
for (const val of ["g", "ga", "gam", "gama"]) {
    searchInp.value = val;
    searchInp.dispatch("input");
}
const pendingAfterBurst = timers.size;
const delayMs = Array.from(timers.values())[0].delay;
const rendersBeforeFlush = renderCalls;

for (const [id, t] of Array.from(timers.entries())) {
    timers.delete(id);
    t.fn();
}
const rendersAfterFlush = renderCalls;
const countAfterFlush = document.getElementById("transcript-match-count").textContent;

// 2. Mudar filtro de locutor renderiza imediatamente e cancela timer pendente
searchInp.value = "alpha";
searchInp.dispatch("input");
const pendingBeforeSpeaker = timers.size;
speakerSel.value = "Ana";
speakerSel.dispatch("change");
const pendingAfterSpeaker = timers.size;
const rendersAfterSpeaker = renderCalls;

// 3. Fechar explorador cancela timer pendente sem renderizar
searchInp.value = "beta";
searchInp.dispatch("input");
const pendingBeforeClose = timers.size;
btnToggle.dispatch("click"); // fecha
const pendingAfterClose = timers.size;
const displayAfterClose = body.style.display;
const rendersAfterClose = renderCalls;

// 4. Abrir explorador renderiza imediatamente
btnToggle.dispatch("click"); // abre
const rendersAfterOpen = renderCalls;

// 5. Trocar de vídeo cancela timer pendente (mesmo com explorador fechado)
btnToggle.dispatch("click"); // fecha novamente
searchInp.value = "gama";
searchInp.dispatch("input");
const pendingBeforeVideoSwitch = timers.size;
activeVideoId = 2;
setupTranscriptExplorer([{ start: 0, end: 1, speaker: "Caio", text: "novo video" }]);
const pendingAfterVideoSwitch = timers.size;

// 6. Checkbox overlap renderiza imediatamente e cancela timer pendente
btnToggle.dispatch("click"); // abre
searchInp.value = "";
searchInp.dispatch("input");
overlapChk.checked = true;
overlapChk.dispatch("change");
const pendingAfterOverlap = timers.size;

console.log(JSON.stringify({
    initialRenders,
    pendingAfterBurst,
    delayMs,
    rendersBeforeFlush,
    rendersAfterFlush,
    countAfterFlush,
    clearedCount,
    pendingBeforeSpeaker,
    pendingAfterSpeaker,
    rendersAfterSpeaker,
    pendingBeforeClose,
    pendingAfterClose,
    displayAfterClose,
    rendersAfterClose,
    rendersAfterOpen,
    pendingBeforeVideoSwitch,
    pendingAfterVideoSwitch,
    pendingAfterOverlap,
}));
"""
    )

    out = _run_node(node_code)
    assert out["initialRenders"] == 1
    assert out["pendingAfterBurst"] == 1
    assert out["delayMs"] == 150
    assert out["rendersBeforeFlush"] == 1
    assert out["rendersAfterFlush"] == 2
    assert out["countAfterFlush"] == "1 fala(s) encontrada(s)"
    assert out["clearedCount"] >= 3
    assert out["pendingBeforeSpeaker"] == 1
    assert out["pendingAfterSpeaker"] == 0
    assert out["rendersAfterSpeaker"] == 3
    assert out["pendingBeforeClose"] == 1
    assert out["pendingAfterClose"] == 0
    assert out["displayAfterClose"] == "none"
    assert out["rendersAfterClose"] == 3
    assert out["rendersAfterOpen"] == 4
    assert out["pendingBeforeVideoSwitch"] == 1
    assert out["pendingAfterVideoSwitch"] == 0
    assert out["pendingAfterOverlap"] == 0


def test_busca_indexada_paridade_idx_e_document_fragment():
    utils_js = (STATIC_JS / "utils.js").read_text(encoding="utf-8")
    transcript_js = (STATIC_JS / "transcript.js").read_text(encoding="utf-8")

    node_code = (
        _dom_harness_js()
        + r"""
global.document = createMockDocument([
    "transcript-count-badge", "transcript-overlap-badge", "transcript-overlap-only",
    "transcript-speaker-filter", "transcript-explorer-body", "transcript-search-input",
    "transcript-results-list", "transcript-match-count",
]);
global.document.getElementById("transcript-explorer-body").style.display = "block";
global.activeSegments = [];
global.activeVideoId = 10;

const seenEditLookups = [];
const clickedEdits = [];
global.getSegmentEdit = (seg, idx) => {
    seenEditLookups.push({ idx, start: seg.start });
    return idx === 205 ? { original: "texto antigo", text: seg.text, start: seg.start } : null;
};
global.startTranscriptEdit = (_row, seg, idx) => {
    clickedEdits.push({ idx, text: seg.text });
};
"""
        + utils_js
        + "\n"
        + transcript_js
        + r"""
const segments = [];
for (let i = 0; i < 200; i++) {
    segments.push({ start: i * 2, end: i * 2 + 1, speaker: "Ana", text: `fala comum ${i}` });
}
segments.push({ start: 500, end: 502, speaker: "", text: "sem locutor explicito" });
segments.push({ start: 504, end: 506, speaker: null, text: null });
segments.push({ start: 508, end: 510, speaker: undefined, text: undefined });
segments.push({ start: 512, end: 514, speaker: "Discord", text: "canal do discord" });
segments.push({ start: 516, end: 518, speaker: "Vários", text: "fala sobreposta alvo" });
segments.push({ start: 520, end: 522, speaker: "Beto", text: "fala editada alvo", overlap: true });

setupTranscriptExplorer(segments);

const list = document.getElementById("transcript-results-list");
const countEl = document.getElementById("transcript-match-count");
const searchInp = document.getElementById("transcript-search-input");
const speakerSel = document.getElementById("transcript-speaker-filter");
const overlapChk = document.getElementById("transcript-overlap-only");

// 1. Limite de 150 linhas e inserção única com DocumentFragment
const initialChildren = list.children.length;
const initialCountText = countEl.textContent;
const initialAppendCalls = list.appendChildCalls;
const initialReplaceCalls = list.replaceChildrenCalls;
const usedFragment = Boolean(list.lastReplaceArgs[0] && list.lastReplaceArgs[0].isFragment);

// 2. Busca por "discord" não deve casar segmentos com speaker vazio/null/undefined
searchInp.value = "discord";
renderTranscriptResults();
const discordQueryCount = countEl.textContent;
const discordQueryRows = list.children.length;

// 3. Filtro por locutor "Discord" deve casar speaker vazio/null/undefined + "Discord"
searchInp.value = "";
speakerSel.value = "Discord";
renderTranscriptResults();
const discordFilterCount = countEl.textContent;

// 4. Busca no fim do array + verificação de idx exato sem indexOf
let indexOfCalls = 0;
activeSegments.indexOf = () => { indexOfCalls++; return -1; };
seenEditLookups.length = 0;
speakerSel.value = "";
searchInp.value = "alvo";
renderTranscriptResults();
const lateMatchCount = countEl.textContent;
const lateEditIndices = seenEditLookups.map(x => x.idx);
// Simular clique no botão Editar da segunda linha (idx 205)
const secondRow = list.children[1];
const actionsDiv = secondRow.children[0];
const btnEdit = actionsDiv.children.find(c => c.dataset && c.dataset.act === "edit");
btnEdit.dispatch("click");

// 5. Filtro overlapOnly combinado com busca
overlapChk.checked = true;
searchInp.value = "alvo";
renderTranscriptResults();
const overlapMatchCount = countEl.textContent;

// 6. Fallback seguro quando activeSegments é substituído diretamente (dessincronizado)
overlapChk.checked = false;
searchInp.value = "dessincronizado";
activeSegments = [
    null,
    { start: 10, end: 12, speaker: "Lia", text: "item dessincronizado ok" },
];
renderTranscriptResults();
const fallbackCount = countEl.textContent;

console.log(JSON.stringify({
    initialChildren,
    initialCountText,
    initialAppendCalls,
    initialReplaceCalls,
    usedFragment,
    discordQueryCount,
    discordQueryRows,
    discordFilterCount,
    indexOfCalls,
    lateMatchCount,
    lateEditIndices,
    clickedEdits,
    overlapMatchCount,
    fallbackCount,
}));
"""
    )

    out = _run_node(node_code)
    assert out["initialChildren"] == 150
    assert out["initialCountText"] == "Mostrando 150 de 206 falas"
    assert out["initialAppendCalls"] == 0
    assert out["initialReplaceCalls"] == 1
    assert out["usedFragment"] is True
    assert out["discordQueryCount"] == "1 fala(s) encontrada(s)"
    assert out["discordQueryRows"] == 1
    assert out["discordFilterCount"] == "4 fala(s) encontrada(s)"
    assert out["indexOfCalls"] == 0
    assert out["lateMatchCount"] == "2 fala(s) encontrada(s)"
    assert out["lateEditIndices"] == [204, 205]
    assert out["clickedEdits"] == [{"idx": 205, "text": "fala editada alvo"}]
    assert out["overlapMatchCount"] == "2 fala(s) encontrada(s)"
    assert out["fallbackCount"] == "1 fala(s) encontrada(s)"


def test_edicao_e_desfazer_atualizam_indice_de_busca():
    utils_js = (STATIC_JS / "utils.js").read_text(encoding="utf-8")
    transcript_js = (STATIC_JS / "transcript.js").read_text(encoding="utf-8")
    edit_js = (STATIC_JS / "transcript_edit.js").read_text(encoding="utf-8")

    node_code = (
        _dom_harness_js()
        + r"""
global.document = createMockDocument([
    "transcript-count-badge", "transcript-overlap-badge", "transcript-overlap-only",
    "transcript-speaker-filter", "transcript-explorer-body", "transcript-search-input",
    "transcript-results-list", "transcript-match-count", "glossary-suggestions",
]);
if (!global.document.querySelector) global.document.querySelector = () => null;
global.window = global;
global.document.getElementById("transcript-explorer-body").style.display = "block";
global.activeSegments = [];
global.activeVideoId = 42;
global.allVideos = [];

const fetchResponses = [
    {
        ok: true,
        status: 200,
        json: async () => ({
            text: "o Jett chegou",
            edits: { "1": { start: 2.0, original: "o jet chegou", text: "o Jett chegou" } },
            glossary_suggestions: [],
        }),
    },
    {
        ok: true,
        status: 200,
        json: async () => ({
            text: "o jet chegou",
            edits: {},
            glossary_suggestions: [],
        }),
    },
];
global.fetch = async () => fetchResponses.shift();
"""
        + utils_js
        + "\n"
        + (STATIC_JS / "api.js").read_text(encoding="utf-8")
        + "\n"
        + transcript_js
        + "\n"
        + edit_js
        + r"""
(async () => {
    setupTranscriptExplorer([
        { start: 0.0, end: 2.0, speaker: "Ana", text: "oi gente" },
        { start: 2.0, end: 4.0, speaker: "Beto", text: "o jet chegou" },
    ]);

    const list = document.getElementById("transcript-results-list");
    const searchInp = document.getElementById("transcript-search-input");
    const countEl = document.getElementById("transcript-match-count");

    // Editar segmento de índice 1
    const row1 = list.children[1];
    startTranscriptEdit(row1, activeSegments[1], 1);
    const editBox = row1.children[0];
    editBox.querySelector("textarea").value = "o Jett chegou";
    editBox.dispatch("click", { target: { dataset: { act: "save" } } });
    await new Promise(r => setImmediate(r));

    searchInp.value = "jett";
    renderTranscriptResults();
    const afterSaveJett = countEl.textContent;
    const afterSaveText = activeSegments[1].text;

    // Desfazer edição no segmento de índice 1
    const editedRow = list.children[0];
    startTranscriptEdit(editedRow, activeSegments[1], 1);
    const undoBox = editedRow.children[0];
    undoBox.dispatch("click", { target: { dataset: { act: "undo" } } });
    await new Promise(r => setImmediate(r));

    searchInp.value = "jett";
    renderTranscriptResults();
    const afterUndoJett = countEl.textContent;

    searchInp.value = "jet";
    renderTranscriptResults();
    const afterUndoJet = countEl.textContent;

    console.log(JSON.stringify({
        afterSaveJett,
        afterSaveText,
        afterUndoJett,
        afterUndoJet,
    }));
})();
"""
    )

    out = _run_node(node_code)
    assert out["afterSaveText"] == "o Jett chegou"
    assert out["afterSaveJett"] == "1 fala(s) encontrada(s)"
    assert out["afterUndoJett"] == "0 fala(s) encontrada(s)"
    assert out["afterUndoJet"] == "1 fala(s) encontrada(s)"


@pytest.mark.benchmark
def test_benchmark_busca_transcricao_5k_e_10k():
    utils_js = (STATIC_JS / "utils.js").read_text(encoding="utf-8")
    transcript_js = (STATIC_JS / "transcript.js").read_text(encoding="utf-8")

    node_code = (
        _dom_harness_js()
        + r"""
const { performance } = require("perf_hooks");

global.document = createMockDocument([
    "transcript-count-badge", "transcript-overlap-badge", "transcript-overlap-only",
    "transcript-speaker-filter", "transcript-explorer-body", "transcript-search-input",
    "transcript-results-list", "transcript-match-count",
]);
global.document.getElementById("transcript-explorer-body").style.display = "block";
global.activeSegments = [];
global.activeVideoId = 99;
global.getSegmentEdit = () => null;
global.startTranscriptEdit = () => {};
"""
        + utils_js
        + "\n"
        + transcript_js
        + r"""
function legacyRenderTranscriptResults() {
    const list = document.getElementById("transcript-results-list");
    const countEl = document.getElementById("transcript-match-count");
    if (!list) return;
    const q = (document.getElementById("transcript-search-input")?.value || "").trim().toLowerCase();
    const spkFilter = document.getElementById("transcript-speaker-filter")?.value || "";
    const overlapOnly = Boolean(document.getElementById("transcript-overlap-only")?.checked);
    const matched = activeSegments.filter(seg => {
        if (spkFilter && (seg.speaker || "Discord") !== spkFilter) return false;
        if (overlapOnly && !isOverlapSegment(seg)) return false;
        if (q) {
            const txt = String(seg.text || "").toLowerCase();
            const spk = String(seg.speaker || "").toLowerCase();
            return txt.includes(q) || spk.includes(q);
        }
        return true;
    });
    const maxRender = 150;
    const shown = matched.slice(0, maxRender);
    if (countEl) {
        countEl.textContent = matched.length > maxRender
            ? `Mostrando ${maxRender} de ${matched.length} falas (refine a busca)`
            : `${matched.length} fala(s) encontrada(s)`;
    }
    list.replaceChildren();
    shown.forEach(seg => {
        const tsStart = formatSecondsToHHMMSS(seg.start);
        const tsEnd = formatSecondsToHHMMSS(seg.end);
        const row = document.createElement("div");
        row.className = "transcript-row";
        row.innerHTML = `
            <div class="transcript-row-text">
                <span class="chapter-ts">${escapeHtml(tsStart)}</span>
                <span class="transcript-row-speaker">[${escapeHtml(seg.speaker || "Discord")}]</span>
                <span>${escapeHtml(seg.text || "")}</span>
            </div>
        `;
        const actions = document.createElement("div");
        actions.className = "transcript-row-actions";
        const btnSetStart = document.createElement("button");
        btnSetStart.addEventListener("click", () => {});
        const btnSetEnd = document.createElement("button");
        btnSetEnd.title = `Definir ${tsEnd} como fim do Corte Manual`;
        btnSetEnd.addEventListener("click", () => {});
        const idx = activeSegments.indexOf(seg);
        getSegmentEdit(seg, idx);
        const btnEdit = document.createElement("button");
        btnEdit.addEventListener("click", () => startTranscriptEdit(row, seg, idx));
        actions.appendChild(btnEdit);
        actions.appendChild(btnSetStart);
        actions.appendChild(btnSetEnd);
        row.appendChild(actions);
        list.appendChild(row);
    });
}

function makeSegments(n) {
    const arr = new Array(n);
    const lateStart = n - 200;
    for (let i = 0; i < n; i++) {
        arr[i] = {
            start: i * 1.5,
            end: i * 1.5 + 1.2,
            speaker: i % 3 === 0 ? "Host" : (i % 3 === 1 ? "Lucas" : "Discord"),
            text: i >= lateStart
                ? `Jogada INSANA de Clutch no final ${i}`
                : `Conversa normal de partida numero ${i} no mapa`,
        };
    }
    return arr;
}

function bench(fn, runs) {
    // aquecimento
    fn();
    const t0 = performance.now();
    for (let i = 0; i < runs; i++) fn();
    return (performance.now() - t0) / runs;
}

const results = {};
const searchInp = document.getElementById("transcript-search-input");
const list = document.getElementById("transcript-results-list");

for (const n of [5000, 10000]) {
    const segs = makeSegments(n);
    setupTranscriptExplorer(segs);
    searchInp.value = "clutch";

    const beforeMs = bench(legacyRenderTranscriptResults, 10);
    const legacyCount = document.getElementById("transcript-match-count").textContent;

    list.appendChildCalls = 0;
    list.replaceChildrenCalls = 0;
    const afterMs = bench(renderTranscriptResults, 10);
    const optimizedCount = document.getElementById("transcript-match-count").textContent;

    results[String(n)] = {
        beforeMs,
        afterMs,
        legacyCount,
        optimizedCount,
        appendChildCalls: list.appendChildCalls,
        replaceChildrenCalls: list.replaceChildrenCalls,
    };
}

console.log(JSON.stringify(results));
"""
    )

    out = _run_node(node_code)
    for key in ("5000", "10000"):
        r = out[key]
        assert r["legacyCount"] == "Mostrando 150 de 200 falas (refine a busca)"
        assert r["optimizedCount"] == "Mostrando 150 de 200 falas"
        assert r["appendChildCalls"] == 0
        # 1 aquecimento + 10 execuções = 11 chamadas únicas de replaceChildren
        assert r["replaceChildrenCalls"] == 11
        assert r["afterMs"] < r["beforeMs"], (
            f"N={key}: esperado afterMs ({r['afterMs']:.3f}ms) < beforeMs ({r['beforeMs']:.3f}ms)"
        )


def test_paginacao_locutor_e_toast_corte_manual():
    utils_js = (STATIC_JS / "utils.js").read_text(encoding="utf-8")
    transcript_js = (STATIC_JS / "transcript.js").read_text(encoding="utf-8")
    edit_js = (STATIC_JS / "transcript_edit.js").read_text(encoding="utf-8")

    node_code = (
        _dom_harness_js()
        + r"""
MockElement.prototype.querySelector = function (sel) {
    if (sel === ".transcript-row-text") {
        if (!this._textBox) this._textBox = new MockElement("div");
        return this._textBox;
    }
    if (sel === ".transcript-row-actions") {
        return this.children.find(c => c.className === "transcript-row-actions") || new MockElement("div");
    }
    if (sel === ".transcript-edit-speaker") {
        if (!this._speakerSel) this._speakerSel = new MockElement("select");
        return this._speakerSel;
    }
    if (sel === "textarea") {
        if (!this._textarea) this._textarea = new MockElement("textarea");
        return this._textarea;
    }
    if (sel === "[data-role=msg]") {
        if (!this._msg) this._msg = new MockElement("small");
        return this._msg;
    }
    return null;
};

global.document = createMockDocument([
    "transcript-count-badge", "transcript-overlap-badge", "transcript-overlap-only",
    "transcript-speaker-filter", "transcript-explorer-body", "transcript-search-input",
    "transcript-results-list", "transcript-match-count", "transcript-pagination",
    "btn-transcript-load-more", "glossary-suggestions", "manual-cut-start",
    "manual-cut-end", "manual-cut-title",
]);
global.activeSegments = [];
global.activeKnownFriends = ["Rafael", "Gabriel"];
global.studioConfig = { host_name: "Matheus" };
global.activeVideoId = 77;
global.allVideos = [];
global.activePreviewUrls = [];

let selectedTab = null;
let focusedManualStart = false;
global.window = {
    selectResultTab(panelId) { selectedTab = panelId; },
    matchMedia: () => ({ matches: true }),
};
global.document.getElementById("manual-cut-start").focus = () => { focusedManualStart = true; };

const shownToasts = [];
global.showToast = (message, opts) => {
    shownToasts.push({ message, opts });
    return { id: opts.id };
};
global.dismissToast = () => {};

const sentPayloads = [];
global.fetch = async (url, init) => {
    sentPayloads.push({ url, body: JSON.parse(init.body) });
    if (url.endsWith("/edit")) {
        return {
            ok: true,
            status: 200,
            json: async () => ({
                text: "fala 0 editada",
                speaker: "Rafael",
                edits: {
                    "0": {
                        start: 0,
                        original: "fala 0",
                        text: "fala 0 editada",
                        original_speaker: "Matheus",
                        speaker: "Rafael",
                    },
                },
                glossary_suggestions: [],
            }),
        };
    }
    return {
        ok: true,
        status: 200,
        json: async () => ({
            text: "fala 0",
            speaker: "Matheus",
            edits: {},
            glossary_suggestions: [],
        }),
    };
};
"""
        + utils_js
        + (STATIC_JS / "api.js").read_text(encoding="utf-8")
        + "\n"
        + transcript_js
        + "\n"
        + edit_js
        + r"""
(async () => {
    const segs = [];
    for (let i = 0; i < 210; i++) {
        segs.push({ start: i * 2, end: i * 2 + 1.5, speaker: i % 2 === 0 ? "Matheus" : "Lucas", text: `fala ${i}` });
    }
    setupTranscriptExplorer(segs);

    const list = document.getElementById("transcript-results-list");
    const pagination = document.getElementById("transcript-pagination");
    const loadMoreBtn = document.getElementById("btn-transcript-load-more");
    const searchInp = document.getElementById("transcript-search-input");

    const page1Count = list.children.length;
    const paginationVisiblePage1 = !pagination.hidden;
    const loadMoreLabelPage1 = loadMoreBtn.textContent;

    // Carregar página 2 (anexa os 60 restantes)
    loadMoreTranscriptResults();
    const page2Count = list.children.length;
    const paginationVisiblePage2 = !pagination.hidden;

    // Alterar busca reinicia para página 1
    searchInp.value = "fala";
    renderTranscriptResults();
    const afterFilterResetCount = list.children.length;

    // Testar edição de locutor + desfazer
    const row0 = list.children[0];
    startTranscriptEdit(row0, activeSegments[0], 0);
    const editBox = row0.children[0];
    const spkSel = editBox.querySelector(".transcript-edit-speaker");
    const spkOptions = spkSel.children.map(o => o.value);
    spkSel.value = "Rafael";
    editBox.querySelector("textarea").value = "fala 0 editada";
    editBox.dispatch("click", { target: { dataset: { act: "save" } } });
    await new Promise(r => setImmediate(r));
    const speakerAfterSave = activeSegments[0].speaker;

    // Desfazer edição
    const row0After = list.children[0];
    startTranscriptEdit(row0After, activeSegments[0], 0);
    const undoBox = row0After.children[0];
    undoBox.dispatch("click", { target: { dataset: { act: "undo" } } });
    await new Promise(r => setImmediate(r));
    const speakerAfterUndo = activeSegments[0].speaker;

    // Clicar em Início e acionar "Ir para Corte manual" no toast
    const rowForCut = list.children[5];
    const actionsDiv = rowForCut.children[0];
    const btnStart = actionsDiv.children.find(b => b.textContent === "Início");
    btnStart.dispatch("click");
    const toastMessage = shownToasts[0].message;
    const toastActionLabel = shownToasts[0].opts.actionLabel;
    shownToasts[0].opts.onAction({ id: "transcript-manual-cut-toast" });

    console.log(JSON.stringify({
        page1Count,
        paginationVisiblePage1,
        loadMoreLabelPage1,
        page2Count,
        paginationVisiblePage2,
        afterFilterResetCount,
        spkOptions,
        sentEditSpeaker: sentPayloads[0].body.speaker,
        speakerAfterSave,
        speakerAfterUndo,
        toastMessage,
        toastActionLabel,
        selectedTab,
        focusedManualStart,
        manualCutStartValue: document.getElementById("manual-cut-start").value,
    }));
})();
"""
    )

    out = _run_node(node_code)
    assert out["page1Count"] == 150
    assert out["paginationVisiblePage1"] is True
    assert "60 restantes" in out["loadMoreLabelPage1"]
    assert out["page2Count"] == 210
    assert out["paginationVisiblePage2"] is False
    assert out["afterFilterResetCount"] == 150
    assert set(out["spkOptions"]) >= {"Gabriel", "Lucas", "Matheus", "Rafael"}
    assert out["sentEditSpeaker"] == "Rafael"
    assert out["speakerAfterSave"] == "Rafael"
    assert out["speakerAfterUndo"] == "Matheus"
    assert out["toastMessage"] == "Início do corte manual definido em 00:00:08"
    assert out["toastActionLabel"] == "Ir para Corte manual"
    assert out["selectedTab"] == "tab-momentos"
    assert out["focusedManualStart"] is True
    assert out["manualCutStartValue"] == "00:00:08"


def test_audio_legenda_pausa_ao_trocar_aba_e_invalida_fetch_pendente():
    utils_js = (STATIC_JS / "utils.js").read_text(encoding="utf-8")
    transcript_js = (STATIC_JS / "transcript.js").read_text(encoding="utf-8")

    node_code = (
        _dom_harness_js()
        + r"""
MockElement.prototype.querySelector = function (sel) {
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
        return actions.children.find(c => c.dataset && c.dataset.act === "play") || null;
    }
    return null;
};
MockElement.prototype.querySelectorAll = function (sel) {
    if (sel === ".transcript-row") {
        return this.children.filter(c => c.className === "transcript-row");
    }
    return [];
};

const docListeners = {};
global.document = createMockDocument([
    "tab-transcricao",
    "transcript-count-badge",
    "transcript-overlap-badge",
    "transcript-overlap-only",
    "transcript-speaker-filter",
    "transcript-explorer-body",
    "transcript-search-input",
    "transcript-results-list",
    "transcript-match-count",
    "transcript-audio-bar",
    "transcript-audio-label",
    "transcript-audio-el",
    "btn-transcript-audio-toggle",
    "transcript-audio-seek",
    "transcript-audio-time",
]);
global.document.addEventListener = (type, fn) => {
    if (!docListeners[type]) docListeners[type] = [];
    docListeners[type].push(fn);
};
global.document.dispatch = (type, ev) => {
    for (const fn of docListeners[type] || []) fn(ev);
};

const audioEl = document.getElementById("transcript-audio-el");
audioEl.src = "";
audioEl.paused = true;
audioEl.ended = false;
audioEl.duration = 4;
audioEl.currentTime = 0;
let pauseCalls = 0;
audioEl.play = async () => {
    audioEl.paused = false;
    audioEl.dispatch("play");
};
audioEl.pause = () => {
    pauseCalls++;
    audioEl.paused = true;
    audioEl.dispatch("pause");
};
audioEl.removeAttribute = (attr) => {
    if (attr === "src") audioEl.src = "";
};

document.getElementById("transcript-audio-bar").hidden = true;
document.getElementById("tab-transcricao").hidden = false;

global.activeSegments = [];
global.activeVideoId = 10;
global.activePreviewUrls = [];
global.getSegmentEdit = () => null;
global.startTranscriptEdit = () => {};
global.showToast = () => {};

let urlSeq = 0;
global.URL = {
    createObjectURL: () => `blob:audio-${++urlSeq}`,
    revokeObjectURL: () => {},
};

const pendingFetches = [];
global.fetch = () =>
    new Promise((resolve) => {
        pendingFetches.push(resolve);
    });
"""
        + utils_js
        + "\n"
        + (STATIC_JS / "api.js").read_text(encoding="utf-8")
        + "\n"
        + transcript_js
        + r"""
(async () => {
    setupTranscriptExplorer([
        { start: 1, end: 5, speaker: "Ana", text: "primeira fala" },
        { start: 10, end: 14, speaker: "Beto", text: "segunda fala" },
    ]);

    const list = document.getElementById("transcript-results-list");
    const toggleBtn = document.getElementById("btn-transcript-audio-toggle");
    const tabPanel = document.getElementById("tab-transcricao");

    // 1. Tocar fala 0
    const playPromise0 = playTranscriptSegment(activeSegments[0], 0);
    pendingFetches.shift()({
        ok: true,
        status: 200,
        blob: async () => ({ size: 12 }),
    });
    await playPromise0;

    const row0BtnPlaying = list.children[0].querySelector('[data-act="play"]');
    const playingState = {
        paused: audioEl.paused,
        src: audioEl.src,
        btnText: row0BtnPlaying.textContent,
        ariaPressed: row0BtnPlaying.attributes["aria-pressed"],
        rowPlaying: list.children[0].classList.contains("is-playing"),
        toggleText: toggleBtn.textContent,
    };

    // 2. Disparar guide:tabchange para a própria aba não pausa
    document.dispatch("guide:tabchange", { detail: { panelId: "tab-transcricao" } });
    const pausedAfterSameTab = audioEl.paused;

    // 3. Disparar guide:tabchange para outra aba pausa e sincroniza UI
    const pauseCallsBeforeLeave = pauseCalls;
    tabPanel.hidden = "until-found";
    document.dispatch("guide:tabchange", { detail: { panelId: "tab-momentos" } });
    const afterLeaveTab = {
        paused: audioEl.paused,
        pauseCallsDelta: pauseCalls - pauseCallsBeforeLeave,
        btnText: row0BtnPlaying.textContent,
        ariaPressed: row0BtnPlaying.attributes["aria-pressed"],
        rowPlaying: list.children[0].classList.contains("is-playing"),
        toggleText: toggleBtn.textContent,
    };

    // 4. Voltar para a aba, iniciar fetch da fala 1 e sair antes de concluir
    tabPanel.hidden = false;
    const playPromise1 = playTranscriptSegment(activeSegments[1], 1);
    const row1Btn = list.children[1].querySelector('[data-act="play"]');
    const loadingTextBeforeLeave = row1Btn.textContent;
    const srcBeforePendingLeave = audioEl.src;

    tabPanel.hidden = "until-found";
    document.dispatch("guide:tabchange", { detail: { panelId: "tab-vozes" } });
    const loadingTextAfterLeave = row1Btn.textContent;
    const loadingDisabledAfterLeave = row1Btn.disabled;

    pendingFetches.shift()({
        ok: true,
        status: 200,
        blob: async () => ({ size: 18 }),
    });
    await playPromise1;

    console.log(JSON.stringify({
        tabChangeListenerCount: (docListeners["guide:tabchange"] || []).length,
        playingState,
        pausedAfterSameTab,
        afterLeaveTab,
        loadingTextBeforeLeave,
        loadingTextAfterLeave,
        loadingDisabledAfterLeave,
        srcUnchangedAfterPendingLeave: audioEl.src === srcBeforePendingLeave,
        pausedAfterPendingResolve: audioEl.paused,
    }));
})();
"""
    )

    out = _run_node(node_code)
    assert out["tabChangeListenerCount"] == 1
    assert out["playingState"] == {
        "paused": False,
        "src": "blob:audio-1",
        "btnText": "Ouvindo",
        "ariaPressed": "true",
        "rowPlaying": True,
        "toggleText": "❚❚",
    }
    assert out["pausedAfterSameTab"] is False
    assert out["afterLeaveTab"] == {
        "paused": True,
        "pauseCallsDelta": 1,
        "btnText": "Ouvir",
        "ariaPressed": "false",
        "rowPlaying": False,
        "toggleText": "▶",
    }
    assert out["loadingTextBeforeLeave"] == "Carregando..."
    assert out["loadingTextAfterLeave"] == "Ouvir"
    assert out["loadingDisabledAfterLeave"] is False
    assert out["srcUnchangedAfterPendingLeave"] is True
    assert out["pausedAfterPendingResolve"] is True


def test_audio_legenda_corrida_cache_vs_fetch_e_erro_restaura_barra():
    utils_js = (STATIC_JS / "utils.js").read_text(encoding="utf-8")
    transcript_js = (STATIC_JS / "transcript.js").read_text(encoding="utf-8")

    node_code = (
        _dom_harness_js()
        + r"""
MockElement.prototype.querySelector = function (sel) {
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
        return actions.children.find(c => c.dataset && c.dataset.act === "play") || null;
    }
    return null;
};
MockElement.prototype.querySelectorAll = function (sel) {
    if (sel === ".transcript-row") {
        return this.children.filter(c => c.className === "transcript-row");
    }
    return [];
};

global.document = createMockDocument([
    "tab-transcricao",
    "transcript-count-badge",
    "transcript-overlap-badge",
    "transcript-overlap-only",
    "transcript-speaker-filter",
    "transcript-explorer-body",
    "transcript-search-input",
    "transcript-results-list",
    "transcript-match-count",
    "transcript-audio-bar",
    "transcript-audio-label",
    "transcript-audio-el",
    "btn-transcript-audio-toggle",
    "transcript-audio-seek",
    "transcript-audio-time",
]);

const audioEl = document.getElementById("transcript-audio-el");
audioEl.src = "";
audioEl.paused = true;
audioEl.ended = false;
audioEl.duration = 4;
audioEl.currentTime = 0;
audioEl.play = async () => {
    audioEl.paused = false;
    audioEl.dispatch("play");
};
audioEl.pause = () => {
    audioEl.paused = true;
    audioEl.dispatch("pause");
};
audioEl.removeAttribute = (attr) => {
    if (attr === "src") audioEl.src = "";
};

const bar = document.getElementById("transcript-audio-bar");
const labelEl = document.getElementById("transcript-audio-label");
bar.hidden = true;
document.getElementById("tab-transcricao").hidden = false;

global.activeSegments = [];
global.activeVideoId = 20;
global.activePreviewUrls = [];
global.getSegmentEdit = () => null;
global.startTranscriptEdit = () => {};

const toasts = [];
global.showToast = (msg, opts) => {
    toasts.push({ msg, kind: opts?.kind || "" });
};

let urlSeq = 0;
global.URL = {
    createObjectURL: () => `blob:race-${++urlSeq}`,
    revokeObjectURL: () => {},
};

const pendingFetches = [];
global.fetch = (url) =>
    new Promise((resolve) => {
        pendingFetches.push({ url, resolve });
    });
"""
        + utils_js
        + "\n"
        + (STATIC_JS / "api.js").read_text(encoding="utf-8")
        + "\n"
        + transcript_js
        + r"""
(async () => {
    setupTranscriptExplorer([
        { start: 1, end: 5, speaker: "Ana", text: "fala zero" },
        { start: 10, end: 14, speaker: "Beto", text: "fala um lenta" },
        { start: 20, end: 24, speaker: "Caio", text: "fala dois" },
        { start: 30, end: 34, speaker: "Duda", text: "fala tres falha" },
    ]);

    // 1. Falha de fetch SEM áudio prévio: barra permanece oculta e erro só no toast
    const failNoPrev = playTranscriptSegment(activeSegments[3], 3);
    pendingFetches.shift().resolve({
        ok: false,
        status: 500,
        json: async () => ({ detail: "Erro simulado de áudio" }),
    });
    await failNoPrev;

    const afterFailNoPrev = {
        barHidden: bar.hidden,
        labelText: labelEl.textContent,
        audioSrc: audioEl.src,
        toastCount: toasts.length,
        toastKind: toasts[0]?.kind,
    };

    // 2. Carregar fala 0 (fica em cache) e depois fala 2 (muda activeTranscriptAudioIdx para 2)
    const load0 = playTranscriptSegment(activeSegments[0], 0);
    pendingFetches.shift().resolve({
        ok: true,
        status: 200,
        blob: async () => ({ size: 10 }),
    });
    await load0;
    const cachedUrl0 = audioEl.src;

    const load2 = playTranscriptSegment(activeSegments[2], 2);
    pendingFetches.shift().resolve({
        ok: true,
        status: 200,
        blob: async () => ({ size: 10 }),
    });
    await load2;

    // 3. Iniciar fetch lento para fala 1 e clicar na fala 0 em cache antes de fala 1 responder
    const slowFetch1 = playTranscriptSegment(activeSegments[1], 1);
    const seqBeforeCachedClick = transcriptAudioRequestSeq;
    await playTranscriptSegment(activeSegments[0], 0);
    const seqAfterCachedClick = transcriptAudioRequestSeq;

    // Resolver fetch atrasado da fala 1: não deve sobrescrever audioEl.src nem labelEl
    pendingFetches.shift().resolve({
        ok: true,
        status: 200,
        blob: async () => ({ size: 10 }),
    });
    await slowFetch1;

    const afterRace = {
        seqIncrementedOnCache: seqAfterCachedClick > seqBeforeCachedClick,
        srcStillCached0: audioEl.src === cachedUrl0,
        labelStill0: labelEl.textContent,
        barHidden: bar.hidden,
    };

    // 4. Falha de fetch COM áudio prévio carregado preserva barra e rótulo anteriores
    const failWithPrev = playTranscriptSegment(activeSegments[3], 3);
    pendingFetches.shift().resolve({
        ok: false,
        status: 500,
        json: async () => ({ detail: "Falha com áudio anterior" }),
    });
    await failWithPrev;

    const afterFailWithPrev = {
        barHidden: bar.hidden,
        labelText: labelEl.textContent,
        srcStillCached0: audioEl.src === cachedUrl0,
        toastCount: toasts.length,
    };

    console.log(JSON.stringify({
        afterFailNoPrev,
        afterRace,
        afterFailWithPrev,
    }));
})();
"""
    )

    out = _run_node(node_code)
    assert out["afterFailNoPrev"] == {
        "barHidden": True,
        "labelText": "",
        "audioSrc": "",
        "toastCount": 1,
        "toastKind": "error",
    }
    assert out["afterRace"] == {
        "seqIncrementedOnCache": True,
        "srcStillCached0": True,
        "labelStill0": "00:00:01 · [Ana]",
        "barHidden": False,
    }
    assert out["afterFailWithPrev"] == {
        "barHidden": False,
        "labelText": "00:00:01 · [Ana]",
        "srcStillCached0": True,
        "toastCount": 2,
    }


def test_troca_video_limpa_busca_substituicao_e_botao_limpar_filtros():
    utils_js = (STATIC_JS / "utils.js").read_text(encoding="utf-8")
    transcript_js = (STATIC_JS / "transcript.js").read_text(encoding="utf-8")
    edit_js = (STATIC_JS / "transcript_edit.js").read_text(encoding="utf-8")

    node_code = (
        _dom_harness_js()
        + r"""
MockElement.prototype.querySelector = function (sel) {
    if (sel === ".transcript-row-text") {
        if (!this._textBox) this._textBox = new MockElement("div");
        return this._textBox;
    }
    if (sel === ".transcript-row-body") {
        if (!this._bodySpan) this._bodySpan = new MockElement("span");
        return this._bodySpan;
    }
    return null;
};

global.document = createMockDocument([
    "transcript-count-badge",
    "transcript-overlap-badge",
    "transcript-overlap-only",
    "transcript-speaker-filter",
    "transcript-explorer-body",
    "transcript-search-input",
    "transcript-results-list",
    "transcript-match-count",
    "transcript-replace-row",
    "transcript-replace-input",
    "transcript-replace-whole-word",
    "transcript-replace-case",
    "btn-toggle-transcript-replace",
    "btn-transcript-replace-all",
    "transcript-feedback-strip",
    "glossary-suggestions",
    "btn-transcript-undo-batch",
]);
global.document.getElementById("transcript-explorer-body").style.display = "block";
global.document.getElementById("transcript-replace-row").hidden = true;
global.document.getElementById("transcript-search-input").placeholder = "Digite uma palavra ou frase";
global.document.createTextNode = (text) => ({ textContent: String(text) });
global.activeSegments = [];
global.activeVideoId = 101;
global.getSegmentEdit = () => null;
global.startTranscriptEdit = () => {};
"""
        + utils_js
        + "\n"
        + transcript_js
        + "\n"
        + edit_js
        + r"""
setupTranscriptExplorer([
    { start: 0, end: 2, speaker: "Ana", text: "alpha no video um" },
    { start: 3, end: 5, speaker: "Beto", text: "beta sobreposta", overlap: true },
]);

const list = document.getElementById("transcript-results-list");
const searchInp = document.getElementById("transcript-search-input");
const speakerSel = document.getElementById("transcript-speaker-filter");
const overlapChk = document.getElementById("transcript-overlap-only");
const replaceRow = document.getElementById("transcript-replace-row");
const replaceInp = document.getElementById("transcript-replace-input");
const wholeWordChk = document.getElementById("transcript-replace-whole-word");
const caseChk = document.getElementById("transcript-replace-case");
const toggleReplaceBtn = document.getElementById("btn-toggle-transcript-replace");

// 1. Estado vazio com filtros ativos exibe botão Limpar filtros funcional
searchInp.value = "termo-inexistente";
speakerSel.value = "Ana";
overlapChk.checked = true;
renderTranscriptResults();

const emptyWrap = list.children[0];
const clearBtn = emptyWrap ? emptyWrap.children.find(c => c.id === "btn-clear-transcript-filters") : null;
const clearBtnLabel = clearBtn ? clearBtn.textContent : null;
clearBtn.dispatch("click");

const afterClearFilters = {
    searchVal: searchInp.value,
    speakerVal: speakerSel.value,
    overlapChecked: overlapChk.checked,
    renderedRows: list.children.length,
};

// 2. Armar busca + substituição no vídeo 101
searchInp.value = "alpha";
setTranscriptReplaceOpen(true);
replaceInp.value = "omega";
wholeWordChk.checked = true;
caseChk.checked = true;
renderTranscriptResults();

const armedReplaceState = {
    replaceHidden: replaceRow.hidden,
    ariaPressed: toggleReplaceBtn.attributes["aria-pressed"],
    ariaExpanded: toggleReplaceBtn.attributes["aria-expanded"],
    placeholder: searchInp.placeholder,
    hasPreviewRegex: Boolean(lastTranscriptPreviewSpec && lastTranscriptPreviewSpec.regex),
};

// 3. Re-renderizar o MESMO vídeo preserva busca e painel de substituição
setupTranscriptExplorer([
    { start: 0, end: 2, speaker: "Ana", text: "alpha no video um atualizado" },
    { start: 3, end: 5, speaker: "Beto", text: "beta sobreposta", overlap: true },
]);
const sameVideoPreserved = {
    searchVal: searchInp.value,
    replaceVal: replaceInp.value,
    replaceHidden: replaceRow.hidden,
};

// 4. Trocar para vídeo 202 limpa busca, substituição, opções e fecha painel antes da 1ª renderização
activeVideoId = 202;
setupTranscriptExplorer([
    { start: 0, end: 2, speaker: "Caio", text: "fala do video dois" },
    { start: 4, end: 6, speaker: "Duda", text: "outra fala do video dois" },
]);

const afterVideoSwitch = {
    searchVal: searchInp.value,
    placeholder: searchInp.placeholder,
    replaceVal: replaceInp.value,
    wholeWordChecked: wholeWordChk.checked,
    caseChecked: caseChk.checked,
    replaceHidden: replaceRow.hidden,
    ariaPressed: toggleReplaceBtn.attributes["aria-pressed"],
    ariaExpanded: toggleReplaceBtn.attributes["aria-expanded"],
    previewRegexIsNull: Boolean(lastTranscriptPreviewSpec && lastTranscriptPreviewSpec.regex === null),
    renderedRows: list.children.length,
};

// 5. Vídeo sem falas e sem filtros ativos não exibe botão Limpar filtros
activeVideoId = 303;
setupTranscriptExplorer([]);
const emptyNoFiltersWrap = list.children[0];
const hasClearBtnWithoutFilters = Boolean(
    emptyNoFiltersWrap && emptyNoFiltersWrap.children.some(c => c.id === "btn-clear-transcript-filters")
);

console.log(JSON.stringify({
    clearBtnLabel,
    afterClearFilters,
    armedReplaceState,
    sameVideoPreserved,
    afterVideoSwitch,
    hasClearBtnWithoutFilters,
}));
"""
    )

    out = _run_node(node_code)
    assert out["clearBtnLabel"] == "Limpar filtros"
    assert out["afterClearFilters"] == {
        "searchVal": "",
        "speakerVal": "",
        "overlapChecked": False,
        "renderedRows": 2,
    }
    assert out["armedReplaceState"] == {
        "replaceHidden": False,
        "ariaPressed": "true",
        "ariaExpanded": "true",
        "placeholder": "Localizar na legenda",
        "hasPreviewRegex": True,
    }
    assert out["sameVideoPreserved"] == {
        "searchVal": "alpha",
        "replaceVal": "omega",
        "replaceHidden": False,
    }
    assert out["afterVideoSwitch"] == {
        "searchVal": "",
        "placeholder": "Digite uma palavra ou frase",
        "replaceVal": "",
        "wholeWordChecked": False,
        "caseChecked": False,
        "replaceHidden": True,
        "ariaPressed": "false",
        "ariaExpanded": "false",
        "previewRegexIsNull": True,
        "renderedRows": 2,
    }
    assert out["hasClearBtnWithoutFilters"] is False
