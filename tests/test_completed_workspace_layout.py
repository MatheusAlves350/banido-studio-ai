"""Testes do layout recolhível de configuração e logs em vídeos concluídos."""

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "app" / "static"
STATIC_JS = STATIC / "js"


def test_html_preserva_ids_e_tem_barra_de_resumo_e_console_recolhido():
    html = (STATIC / "index.html").read_text(encoding="utf-8")

    for required_id in (
        "step-setup",
        "setup-summary-bar",
        "setup-summary-meta",
        "setup-form-body",
        "btn-summary-reanalyze-ai",
        "btn-toggle-setup",
        "btn-summary-view-log",
        "btn-reanalyze-ai",
        "btn-reset-process",
        "btn-remove-audio-backup",
        "console-card",
        "console-output",
        "console-job-badge",
        "btn-toggle-console-body",
        "btn-show-log-from-err",
        "results-container",
        "history-modal",
        "history-log-viewer",
    ):
        assert f'id="{required_id}"' in html, f"ID ausente em index.html: {required_id}"

    assert (
        'id="btn-toggle-setup" class="btn-secondary btn-sm" aria-expanded="false" aria-controls="setup-form-body">Reconfigurar</button>'
        in html
    )
    assert (
        'id="btn-toggle-console-body" class="btn-secondary btn-sm" aria-expanded="false" aria-controls="console-output">Mostrar log</button>'
        in html
    )
    assert 'id="console-output" style="display: none;"' in html


def test_css_suporta_barra_recolhida_e_quebra_responsiva():
    css = (STATIC / "style.css").read_text(encoding="utf-8")
    assert ".action-bar.is-collapsed" in css
    assert ".setup-summary-bar" in css
    assert ".setup-summary-actions" in css
    assert ".console-card.is-collapsed" in css


def test_fluxo_completo_recolhimento_logs_sob_demanda_e_estados_no_node():
    utils_js = (STATIC_JS / "utils.js").read_text(encoding="utf-8")
    api_js = (STATIC_JS / "api.js").read_text(encoding="utf-8")
    videos_js = (STATIC_JS / "videos.js").read_text(encoding="utf-8")
    events_js = (STATIC_JS / "events.js").read_text(encoding="utf-8")
    guide_js = (STATIC / "guide.js").read_text(encoding="utf-8")

    node_script = (
        r"""
function createClassList() {
    const set = new Set();
    return {
        add(...names) { names.forEach(n => set.add(n)); },
        remove(...names) { names.forEach(n => set.delete(n)); },
        contains(n) { return set.has(n); },
        toggle(n, force) {
            if (force === undefined) {
                if (set.has(n)) { set.delete(n); return false; }
                set.add(n); return true;
            }
            if (force) set.add(n); else set.delete(n);
            return Boolean(force);
        },
        toArray() { return Array.from(set); }
    };
}

function makeEl(id, tag = "div") {
    const attrs = {};
    const listeners = {};
    const el = {
        id,
        tagName: tag.toUpperCase(),
        style: {},
        dataset: {},
        classList: createClassList(),
        children: [],
        parentNode: null,
        value: "",
        checked: true,
        disabled: false,
        hidden: false,
        textContent: "",
        innerText: "",
        _innerHTML: "",
        scrollTop: 0,
        scrollHeight: 120,
        focused: false,
        scrolled: false,
        get innerHTML() { return this._innerHTML; },
        set innerHTML(v) { this._innerHTML = String(v); },
        get nextSibling() {
            if (!this.parentNode) return null;
            const idx = this.parentNode.children.indexOf(this);
            return idx >= 0 && idx + 1 < this.parentNode.children.length ? this.parentNode.children[idx + 1] : null;
        },
        get firstElementChild() { return this.children[0] || null; },
        appendChild(child) {
            if (child.parentNode) {
                const idx = child.parentNode.children.indexOf(child);
                if (idx >= 0) child.parentNode.children.splice(idx, 1);
            }
            child.parentNode = this;
            this.children.push(child);
            return child;
        },
        insertBefore(node, ref) {
            if (node.parentNode) {
                const oldIdx = node.parentNode.children.indexOf(node);
                if (oldIdx >= 0) node.parentNode.children.splice(oldIdx, 1);
            }
            node.parentNode = this;
            if (!ref) {
                this.children.push(node);
                return node;
            }
            const idx = this.children.indexOf(ref);
            if (idx === -1) this.children.push(node);
            else this.children.splice(idx, 0, node);
            return node;
        },
        replaceChildren(...nodes) {
            this.children = [];
            nodes.forEach(n => this.appendChild(n));
        },
        setAttribute(k, v) { attrs[k] = String(v); },
        getAttribute(k) { return Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null; },
        hasAttribute(k) { return Object.prototype.hasOwnProperty.call(attrs, k); },
        removeAttribute(k) { delete attrs[k]; },
        addEventListener(ev, fn) { (listeners[ev] ||= []).push(fn); },
        dispatchEvent(ev) {
            const list = listeners[ev.type] || [];
            list.forEach(fn => fn({ ...ev, currentTarget: this, target: this }));
        },
        click() { this.dispatchEvent({ type: "click" }); },
        focus() { this.focused = true; },
        scrollIntoView() { this.scrolled = true; },
        querySelector() { return null; },
        querySelectorAll(sel) {
            if (sel === ".flow-step") return flowStepButtons;
            return [];
        },
        closest() { return null; },
    };
    return el;
}

const byId = new Map();
function reg(id, tag = "div") {
    const el = makeEl(id, tag);
    byId.set(id, el);
    return el;
}

const workspace = reg("video-workspace");
const flowSteps = reg("flow-steps", "nav");
const step1Btn = makeEl("flow-1", "button");
step1Btn.dataset.step = "1";
step1Btn.dataset.target = "step-setup";
const step2Btn = makeEl("flow-2", "button");
step2Btn.dataset.step = "2";
step2Btn.dataset.target = "step-setup";
const flowStepButtons = [step1Btn, step2Btn];
flowSteps.appendChild(step1Btn);
flowSteps.appendChild(step2Btn);

const stepSetup = reg("step-setup", "section");
const setupSummaryBar = reg("setup-summary-bar");
const setupSummaryMeta = reg("setup-summary-meta", "span");
const setupFormBody = reg("setup-form-body");
const btnSummaryReanalyze = reg("btn-summary-reanalyze-ai", "button");
const btnToggleSetup = reg("btn-toggle-setup", "button");
btnToggleSetup.setAttribute("aria-expanded", "false");
const btnSummaryViewLog = reg("btn-summary-view-log", "button");
const customGameInput = reg("custom-game-input", "input");
const sessionCtxInput = reg("session-context-input", "input");

const errorContainer = reg("error-container");
const progressContainer = reg("progress-container");
const consoleCard = reg("console-card", "section");
consoleCard.classList.add("is-collapsed");
const consoleOut = reg("console-output", "pre");
consoleOut.style.display = "none";
const consoleJobBadge = reg("console-job-badge", "span");
const btnToggleConsole = reg("btn-toggle-console-body", "button");
btnToggleConsole.setAttribute("aria-expanded", "false");
const resultsContainer = reg("results-container");

workspace.appendChild(flowSteps);
workspace.appendChild(stepSetup);
workspace.appendChild(errorContainer);
workspace.appendChild(progressContainer);
workspace.appendChild(consoleCard);
workspace.appendChild(resultsContainer);

for (const id of [
    "empty-state", "active-video-header", "normalize-on-process-hint",
    "btn-start-process", "btn-normalize-audio", "btn-remove-audio-backup",
    "btn-reanalyze-ai", "btn-reset-process", "progress-msg", "progress-pct",
    "progress-bar", "progress-meta", "btn-resume-paused", "error-title",
    "error-msg", "error-todo", "error-tech", "error-tech-text",
    "chk-autoscroll", "btn-copy-log", "btn-show-log-from-err",
    "btn-refresh", "video-search", "btn-save-game-context", "game-save-status",
    "btn-toggle-transcript", "transcript-explorer-body", "transcript-search-input",
    "transcript-speaker-filter", "select-engine", "btn-normalize-batch",
    "btn-retry-ai-only", "btn-retry-process", "btn-apply-rename",
    "btn-embed-chapters", "btn-copy-claude-prompt", "btn-import-claude-response",
    "history-modal", "btn-open-history", "btn-topbar-history", "btn-refresh-history",
    "btn-close-history", "btn-copy-history-log", "history-log-viewer",
    "btn-open-settings", "btn-close-settings", "btn-save-settings",
    "btn-test-google-key", "btn-test-nvidia-key", "btn-copy-yt-tags", "btn-copy-yt-desc",
    "video-list", "app-layout", "btn-toggle-sidebar",
]) {
    if (!byId.has(id)) reg(id);
}

const docListeners = {};
global.document = {
    getElementById: (id) => byId.get(id) || null,
    querySelector: (sel) => (sel === ".tabs" ? reg("tabs-mock") : null),
    querySelectorAll: () => [],
    createElement: (tag) => makeEl("", tag),
    createDocumentFragment: () => ({ appendChild() {} }),
    addEventListener: (ev, fn) => { (docListeners[ev] ||= []).push(fn); },
};
global.window = { matchMedia: () => ({ matches: true }) };
global.localStorage = { getItem: () => null, setItem: () => {} };
global.HTMLElement = function HTMLElement() {};
global.MutationObserver = class { observe() {} };

let allVideos = [
    { id: 10, filename: "2026-12-14 20-00-00.mkv", status: "completed", size_gb: 4.8, audio_normalized: 1, game_name: "Valorant", session_context: "Kaio e Rafa" },
    { id: 11, filename: "2026-12-15 20-00-00.mkv", status: "completed", size_gb: 3.2, audio_normalized: 0, game_name: "Overwatch 2", session_context: "" },
    { id: 12, filename: "2026-12-16 20-00-00.mkv", status: "processing", size_gb: 2.1, audio_normalized: 0, game_name: "CS2" },
    { id: 13, filename: "2026-12-17 20-00-00.mkv", status: "error", size_gb: 2.5, audio_normalized: 0, game_name: "CS2" },
];
let activeVideoId = null;
let pollInterval = null;
let lastRawLogText = "";
let studioConfig = { obs_dir: "./obs" };
let gameHistory = [];
let reanalyzeCalls = 0;

function revokeAllPreviewUrls() {}
function pollServerStatus() {}
function loadGameHistory() {}
function renderCompletedVideo() {}
function setupBatchCutBar() {}
function startProcessing() {}
function normalizeVideoAudio() {}
function toggleBatchAudioNormalize() {}
function reanalyzeAiOnly() { reanalyzeCalls++; }
function resetProcessing() {}
function applyRename() {}
function embedChaptersIntoMkv() {}
function copyClaudePrompt() {}
function importClaudeResponse() {}
function openHistoryModal() {}
function saveSettings() {}
function scheduleTranscriptSearchRender() {}
function renderTranscriptResults() {}
function testGoogleApiKey() {}
function testNvidiaApiKey() {}
function removeVideoAudioBackup() {}
function resumePausedProcessing() {}
function rebuildVoiceBank() {}
function openVoiceCleanupModal() {}
function closeVoiceCleanupModal() {}
function refreshVoiceCleanupPreview() {}
function executeFriendVoiceCleanup() {}
function clearSavedApiKey() {}
function previewManualCut() {}
function exportManualCut() {}
function loadHistoryList() {}
function closeDialog() {}
function copyWithFeedback() {}
function updateActiveModelDropdown() {}
"""
        + api_js
        + "\n"
        + utils_js
        + "\n"
        + videos_js
        + "\n"
        + events_js
        + "\n"
        + guide_js
        + r"""
let colorizeCalls = 0;
const origColorize = colorizeLogHtml;
colorizeLogHtml = function wrappedColorize(txt) {
    colorizeCalls++;
    return origColorize(txt);
};
renderCompletedVideo = function stubRenderCompleted() {};

const fetchCalls = [];
const videoPayloads = {
    10: {
        id: 10, filename: "2026-12-14 20-00-00.mkv", status: "completed", size_gb: 4.8,
        audio_normalized: 1, game_name: "Valorant", session_context: "Kaio e Rafa",
        latest_job: { id: 14, status: "completed", elapsed_sec: 252, model: "gemini-2.5-flash", engine: "gemini" },
        data: { main_game: "Valorant" }
    },
    11: {
        id: 11, filename: "2026-12-15 20-00-00.mkv", status: "completed", size_gb: 3.2,
        audio_normalized: 0, game_name: "Overwatch 2", session_context: "",
        latest_job: { id: 15, status: "completed", elapsed_sec: 95, model: "gemini-2.5-flash", engine: "gemini" },
        data: { main_game: "Overwatch 2" }
    },
    12: {
        id: 12, filename: "2026-12-16 20-00-00.mkv", status: "processing", size_gb: 2.1,
        audio_normalized: 0, game_name: "CS2", progress_pct: 0.5, progress_msg: "Transcrevendo...",
        latest_job: { id: 16, status: "running", pid: 4321, elapsed_sec: 30, model: "gemini-2.5-flash", engine: "gemini" }
    },
    13: {
        id: 13, filename: "2026-12-17 20-00-00.mkv", status: "error", size_gb: 2.5,
        audio_normalized: 0, game_name: "CS2", progress_msg: "Falha de teste",
        latest_job: { id: 17, status: "error", elapsed_sec: 12, model: "gemini-2.5-flash", engine: "gemini" }
    }
};

global.fetch = async (url) => {
    fetchCalls.push(url);
    const vMatch = url.match(/^\/api\/video\/(\d+)/);
    if (vMatch) {
        return { ok: true, json: async () => ({ ...videoPayloads[Number(vMatch[1])] }) };
    }
    const lMatch = url.match(/^\/api\/logs\/video\/(\d+)/);
    if (lMatch) {
        const vid = Number(lMatch[1]);
        const job = videoPayloads[vid].latest_job;
        return {
            ok: true,
            json: async () => ({
                has_job: Boolean(job),
                job,
                log_text: `✅ Concluído log do vídeo ${vid}\n⚠️ Linha 2`
            })
        };
    }
    return { ok: true, json: async () => ({}) };
};

setupEventListeners();
(docListeners["DOMContentLoaded"] || []).forEach(fn => fn());

(async () => {
    // 1. Abrir vídeo concluído #10
    await selectVideo(10);
    const wsOrderCompleted = workspace.children.map(c => c.id);
    const afterCompleted10 = {
        setupCollapsed: stepSetup.classList.contains("is-collapsed"),
        formDisplay: setupFormBody.style.display,
        summaryDisplay: setupSummaryBar.style.display,
        summaryMeta: setupSummaryMeta.textContent,
        toggleSetupAria: btnToggleSetup.getAttribute("aria-expanded"),
        consoleAfterResults: wsOrderCompleted.indexOf("console-card") > wsOrderCompleted.indexOf("results-container"),
        consoleDisplay: consoleCard.style.display,
        consoleOutDisplay: consoleOut.style.display,
        consoleToggleAria: btnToggleConsole.getAttribute("aria-expanded"),
        consoleBadge: consoleJobBadge.innerText,
        colorizeCallsBeforeExpand: colorizeCalls,
        logTail250Fetched: fetchCalls.some(u => u.includes("/api/logs/video/10?tail=250")),
    };

    // 2. Clicar em Gerar títulos de novo na barra de resumo
    btnSummaryReanalyze.click();

    // 3. Clicar em Reconfigurar expande em linha
    btnToggleSetup.click();
    const afterReconfigClick = {
        setupCollapsed: stepSetup.classList.contains("is-collapsed"),
        formDisplay: setupFormBody.style.display,
        toggleSetupAria: btnToggleSetup.getAttribute("aria-expanded"),
    };
    // Recolher novamente e testar passo 1 de #flow-steps
    btnToggleSetup.click();
    customGameInput.focused = false;
    step1Btn.click();
    const afterStep1Click = {
        setupCollapsed: stepSetup.classList.contains("is-collapsed"),
        formDisplay: setupFormBody.style.display,
        gameInputFocused: customGameInput.focused,
    };

    // 4. Clicar em Ver log técnico carrega 250 linhas coloridas e expande console
    await openTechnicalLog();
    const afterViewLog = {
        consoleOutDisplay: consoleOut.style.display,
        consoleToggleAria: btnToggleConsole.getAttribute("aria-expanded"),
        colorizeCallsAfterExpand: colorizeCalls,
        logTail250Fetched: fetchCalls.some(u => u.includes("/api/logs/video/10?tail=250")),
        consoleScrolled: consoleCard.scrolled,
        consoleHtmlHasSpan: consoleOut.innerHTML.includes("log-line-ok"),
    };

    // 5. Trocar para outro vídeo concluído (#11) redefine setup e console para recolhidos
    await selectVideo(11);
    const afterSwitchTo11 = {
        setupCollapsed: stepSetup.classList.contains("is-collapsed"),
        formDisplay: setupFormBody.style.display,
        summaryMeta: setupSummaryMeta.textContent,
        consoleOutDisplay: consoleOut.style.display,
        consoleToggleAria: btnToggleConsole.getAttribute("aria-expanded"),
        consoleBadge: consoleJobBadge.innerText,
        log11Tail250Fetched: fetchCalls.some(u => u.includes("/api/logs/video/11?tail=250")),
    };

    // 6. Abrir vídeo em processing (#12) mantém setup expandido e console expandido acima dos resultados
    await selectVideo(12);
    if (pollInterval) { clearInterval(pollInterval); pollInterval = null; }
    const wsOrderProcessing = workspace.children.map(c => c.id);
    const afterProcessing = {
        setupCollapsed: stepSetup.classList.contains("is-collapsed"),
        summaryDisplay: setupSummaryBar.style.display,
        formDisplay: setupFormBody.style.display,
        consoleBeforeResults: wsOrderProcessing.indexOf("console-card") < wsOrderProcessing.indexOf("results-container"),
        consoleOutDisplay: consoleOut.style.display,
        consoleToggleAria: btnToggleConsole.getAttribute("aria-expanded"),
        log12Tail250Fetched: fetchCalls.some(u => u.includes("/api/logs/video/12?tail=250")),
    };

    // 7. Abrir vídeo em error (#13) mantém setup expandido, console expandido acima dos resultados e btn-show-log-from-err funcional
    await selectVideo(13);
    const wsOrderError = workspace.children.map(c => c.id);
    setConsoleExpanded(false);
    consoleCard.scrolled = false;
    byId.get("btn-show-log-from-err").click();
    const afterError = {
        setupCollapsed: stepSetup.classList.contains("is-collapsed"),
        consoleBeforeResults: wsOrderError.indexOf("console-card") < wsOrderError.indexOf("results-container"),
        consoleOutDisplay: consoleOut.style.display,
        consoleToggleAria: btnToggleConsole.getAttribute("aria-expanded"),
        consoleScrolledFromErr: consoleCard.scrolled,
    };

    console.log(JSON.stringify({
        reanalyzeCalls,
        afterCompleted10,
        afterReconfigClick,
        afterStep1Click,
        afterViewLog,
        afterSwitchTo11,
        afterProcessing,
        afterError,
    }));
})();
"""
    )

    proc = subprocess.run(
        ["node"],
        input=node_script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0, f"Node falhou:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    res = json.loads(proc.stdout.strip().splitlines()[-1])

    assert res["reanalyzeCalls"] == 1

    c10 = res["afterCompleted10"]
    assert c10["setupCollapsed"] is True
    assert c10["formDisplay"] == "none"
    assert c10["summaryDisplay"] == ""
    assert "Jogo: Valorant" in c10["summaryMeta"]
    assert "Contexto: Kaio e Rafa" in c10["summaryMeta"]
    assert "Volume ajustado" in c10["summaryMeta"]
    assert c10["toggleSetupAria"] == "false"
    assert c10["consoleAfterResults"] is True
    assert c10["consoleDisplay"] == "block"
    assert c10["consoleOutDisplay"] == "none"
    assert c10["consoleToggleAria"] == "false"
    assert "Processamento #14: Concluído" in c10["consoleBadge"]
    assert c10["colorizeCallsBeforeExpand"] == 0
    assert c10["logTail250Fetched"] is False

    rec = res["afterReconfigClick"]
    assert rec["setupCollapsed"] is False
    assert rec["formDisplay"] == ""
    assert rec["toggleSetupAria"] == "true"

    s1 = res["afterStep1Click"]
    assert s1["setupCollapsed"] is False
    assert s1["formDisplay"] == ""
    assert s1["gameInputFocused"] is True

    vl = res["afterViewLog"]
    assert vl["consoleOutDisplay"] == "block"
    assert vl["consoleToggleAria"] == "true"
    assert vl["colorizeCallsAfterExpand"] == 1
    assert vl["logTail250Fetched"] is True
    assert vl["consoleScrolled"] is True
    assert vl["consoleHtmlHasSpan"] is True

    c11 = res["afterSwitchTo11"]
    assert c11["setupCollapsed"] is True
    assert c11["formDisplay"] == "none"
    assert "Jogo: Overwatch 2" in c11["summaryMeta"]
    assert "Volume original" in c11["summaryMeta"]
    assert c11["consoleOutDisplay"] == "none"
    assert c11["consoleToggleAria"] == "false"
    assert "Processamento #15: Concluído" in c11["consoleBadge"]
    assert c11["log11Tail250Fetched"] is False

    p12 = res["afterProcessing"]
    assert p12["setupCollapsed"] is False
    assert p12["summaryDisplay"] == "none"
    assert p12["formDisplay"] == ""
    assert p12["consoleBeforeResults"] is True
    assert p12["consoleOutDisplay"] == "block"
    assert p12["consoleToggleAria"] == "true"
    assert p12["log12Tail250Fetched"] is True

    e13 = res["afterError"]
    assert e13["setupCollapsed"] is False
    assert e13["consoleBeforeResults"] is True
    assert e13["consoleOutDisplay"] == "block"
    assert e13["consoleToggleAria"] == "true"
    assert e13["consoleScrolledFromErr"] is True
