"""Garante que a interface continua carregando os scripts na ordem certa (issue #14, etapa 4).

O antigo app.js foi dividido em app/static/js/*.js. Sao scripts classicos (sem
`type="module"`), que compartilham o mesmo escopo global, como antes.
"""

import json
import re
import subprocess
from html.parser import HTMLParser
from pathlib import Path

ESTATICOS = Path(__file__).resolve().parent.parent / "app" / "static"
ORDEM = [
    "api",
    "state",
    "utils",
    "events",
    "status",
    "videos",
    "transcript_checks",
    "transcript",
    "transcript_edit",
    "speakers",
    "highlights",
    "processing",
    "history",
    "settings",
    "glossary",
    "cut_batch",
    "clip_preview",
    "tokens",
    "validation",
    "titles",
    "mosaics",
    "thumbnails",
]


def _todos_scripts_do_html():
    html = (ESTATICOS / "index.html").read_text(encoding="utf-8")
    return re.findall(r'<script src="/static/([^"?]+)', html)


def _scripts_do_html():
    # theme.js fica no <head> de propósito, para aplicar o tema antes de a tela aparecer.
    return [s for s in _todos_scripts_do_html() if s != "theme.js"]


def test_scripts_da_interface_na_ordem():
    todos = _todos_scripts_do_html()
    assert todos[0] == "theme.js"
    scripts = _scripts_do_html()
    esperado = [f"js/{n}.js" for n in ORDEM]
    assert scripts[: len(esperado)] == esperado
    raiz_em_disco = sorted(p.name for p in ESTATICOS.glob("*.js"))
    assert "theme.js" in raiz_em_disco
    for outro in raiz_em_disco:
        if outro == "theme.js":
            continue
        assert outro in scripts, f"Script raiz ausente no index.html: {outro}"
        assert scripts.index(outro) > scripts.index("js/thumbnails.js"), outro


def test_todos_os_scripts_existem_e_nao_sao_modulos():
    html = (ESTATICOS / "index.html").read_text(encoding="utf-8")
    assert 'type="module"' not in html
    todos = _todos_scripts_do_html()
    assert len(todos) == len(set(todos)), "Script carregado mais de uma vez no index.html"
    for s in todos:
        assert (ESTATICOS / s).is_file(), s
    js_em_disco = sorted(f"js/{p.name}" for p in (ESTATICOS / "js").glob("*.js"))
    for s in js_em_disco:
        assert s in todos, f"Script em js/ ausente no index.html: {s}"
    assert not (ESTATICOS / "app.js").exists()


def test_nenhuma_funcao_global_duplicada_entre_os_arquivos():
    vistos = {}
    for n in ORDEM:
        texto = (ESTATICOS / "js" / f"{n}.js").read_text(encoding="utf-8")
        for nome in re.findall(r"^(?:async )?function (\w+)", texto, flags=re.M):
            assert nome not in vistos, f"{nome} em {n}.js e {vistos[nome]}.js"
            vistos[nome] = n


class _HelpPopoverParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.help_buttons: list[dict[str, str | None]] = []
        self.help_popover_ids: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        classes = set((attr_map.get("class") or "").split())
        if tag == "button" and "help" in classes and "popovertarget" in attr_map:
            self.help_buttons.append(attr_map)
        if "help-popover" in classes and attr_map.get("id"):
            self.help_popover_ids.add(attr_map["id"])


def test_botoes_de_ajuda_usam_popovertargetaction_toggle():
    html = (ESTATICOS / "index.html").read_text(encoding="utf-8")
    parser = _HelpPopoverParser()
    parser.feed(html)

    assert len(parser.help_buttons) >= 7, (
        f"Esperados ao menos 7 botões .help[popovertarget], encontrados {len(parser.help_buttons)}"
    )
    for btn in parser.help_buttons:
        alvo = btn.get("popovertarget")
        acao = btn.get("popovertargetaction")
        assert acao != "show", f"Botão de ajuda '{alvo}' não deve usar popovertargetaction='show'"
        assert acao == "toggle", f"Botão de ajuda '{alvo}' deve usar popovertargetaction='toggle', encontrado {acao!r}"
        assert btn.get("aria-expanded") == "false", f"Botão de ajuda '{alvo}' deve iniciar com aria-expanded='false'"
        assert alvo in parser.help_popover_ids, f"Botão de ajuda aponta para popover inexistente: {alvo!r}"


def test_scripts_raiz_nao_redefinem_helpers_compartilhados():
    helpers = ("api", "esc", "feedback", "waitForServerAndReload")
    padrao = re.compile(
        r"^\s*(?:(?:async\s+)?function\s+|(?:const|let|var)\s+)(" + "|".join(helpers) + r")\b",
        flags=re.M,
    )
    duplicados = []
    for arquivo in sorted(ESTATICOS.glob("*.js")):
        texto = arquivo.read_text(encoding="utf-8")
        for match in padrao.finditer(texto):
            linha = texto.count("\n", 0, match.start()) + 1
            duplicados.append(f"{arquivo.name}:{linha} redefine {match.group(1)}")
    assert not duplicados, "Helpers compartilhados redefinidos em app/static/*.js:\n" + "\n".join(duplicados)


def test_guide_expoe_select_result_tab_sem_global_duplicada():
    guide_js = (ESTATICOS / "guide.js").read_text(encoding="utf-8")
    assert "window.selectResultTab = selectTab;" in guide_js
    assert not re.search(r"^function\s+selectTab\b", guide_js, flags=re.M)


def test_transcript_timestamp_toast_e_transferencia_para_aba():
    utils_js = (ESTATICOS / "js" / "utils.js").read_text(encoding="utf-8")
    transcript_js = (ESTATICOS / "js" / "transcript.js").read_text(encoding="utf-8")
    guide_js = (ESTATICOS / "guide.js").read_text(encoding="utf-8")

    harness = r"""
const timers = [];
const clearedTimers = [];
let nextTimerId = 1;
global.setTimeout = (fn, ms) => {
    const id = nextTimerId++;
    timers.push({ id, fn, ms });
    return id;
};
global.clearTimeout = (id) => {
    if (id !== undefined && id !== null) clearedTimers.push(id);
};
global.requestAnimationFrame = (fn) => fn();
global.CustomEvent = class CustomEvent {
    constructor(type, init = {}) {
        this.type = type;
        this.bubbles = Boolean(init.bubbles);
        this.detail = init.detail;
    }
};
global.HTMLElement = class HTMLElement {};
global.CSS = { supports: () => false, escape: (s) => String(s) };
global.MutationObserver = class MutationObserver { observe() {} disconnect() {} };
global.fetch = async () => ({ ok: true, json: async () => ({ items: [], errors: 0 }) });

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

const byId = new Map();

class MockElement {
    constructor(tag, id = "") {
        this.tagName = String(tag || "div").toUpperCase();
        this._id = "";
        this._className = "";
        this._classes = new Set();
        this.textContent = "";
        this.innerHTML = "";
        this.value = "";
        this.checked = false;
        this.disabled = false;
        this.hidden = false;
        this.type = "";
        this.title = "";
        this.tabIndex = 0;
        this.dataset = {};
        this.style = { setProperty: () => {} };
        this.attributes = {};
        this.children = [];
        this.parentElement = null;
        this.isConnected = false;
        this.listeners = {};
        this.scrollCalls = 0;
        this.focusCalls = 0;
        this.clickCalls = 0;
        this.offsetHeight = 40;
        this.offsetWidth = 120;
        this.offsetParent = {};
        this.classList = {
            add: (...cls) => { cls.forEach(c => this._classes.add(c)); this._syncClassName(); },
            remove: (...cls) => { cls.forEach(c => this._classes.delete(c)); this._syncClassName(); },
            contains: (c) => this._classes.has(c),
        };
        if (id) this.id = id;
    }
    _syncClassName() {
        this._className = Array.from(this._classes).join(" ");
    }
    get id() { return this._id; }
    set id(val) {
        if (this._id && byId.get(this._id) === this) byId.delete(this._id);
        this._id = String(val || "");
        if (this._id && this.isConnected) byId.set(this._id, this);
    }
    get className() { return this._className; }
    set className(val) {
        this._className = String(val || "");
        this._classes = new Set(this._className.split(/\s+/).filter(Boolean));
    }
    _markConnected(flag) {
        this.isConnected = flag;
        if (this._id) {
            if (flag) byId.set(this._id, this);
            else if (byId.get(this._id) === this) byId.delete(this._id);
        }
        for (const c of this.children) c._markConnected(flag);
    }
    appendChild(child) {
        if (child.isFragment) {
            for (const c of child.children) this.appendChild(c);
            return child;
        }
        child.parentElement = this;
        this.children.push(child);
        if (this.isConnected) child._markConnected(true);
        return child;
    }
    replaceChildren(...args) {
        for (const c of this.children) {
            c.parentElement = null;
            c._markConnected(false);
        }
        this.children = [];
        for (const arg of args) {
            if (arg) this.appendChild(arg);
        }
    }
    remove() {
        if (this.parentElement) {
            this.parentElement.children = this.parentElement.children.filter(c => c !== this);
            this.parentElement = null;
        }
        this._markConnected(false);
    }
    addEventListener(type, fn) {
        if (!this.listeners[type]) this.listeners[type] = [];
        this.listeners[type].push(fn);
    }
    removeEventListener(type, fn) {
        if (!this.listeners[type]) return;
        this.listeners[type] = this.listeners[type].filter(f => f !== fn);
    }
    dispatchEvent(ev) {
        for (const fn of this.listeners[ev.type] || []) fn(ev);
        return true;
    }
    click() {
        this.clickCalls++;
        this.dispatchEvent({ type: "click", target: this, preventDefault() {} });
    }
    setAttribute(k, v) {
        this.attributes[k] = String(v);
        if (k === "id") this.id = v;
        if (k === "class") this.className = v;
    }
    getAttribute(k) {
        return Object.hasOwn(this.attributes, k) ? this.attributes[k] : null;
    }
    hasAttribute(k) {
        return Object.hasOwn(this.attributes, k);
    }
    removeAttribute(k) {
        delete this.attributes[k];
    }
    focus() {
        this.focusCalls++;
        document.activeElement = this;
    }
    scrollIntoView() {
        this.scrollCalls++;
    }
    getBoundingClientRect() {
        return { height: 40, width: 200, top: 0, left: 0, bottom: 40, right: 200 };
    }
    matches(sel) {
        if (sel === ".toast-item") return this.classList.contains("toast-item");
        if (sel === ":hover" || sel === ":popover-open") return false;
        return false;
    }
    contains(other) {
        if (!other) return false;
        if (other === this) return true;
        return this.children.some(c => c.contains(other));
    }
    querySelector(sel) {
        return this.querySelectorAll(sel)[0] || null;
    }
    querySelectorAll(sel) {
        const out = [];
        const walk = (node) => {
            for (const c of node.children) {
                if (sel === ".toast-msg" && c.classList.contains("toast-msg")) out.push(c);
                else if (sel === ".toast-action" && c.classList.contains("toast-action")) out.push(c);
                else if (sel === ".toast-close" && c.classList.contains("toast-close")) out.push(c);
                else if (sel === ".transcript-row-text" && c.classList.contains("transcript-row-text")) out.push(c);
                else if (sel === ".transcript-row-actions" && c.classList.contains("transcript-row-actions")) out.push(c);
                else if (sel.includes(".toast-item") && c.classList.contains("toast-item") && c.dataset.closing !== "1") out.push(c);
                walk(c);
            }
        };
        walk(this);
        return out;
    }
}

const body = new MockElement("body");
body.isConnected = true;

function makeConnected(tag, id, cls = "", attrs = {}) {
    const el = new MockElement(tag, id);
    if (cls) el.className = cls;
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    body.appendChild(el);
    return el;
}

const tabBtnTitulo = makeConnected("button", "tab-btn-titulo", "tab-btn", { role: "tab", "aria-controls": "tab-titulo" });
const tabBtnMomentos = makeConnected("button", "tab-btn-momentos", "tab-btn", { role: "tab", "aria-controls": "tab-momentos" });
const tabBtnTranscricao = makeConnected("button", "tab-btn-transcricao", "tab-btn", { role: "tab", "aria-controls": "tab-transcricao" });
const tabTitulo = makeConnected("div", "tab-titulo", "tab-panel", { role: "tabpanel" });
const tabMomentos = makeConnected("div", "tab-momentos", "tab-panel", { role: "tabpanel" });
const tabTranscricao = makeConnected("div", "tab-transcricao", "tab-panel", { role: "tabpanel" });

const startInput = makeConnected("input", "manual-cut-start");
const endInput = makeConnected("input", "manual-cut-end");
const titleInput = makeConnected("input", "manual-cut-title");
const transcriptList = makeConnected("div", "transcript-results-list");
const transcriptCount = makeConnected("span", "transcript-match-count");
const resultsContainer = makeConnected("div", "results-container");

const docListeners = {};
global.document = {
    body,
    activeElement: body,
    getElementById: (id) => byId.get(id) || null,
    createElement: (tag) => new MockElement(tag),
    createDocumentFragment: () => new MockFragment(),
    addEventListener: (type, fn) => {
        if (!docListeners[type]) docListeners[type] = [];
        docListeners[type].push(fn);
    },
    querySelector: (sel) => {
        if (sel === "dialog:modal") return null;
        if (sel === ".toast-region") return body.children.find(c => c.classList.contains("toast-region")) || null;
        return null;
    },
    querySelectorAll: (sel) => {
        if (sel === '.tabs [role="tab"]') return [tabBtnTitulo, tabBtnMomentos, tabBtnTranscricao];
        return [];
    },
};
global.window = {
    innerWidth: 1280,
    innerHeight: 800,
    matchMedia: () => ({ matches: false }),
};
global.activeSegments = [];
global.activeVideoId = "vid-1";
global.getSegmentEdit = () => null;
global.startTranscriptEdit = () => {};
"""

    runner = r"""
for (const fn of docListeners["DOMContentLoaded"] || []) fn();

const hasSelectResultTab = typeof window.selectResultTab === "function";
window.selectResultTab("tab-transcricao");
const momentosHiddenBeforeClick = tabMomentos.hidden;

activeSegments = [
    { start: 750, end: 785, speaker: "Matheus", text: "Olha esse clutch no bomb B!" },
];
renderTranscriptResults();

const row = transcriptList.children[0];
const actions = row.querySelector(".transcript-row-actions");
const btnStart = actions.children.find(b => b.textContent === "Início");
const btnEnd = actions.children.find(b => b.textContent === "Fim");

btnStart.click();
const startAfterClick = {
    startVal: startInput.value,
    endVal: endInput.value,
    titleVal: titleInput.value,
    startScrollCalls: startInput.scrollCalls,
    momentosHidden: tabMomentos.hidden,
    toastId: document.getElementById("transcript-cut-handoff")?.id || null,
    toastClass: document.getElementById("transcript-cut-handoff")?.className || null,
    toastMsg: document.getElementById("transcript-cut-handoff")?.querySelector(".toast-msg")?.textContent || null,
    actionLabel: document.getElementById("transcript-cut-handoff")?.querySelector(".toast-action")?.textContent || null,
    firstTimerId: timers[timers.length - 1]?.id || null,
};

btnEnd.click();
const toastRegion = document.querySelector(".toast-region");
const toastAfterEnd = document.getElementById("transcript-cut-handoff");
const endAfterClick = {
    endVal: endInput.value,
    endScrollCalls: endInput.scrollCalls,
    toastCount: toastRegion ? toastRegion.children.length : 0,
    toastMsg: toastAfterEnd?.querySelector(".toast-msg")?.textContent || null,
    clearedFirstTimer: clearedTimers.includes(startAfterClick.firstTimerId),
    secondTimerId: timers[timers.length - 1]?.id || null,
};

const actBtn = toastAfterEnd.querySelector(".toast-action");
actBtn.click();
const afterAction = {
    momentosHidden: tabMomentos.hidden,
    transcricaoHidden: tabTranscricao.hidden,
    endScrollCalls: endInput.scrollCalls,
    endFocusCalls: endInput.focusCalls,
    activeId: document.activeElement?.id || null,
    toastStillPresent: Boolean(document.getElementById("transcript-cut-handoff")),
};

// Fallback quando window.selectResultTab não está disponível
window.selectResultTab("tab-transcricao");
delete window.selectResultTab;
const prevBtnMomentosClicks = tabBtnMomentos.clickCalls;
btnStart.click();
const fallbackToast = document.getElementById("transcript-cut-handoff");
fallbackToast.querySelector(".toast-action").click();
const afterFallback = {
    btnMomentosClickDelta: tabBtnMomentos.clickCalls - prevBtnMomentosClicks,
    momentosHidden: tabMomentos.hidden,
    startScrollCalls: startInput.scrollCalls,
    startFocusCalls: startInput.focusCalls,
    activeId: document.activeElement?.id || null,
    toastStillPresent: Boolean(document.getElementById("transcript-cut-handoff")),
};

console.log(JSON.stringify({
    hasSelectResultTab,
    momentosHiddenBeforeClick,
    startAfterClick,
    endAfterClick,
    afterAction,
    afterFallback,
}));
"""

    res = subprocess.run(
        ["node"],
        input="\n".join([harness, utils_js, transcript_js, guide_js, runner]),
        encoding="utf-8",
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"Node falhou (exit {res.returncode}):\n{res.stderr}"
    data = json.loads(res.stdout)

    assert data["hasSelectResultTab"] is True
    assert data["momentosHiddenBeforeClick"] == "until-found"

    start = data["startAfterClick"]
    assert start["startVal"] == "00:12:28"
    assert start["endVal"] == "00:13:15"
    assert start["titleVal"] == "Olha esse clutch no bomb B!"
    assert start["startScrollCalls"] == 0
    assert start["momentosHidden"] == "until-found"
    assert start["toastId"] == "transcript-cut-handoff"
    assert start["toastClass"] == "toast-item is-ok"
    assert start["toastMsg"] == "Início do corte manual definido em 00:12:28"
    assert start["actionLabel"] == "Ir para Corte manual"
    assert start["firstTimerId"] is not None

    end = data["endAfterClick"]
    assert end["endVal"] == "00:13:07"
    assert end["endScrollCalls"] == 0
    assert end["toastCount"] == 1
    assert end["toastMsg"] == "Fim do corte manual definido em 00:13:07"
    assert end["clearedFirstTimer"] is True
    assert end["secondTimerId"] > start["firstTimerId"]

    action = data["afterAction"]
    assert action["momentosHidden"] is False
    assert action["transcricaoHidden"] == "until-found"
    assert action["endScrollCalls"] == 1
    assert action["endFocusCalls"] == 1
    assert action["activeId"] == "manual-cut-end"
    assert action["toastStillPresent"] is False

    fallback = data["afterFallback"]
    assert fallback["btnMomentosClickDelta"] == 1
    assert fallback["momentosHidden"] is False
    assert fallback["startScrollCalls"] == 1
    assert fallback["startFocusCalls"] == 1
    assert fallback["activeId"] == "manual-cut-start"
    assert fallback["toastStillPresent"] is False


def test_modulos_frontend_usam_helpers_centralizados_de_blob_e_download():
    modulos = [
        "js/transcript.js",
        "js/highlights.js",
        "js/speakers.js",
        "diagnostics.js",
        "backup.js",
    ]
    proibidos = [
        (r"\.blob\s*\(", "chamada direta a .blob()"),
        (r"URL\.createObjectURL\s*\(", "chamada direta a URL.createObjectURL()"),
        (r"URL\.revokeObjectURL\s*\(", "chamada direta a URL.revokeObjectURL()"),
        (r'document\.createElement\(\s*["\']a["\']\s*\)', "criação manual de âncora <a>"),
        (r"\bfunction\s+_parseDownloadFilename\b", "cópia local de _parseDownloadFilename"),
    ]
    ocorrencias = []
    for rel in modulos:
        texto = (ESTATICOS / rel).read_text(encoding="utf-8")
        for padrao, descricao in proibidos:
            for match in re.finditer(padrao, texto):
                linha = texto.count("\n", 0, match.start()) + 1
                ocorrencias.append(f"{rel}:{linha} contém {descricao}")
    assert not ocorrencias, "Duplicação de Blob/download encontrada:\n" + "\n".join(ocorrencias)


def test_blob_e_download_helpers_centralizados_em_node():
    api_js = (ESTATICOS / "js" / "api.js").read_text(encoding="utf-8")
    state_js = (ESTATICOS / "js" / "state.js").read_text(encoding="utf-8")
    utils_js = (ESTATICOS / "js" / "utils.js").read_text(encoding="utf-8")
    transcript_js = (ESTATICOS / "js" / "transcript.js").read_text(encoding="utf-8")
    speakers_js = (ESTATICOS / "js" / "speakers.js").read_text(encoding="utf-8")
    diagnostics_js = (ESTATICOS / "diagnostics.js").read_text(encoding="utf-8")

    harness = r"""
const scheduledTimers = [];
let nextTimerId = 1;
global.setTimeout = (fn, ms) => {
    const id = nextTimerId++;
    scheduledTimers.push({ id, fn, ms });
    return id;
};
global.clearTimeout = () => {};
global.setInterval = () => 1;
global.clearInterval = () => {};

const createdUrls = [];
const revokedUrls = [];
let nextBlobUrlId = 1;
global.URL = {
    createObjectURL: (blob) => {
        const u = `blob:mock-${nextBlobUrlId++}`;
        createdUrls.push({ url: u, blob });
        return u;
    },
    revokeObjectURL: (url) => {
        revokedUrls.push(url);
    },
};

class MockBlob {
    constructor(parts = [], opts = {}) {
        this.parts = parts;
        this.type = opts.type || "";
    }
}
global.Blob = MockBlob;
global.Headers = class MockHeaders {
    constructor(init = {}) {
        this._map = new Map();
        for (const [k, v] of Object.entries(init || {})) {
            this._map.set(k.toLowerCase(), String(v));
        }
    }
    has(k) { return this._map.has(String(k).toLowerCase()); }
    set(k, v) { this._map.set(String(k).toLowerCase(), String(v)); }
    get(k) { return this._map.get(String(k).toLowerCase()) ?? null; }
    forEach(cb) { this._map.forEach((v, k) => cb(v, k)); }
};
global.Audio = class MockAudio {
    constructor() {
        this.src = "";
        this.paused = true;
        this.currentTime = 0;
        this.onended = null;
    }
    pause() { this.paused = true; }
    async play() { this.paused = false; }
};

const byId = new Map();
const createdAnchors = [];

class MockEl {
    constructor(tag, id = "") {
        this.tagName = String(tag || "div").toUpperCase();
        this.id = id;
        this.className = "";
        this._classes = new Set();
        this.textContent = "";
        this.innerHTML = "";
        this.value = "";
        this.href = "";
        this.download = "";
        this.disabled = false;
        this.hidden = false;
        this.checked = false;
        this.src = "";
        this.currentTime = 0;
        this.paused = true;
        this.style = {};
        this.dataset = {};
        this.attributes = {};
        this.children = [];
        this.parentElement = null;
        this.listeners = {};
        this.clicked = 0;
        this.removed = false;
        this.classList = {
            add: (...cls) => { cls.forEach(c => this._classes.add(c)); this.className = Array.from(this._classes).join(" "); },
            remove: (...cls) => { cls.forEach(c => this._classes.delete(c)); this.className = Array.from(this._classes).join(" "); },
            contains: (c) => this._classes.has(c),
            toggle: (c, force) => {
                const on = force === undefined ? !this._classes.has(c) : Boolean(force);
                if (on) this._classes.add(c); else this._classes.delete(c);
                this.className = Array.from(this._classes).join(" ");
            },
        };
        if (id) byId.set(id, this);
    }
    appendChild(child) {
        child.parentElement = this;
        this.children.push(child);
        if (child.id) byId.set(child.id, child);
        return child;
    }
    remove() {
        this.removed = true;
        if (this.parentElement) {
            this.parentElement.children = this.parentElement.children.filter(c => c !== this);
            this.parentElement = null;
        }
    }
    addEventListener(type, fn) {
        if (!this.listeners[type]) this.listeners[type] = [];
        this.listeners[type].push(fn);
    }
    async click() {
        this.clicked++;
        for (const fn of this.listeners["click"] || []) {
            await fn({ type: "click", target: this, preventDefault() {} });
        }
    }
    setAttribute(k, v) { this.attributes[k] = String(v); }
    getAttribute(k) { return Object.hasOwn(this.attributes, k) ? this.attributes[k] : null; }
    pause() { this.paused = true; }
    async play() { this.paused = false; }
}

const body = new MockEl("body");
const docListeners = {};
let diagModalCreated = false;
const preboundDiagIds = [
    "diag-close",
    "diag-strip-transcripts",
    "diag-redact-filenames",
    "diag-copy-btn",
    "diag-download-btn",
    "diag-zip-btn",
    "diag-github-btn",
    "diag-report-text",
    "diag-feedback",
];
for (const id of preboundDiagIds) new MockEl("button", id);
byId.get("diag-zip-btn").textContent = "Gerar relatório de problema (.zip)";

new MockEl("div", "voice-cleanup-feedback");
new MockEl("button", "btn-download-srt").textContent = "Baixar .srt";
new MockEl("button", "btn-download-txt").textContent = "Baixar .txt";
new MockEl("div", "transcript-audio-bar");
new MockEl("audio", "transcript-audio-el");
new MockEl("span", "transcript-audio-label");

global.document = {
    body,
    hidden: false,
    getElementById: (id) => {
        if (id === "diag-modal" && !diagModalCreated) return null;
        return byId.get(id) || null;
    },
    createElement: (tag) => {
        const el = new MockEl(tag);
        if (String(tag).toLowerCase() === "dialog") {
            diagModalCreated = true;
        }
        if (String(tag).toLowerCase() === "a") {
            createdAnchors.push(el);
        }
        return el;
    },
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener: (type, fn) => {
        if (!docListeners[type]) docListeners[type] = [];
        docListeners[type].push(fn);
    },
};

let nextFetchHandler = async () => ({
    ok: true,
    status: 200,
    headers: new Headers(),
    blob: async () => new MockBlob(["ok"]),
    json: async () => ({}),
});

global.window = {
    fetch: (input, init) => nextFetchHandler(input, init),
    matchMedia: () => ({ matches: false }),
};
global.fetch = (input, init) => global.window.fetch(input, init);

const toasts = [];
global.showToast = (message, opts) => {
    toasts.push({ message, opts });
};
"""

    runner = r"""
(async () => {
    // Dispara apenas o listener do diagnostics.js (último registrado em DOMContentLoaded)
    const domListeners = docListeners["DOMContentLoaded"] || [];
    domListeners[domListeners.length - 1]();

    // 1) playVoiceBankSample: erro HTTP estruturado com error_info (sem detail) via apiErrorFromResponse
    nextFetchHandler = async () => ({
        ok: false,
        status: 503,
        headers: new Headers(),
        json: async () => ({
            error_info: {
                what: "Banco de vozes ocupado.",
                todo: "Aguarde e tente novamente.",
            },
        }),
    });
    const sampleBtn = new MockEl("button");
    sampleBtn.textContent = "Ouvir";
    await playVoiceBankSample("Amigo", "amostra.wav", sampleBtn);
    const voiceBankError = {
        feedback: byId.get("voice-cleanup-feedback").textContent,
        btnText: sampleBtn.textContent,
        btnDisabled: sampleBtn.disabled,
    };

    // 2) downloadTranscriptFile: erro HTTP estruturado com error_info (sem detail) via apiErrorFromResponse
    activeVideoId = "vid-1";
    nextFetchHandler = async () => ({
        ok: false,
        status: 409,
        headers: new Headers(),
        json: async () => ({
            error_info: {
                what: "Legenda ainda em processamento.",
                todo: "Espere concluir antes de baixar.",
            },
        }),
    });
    await downloadTranscriptFile("srt");
    const transcriptErrorToast = toasts[toasts.length - 1]?.message || "";

    // 3) downloadZip: Content-Disposition UTF-8 + download via âncora + revogação agendada
    nextFetchHandler = async () => ({
        ok: true,
        status: 200,
        headers: new Headers({
            "Content-Disposition": "attachment; filename=\"fallback.zip\"; filename*=UTF-8''relat%C3%B3rio%20a%C3%A7%C3%A3o.zip",
        }),
        blob: async () => new MockBlob(["zip-bytes"], { type: "application/zip" }),
    });
    await byId.get("diag-zip-btn").click();
    const zipAnchor = createdAnchors[createdAnchors.length - 1];
    const zipRevokeTimer = scheduledTimers[scheduledTimers.length - 1];
    zipRevokeTimer.fn();
    const downloadZipResult = {
        filename: zipAnchor?.download || "",
        clicked: zipAnchor?.clicked || 0,
        removed: Boolean(zipAnchor?.removed),
        revokeDelayMs: zipRevokeTimer?.ms || 0,
        revoked: revokedUrls.includes(zipAnchor?.href),
    };

    // 4) playTranscriptSegment: guarda de concorrência impede criar/registrar ObjectURL ao trocar de vídeo
    const urlsBeforeStale = createdUrls.length;
    const previewCountBeforeStale = activePreviewUrls.length;
    activeVideoId = "vid-1";
    activeSegments = [{ start: 10, end: 14, speaker: "Host", text: "Teste" }];
    let resolvePendingFetch;
    nextFetchHandler = () => new Promise((resolve) => {
        resolvePendingFetch = resolve;
    });
    const pendingPlay = playTranscriptSegment(0);
    activeVideoId = "vid-2";
    resolvePendingFetch({
        ok: true,
        status: 200,
        headers: new Headers(),
        blob: async () => new MockBlob(["audio-stale"]),
    });
    await pendingPlay;
    const staleGuard = {
        createdUrlDelta: createdUrls.length - urlsBeforeStale,
        activePreviewDelta: activePreviewUrls.length - previewCountBeforeStale,
    };

    console.log(JSON.stringify({
        voiceBankError,
        transcriptErrorToast,
        downloadZipResult,
        staleGuard,
    }));
})().catch((err) => {
    console.error(err);
    process.exit(1);
});
"""

    res = subprocess.run(
        ["node"],
        input="\n".join([harness, api_js, state_js, utils_js, transcript_js, speakers_js, diagnostics_js, runner]),
        encoding="utf-8",
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"Node falhou (exit {res.returncode}):\n{res.stderr}"
    data = json.loads(res.stdout)

    assert data["voiceBankError"] == {
        "feedback": "Não foi possível reproduzir a amostra: Banco de vozes ocupado. Aguarde e tente novamente.",
        "btnText": "Ouvir",
        "btnDisabled": False,
    }
    assert (
        data["transcriptErrorToast"]
        == "Não foi possível baixar a legenda: Legenda ainda em processamento. Espere concluir antes de baixar."
    )
    assert data["downloadZipResult"] == {
        "filename": "relatório ação.zip",
        "clicked": 1,
        "removed": True,
        "revokeDelayMs": 1000,
        "revoked": True,
    }
    assert data["staleGuard"] == {
        "createdUrlDelta": 0,
        "activePreviewDelta": 0,
    }
