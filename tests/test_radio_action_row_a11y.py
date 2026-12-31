"""Verificações automatizadas WCAG 2.2 SC 1.3.1 e SC 4.1.2 para createRadioActionRow.

Garante que ``#title-options-list`` (``app/static/js/videos.js``) e ``#thumbnail-texts``
(``app/static/js/thumbnails.js``) usem o helper compartilhado ``createRadioActionRow`` em
``app/static/js/utils.js``, mantendo:
- Nenhum ``<button>`` ou controle interativo extra dentro de ``<label>`` (técnicas H44 e G108).
- Grupos de rádios associados programaticamente aos títulos das seções (``role="radiogroup"``
  com ``aria-labelledby``).
- Botões repetidos (``Mais curto``, ``Outro tom``, ``Copiar``) fora do ``<label>`` e com
  ``aria-label`` contextual começando pelo texto visível.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC_DIR = Path(__file__).resolve().parent.parent / "app" / "static"
INDEX_HTML = STATIC_DIR / "index.html"
UTILS_JS = STATIC_DIR / "js" / "utils.js"
VIDEOS_JS = STATIC_DIR / "js" / "videos.js"
THUMBNAILS_JS = STATIC_DIR / "js" / "thumbnails.js"
TITLES_JS = STATIC_DIR / "js" / "titles.js"


def _extract_js_function(source: str, func_name: str) -> str:
    match = re.search(rf"function\s+{re.escape(func_name)}\s*\(", source)
    assert match is not None, f"Função {func_name} não encontrada"
    paren_depth = 1
    idx = match.end()
    while idx < len(source) and paren_depth > 0:
        if source[idx] == "(":
            paren_depth += 1
        elif source[idx] == ")":
            paren_depth -= 1
        idx += 1
    assert paren_depth == 0, f"Parênteses desbalanceados em {func_name}"
    brace_start = source.find("{", idx)
    assert brace_start != -1
    depth = 1
    idx = brace_start + 1
    while idx < len(source) and depth > 0:
        if source[idx] == "{":
            depth += 1
        elif source[idx] == "}":
            depth -= 1
        idx += 1
    assert depth == 0, f"Chaves desbalanceadas em {func_name}"
    return source[match.start() : idx]


def test_contratos_estaticos_create_radio_action_row_e_radiogroup():
    html = INDEX_HTML.read_text(encoding="utf-8")
    utils_js = UTILS_JS.read_text(encoding="utf-8")
    videos_js = VIDEOS_JS.read_text(encoding="utf-8")
    thumbnails_js = THUMBNAILS_JS.read_text(encoding="utf-8")

    # Ordem de carregamento: utils.js antes de videos.js e thumbnails.js
    assert html.index("/static/js/utils.js") < html.index("/static/js/videos.js")
    assert html.index("/static/js/utils.js") < html.index("/static/js/thumbnails.js")

    # Associação programática dos grupos de rádios em index.html
    assert 'id="title-options-heading"' in html
    assert (
        '<div class="title-options-list" id="title-options-list" role="radiogroup" '
        'aria-labelledby="title-options-heading"></div>' in html
    )
    assert 'id="thumbnail-texts-heading"' in html
    assert (
        '<div id="thumbnail-texts" class="thumbnail-texts" role="radiogroup" '
        'aria-labelledby="thumbnail-texts-heading"></div>' in html
    )

    # Helper compartilhado em utils.js sem innerHTML
    helper_src = _extract_js_function(utils_js, "createRadioActionRow")
    assert "innerHTML" not in helper_src
    assert 'document.createElement("div")' in helper_src
    assert 'document.createElement("label")' in helper_src
    assert 'document.createElement("input")' in helper_src
    assert 'document.createElement("button")' in helper_src

    # videos.js e thumbnails.js usam createRadioActionRow
    assert "createRadioActionRow(" in videos_js
    assert 'opt.className = "title-option-item"' not in videos_js
    assert "createRadioActionRow(" in thumbnails_js


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_dom_sem_button_em_label_em_videos_e_thumbnails():
    script = r"""
const fs = require("fs");
const vm = require("vm");

const [utilsPath, titlesPath, videosPath, thumbnailsPath] = process.argv.slice(2);

function createMockDom() {
    const byId = new Map();

    function makeNode(tag) {
        const node = {
            tagName: tag.toUpperCase(),
            children: [],
            childNodes: [],
            attrs: {},
            dataset: {},
            style: {},
            listeners: {},
            className: "",
            textContent: "",
            innerText: "",
            value: "",
            checked: false,
            htmlFor: "",
            _id: "",
            get id() { return this._id; },
            set id(val) {
                if (this._id && byId.get(this._id) === this) byId.delete(this._id);
                this._id = String(val || "");
                if (this._id) byId.set(this._id, this);
            },
            setAttribute(k, v) { this.attrs[k] = String(v); },
            getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; },
            removeAttribute(k) { delete this.attrs[k]; },
            appendChild(child) {
                this.childNodes.push(child);
                if (child && child.tagName) this.children.push(child);
                return child;
            },
            append(...items) {
                for (const item of items) {
                    if (typeof item === "string") {
                        this.childNodes.push({ nodeType: 3, textContent: item });
                    } else if (item) {
                        this.appendChild(item);
                    }
                }
            },
            replaceChildren(...items) {
                this.children = [];
                this.childNodes = [];
                this.append(...items);
            },
            addEventListener(type, fn) {
                if (!this.listeners[type]) this.listeners[type] = [];
                this.listeners[type].push(fn);
            },
            dispatchEvent(ev) {
                const fns = this.listeners[ev.type] || [];
                for (const fn of fns) fn(ev);
                return true;
            },
            classList: {
                contains() { return false; },
                add() {},
                remove() {},
            },
        };
        return node;
    }

    function collectText(node) {
        if (!node) return "";
        if (node.nodeType === 3) return node.textContent || "";
        if (node.childNodes && node.childNodes.length > 0) {
            return node.childNodes.map(collectText).join("");
        }
        return node.textContent || "";
    }

    function walk(node, cb) {
        if (!node || !node.tagName) return;
        cb(node);
        for (const child of node.children || []) walk(child, cb);
    }

    const doc = {
        getElementById(id) { return byId.get(id) || null; },
        createElement(tag) { return makeNode(tag); },
        createTextNode(text) { return { nodeType: 3, textContent: String(text) }; },
        addEventListener() {},
        body: makeNode("body"),
    };

    return { doc, makeNode, collectText, walk };
}

function assertNoButtonInsideLabel(container, walk, contextName) {
    const labels = [];
    walk(container, (node) => {
        if (node.tagName === "LABEL") labels.push(node);
    });
    if (labels.length === 0) {
        throw new Error(`${contextName}: nenhum <label> encontrado`);
    }
    for (const label of labels) {
        const radios = [];
        const interactive = [];
        walk(label, (desc) => {
            if (desc === label) return;
            if (desc.tagName === "BUTTON" || desc.tagName === "A" || desc.tagName === "SELECT" || desc.tagName === "TEXTAREA") {
                interactive.push(desc.tagName);
            }
            if (desc.tagName === "INPUT") {
                if (desc.type === "radio") radios.push(desc);
                else interactive.push(`INPUT[${desc.type}]`);
            }
        });
        if (interactive.length > 0) {
            throw new Error(`${contextName}: elementos interativos proibidos dentro de <label>: ${interactive.join(", ")}`);
        }
        if (radios.length !== 1) {
            throw new Error(`${contextName}: esperava 1 radio dentro de <label>, obteve ${radios.length}`);
        }
        if (!radios[0].id || label.htmlFor !== radios[0].id) {
            throw new Error(`${contextName}: label.htmlFor (${label.htmlFor}) não corresponde a radio.id (${radios[0].id})`);
        }
    }
}

// 1. Testar videos.js + utils.js + titles.js
{
    const { doc, makeNode, collectText, walk } = createMockDom();
    for (const id of [
        "ai-warning-box",
        "ai-warning-text",
        "games-summary-card",
        "detected-main-game",
        "detected-other-games-wrap",
        "detected-other-games-list",
        "mosaic-img",
        "title-options-list",
        "custom-title-input",
        "thumbnail-grid",
        "thumbnail-texts",
    ]) {
        const el = makeNode(id === "custom-title-input" ? "input" : "div");
        el.id = id;
    }

    let customTitleInputEvents = 0;
    doc.getElementById("custom-title-input").addEventListener("input", () => {
        customTitleInputEvents += 1;
    });

    const context = {
        Date,
        Array,
        String,
        Object,
        Math,
        WeakMap,
        Map,
        Set,
        Event: class Event { constructor(type, opts) { this.type = type; this.bubbles = Boolean(opts && opts.bubbles); } },
        setTimeout() { return 1; },
        clearTimeout() {},
        requestAnimationFrame(fn) { fn(); },
        document: doc,
        window: {},
        allVideos: [],
        activeKnownFriends: [],
        transcriptEdits: {},
        revokeAllPreviewUrls() {},
        renderSpeakers() {},
        renderHighlights() {},
        renderChapters() {},
        renderTopics() {},
        showGlossarySuggestions() {},
        setupTranscriptExplorer() {},
    };

    vm.runInNewContext(fs.readFileSync(utilsPath, "utf8"), context);
    vm.runInNewContext(fs.readFileSync(titlesPath, "utf8"), context);
    vm.runInNewContext(fs.readFileSync(videosPath, "utf8"), context);
    vm.runInNewContext(fs.readFileSync(thumbnailsPath, "utf8"), context);

    context.renderCompletedVideo({
        id: 1,
        data: {
            title_options: [
                "O dia em que tudo deu errado",
                "<img src=x onerror=alert(1)> Título com HTML literal",
            ],
            thumbnails: {
                frames: [],
                texts: ["NÃO ACREDITEI", "CAOS TOTAL"],
            },
        },
    });

    const titlesList = doc.getElementById("title-options-list");
    if (titlesList.children.length !== 2) {
        throw new Error(`Esperava 2 opções de título, obteve ${titlesList.children.length}`);
    }
    assertNoButtonInsideLabel(titlesList, walk, "videos.js (#title-options-list)");

    const firstRow = titlesList.children[0];
    if (firstRow.tagName !== "DIV" || !firstRow.className.includes("title-option-item")) {
        throw new Error(`Row de título inesperada: ${firstRow.tagName} (${firstRow.className})`);
    }
    const firstLabelText = collectText(firstRow.children[0]).trim();
    if (!firstLabelText.includes("Engraçado") || !firstLabelText.includes("O dia em que tudo deu errado")) {
        throw new Error(`Texto do label de título inesperado: ${firstLabelText}`);
    }
    if (firstLabelText.includes("Mais curto") || firstLabelText.includes("Outro tom")) {
        throw new Error(`Label do rádio contaminado com texto de botão: ${firstLabelText}`);
    }

    const actionsWrap = firstRow.children[1];
    if (!actionsWrap || actionsWrap.tagName !== "DIV" || !actionsWrap.className.includes("title-option-actions")) {
        throw new Error("Contêiner irmão .title-option-actions ausente");
    }
    if (actionsWrap.children.length !== 2) {
        throw new Error(`Esperava 2 botões de ação por título, obteve ${actionsWrap.children.length}`);
    }
    const [btnShorter, btnOther] = actionsWrap.children;
    if (btnShorter.dataset.titleAction !== "shorter" || btnShorter.dataset.titleIndex !== "0") {
        throw new Error("Dataset do botão Mais curto inválido");
    }
    if (btnOther.dataset.titleAction !== "other_tone" || btnOther.dataset.titleIndex !== "0") {
        throw new Error("Dataset do botão Outro tom inválido");
    }
    if (!String(btnShorter.getAttribute("aria-label") || "").startsWith("Mais curto")) {
        throw new Error(`aria-label de Mais curto inválido: ${btnShorter.getAttribute("aria-label")}`);
    }
    if (!String(btnOther.getAttribute("aria-label") || "").startsWith("Outro tom")) {
        throw new Error(`aria-label de Outro tom inválido: ${btnOther.getAttribute("aria-label")}`);
    }

    // Trocar o rádio atualiza #custom-title-input e dispara input
    const secondRadio = titlesList.children[1].children[0].children[0];
    secondRadio.dispatchEvent({ type: "change" });
    const titleInput = doc.getElementById("custom-title-input");
    if (titleInput.value !== "<img src=x onerror=alert(1)> Título com HTML literal" || customTitleInputEvents !== 1) {
        throw new Error("Evento change do rádio não sincronizou #custom-title-input");
    }

    // Verificar #thumbnail-texts renderizado via createRadioActionRow
    const thumbTexts = doc.getElementById("thumbnail-texts");
    if (thumbTexts.children.length !== 2) {
        throw new Error(`Esperava 2 textos de miniatura, obteve ${thumbTexts.children.length}`);
    }
    assertNoButtonInsideLabel(thumbTexts, walk, "thumbnails.js com utils.js (#thumbnail-texts)");

    const thumbRow = thumbTexts.children[0];
    if (thumbRow.tagName !== "DIV" || !thumbRow.className.includes("thumbnail-text-option")) {
        throw new Error(`Row de miniatura inesperada: ${thumbRow.tagName} (${thumbRow.className})`);
    }
    const thumbLabelText = collectText(thumbRow.children[0]).trim();
    if (thumbLabelText !== "NÃO ACREDITEI") {
        throw new Error(`Label do rádio de miniatura contaminado: ${thumbLabelText}`);
    }
    const copyBtn = thumbRow.children[1].children[0];
    if (!copyBtn || copyBtn.tagName !== "BUTTON" || copyBtn.textContent !== "Copiar") {
        throw new Error("Botão Copiar irmão ausente em #thumbnail-texts");
    }
    if (!String(copyBtn.getAttribute("aria-label") || "").startsWith("Copiar")) {
        throw new Error(`aria-label de Copiar inválido: ${copyBtn.getAttribute("aria-label")}`);
    }
}

// 2. Testar thumbnails.js isolado (sem utils.js) para garantir fallback seguro
{
    const { doc, makeNode, collectText, walk } = createMockDom();
    const grid = makeNode("div");
    grid.id = "thumbnail-grid";
    const texts = makeNode("div");
    texts.id = "thumbnail-texts";

    const context = {
        Date,
        Array,
        String,
        Object,
        setTimeout() {},
        document: doc,
    };
    vm.runInNewContext(fs.readFileSync(thumbnailsPath, "utf8"), context);
    context.renderThumbnails({ frames: [], texts: ["SÓ NO FALLBACK"] });

    assertNoButtonInsideLabel(texts, walk, "thumbnails.js fallback isolado");
    const row = texts.children[0];
    if (row.tagName !== "DIV") {
        throw new Error(`Fallback deveria criar DIV, obteve ${row.tagName}`);
    }
    if (collectText(row.children[0]).trim() !== "SÓ NO FALLBACK") {
        throw new Error("Fallback contaminou o texto do label");
    }
}
"""
    res = subprocess.run(
        ["node", "-", str(UTILS_JS), str(TITLES_JS), str(VIDEOS_JS), str(THUMBNAILS_JS)],
        input=script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert res.returncode == 0, f"Falha no teste JS:\nstdout: {res.stdout}\nstderr: {res.stderr}"
