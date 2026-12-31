"""Verificações automatizadas WCAG 2.2 SC 2.4.3 (Ordem do Foco, Nível A).

Valida que os seis módulos do frontend que ocultam ou removem controles focados
usam os helpers compartilhados ``removeOrHideWithFocus`` e ``rebuildListWithFocus``
de ``app/static/js/utils.js``, sem derrubar ``document.activeElement`` para ``BODY``:

1. ``app/static/js/highlights.js``: ocultar ``.btn-tweak-restore`` ao restaurar corte.
2. ``app/static/backup.js``: cancelar prévia ou concluir ``restore()`` em ``#backup-preview``.
3. ``app/static/tour.js``: dispensar dica contextual ``#dica-card`` em ``removerDica()``.
4. ``app/static/setup.js``: pular configuração inicial em ``#setup-inline-skip`` / ``showWorkflowOverview()``.
5. ``app/static/js/transcript_edit.js``: ocultar ``#btn-transcript-undo-batch`` em ``syncTranscriptFeedbackStrip()``.
6. ``app/static/fila.js``: reconstruir ``#fila-items`` em ``renderQueue()`` ao remover item.
"""

from __future__ import annotations

import json
import shutil
import subprocess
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


MINI_DOM_JS = r"""
function createMiniDom() {
    let activeElement = null;

    function dropFocusIfInside(node) {
        if (activeElement && node && node.contains(activeElement)) {
            activeElement = doc.body;
        }
    }

    function parseAttrs(attrStr) {
        const attrs = {};
        const re = /([a-zA-Z0-9:-]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'))?/g;
        let m;
        while ((m = re.exec(attrStr)) !== null) {
            attrs[m[1]] = m[2] ?? m[3] ?? "";
        }
        return attrs;
    }

    function parseSimpleHtml(html, ownerDoc) {
        const root = [];
        const stack = [{ children: root }];
        const tokenRe = /<\/([a-zA-Z0-9-]+)\s*>|<([a-zA-Z0-9-]+)([^>]*)>|([^<]+)/g;
        const voids = new Set(["input", "br", "hr", "img", "meta", "link"]);
        let m;
        while ((m = tokenRe.exec(html)) !== null) {
            if (m[1]) {
                const closeTag = m[1].toUpperCase();
                for (let i = stack.length - 1; i >= 1; i--) {
                    if (stack[i].tagName === closeTag) {
                        stack.length = i;
                        break;
                    }
                }
            } else if (m[2]) {
                const tag = m[2].toLowerCase();
                const rawAttrs = m[3] || "";
                const selfClosing = rawAttrs.trim().endsWith("/") || voids.has(tag);
                const el = ownerDoc.createElement(tag);
                const attrs = parseAttrs(rawAttrs.replace(/\/$/, ""));
                for (const [k, v] of Object.entries(attrs)) {
                    if (k === "id") el.id = v;
                    else if (k === "class") el.className = v;
                    else if (k === "hidden") el.hidden = true;
                    else if (k === "disabled") el.disabled = true;
                    else if (k === "type") el.type = v;
                    else if (k === "value") el.value = v;
                    else if (k === "tabindex") el.setAttribute("tabindex", v);
                    else if (k.startsWith("data-")) {
                        el.setAttribute(k, v);
                    } else if (k === "style") {
                        for (const part of v.split(";")) {
                            const [pk, pv] = part.split(":");
                            if (pk && pv) el.style[pk.trim()] = pv.trim();
                        }
                    } else {
                        el.setAttribute(k, v);
                    }
                }
                const parent = stack[stack.length - 1];
                if (parent.appendChild) parent.appendChild(el);
                else parent.children.push(el);
                if (!selfClosing) stack.push(el);
            } else if (m[4]) {
                const parent = stack[stack.length - 1];
                if (parent && parent.tagName) {
                    parent._textContent = (parent._textContent || "") + m[4];
                }
            }
        }
        return root;
    }

    function selectorMatchesOne(el, rawSel) {
        const sel = rawSel.trim();
        if (!sel) return false;
        if (sel.includes(",")) {
            return sel.split(",").some(part => selectorMatchesOne(el, part));
        }
        // Suporte a descendentes simples (ex.: "#backup-list button", ".tweak-actions button")
        const parts = sel.split(/\s+/).filter(Boolean);
        if (parts.length > 1) {
            if (!matchesSimple(el, parts[parts.length - 1])) return false;
            let cur = el.parentNode;
            let idx = parts.length - 2;
            while (cur && idx >= 0) {
                if (matchesSimple(cur, parts[idx])) idx -= 1;
                cur = cur.parentNode;
            }
            return idx < 0;
        }
        return matchesSimple(el, parts[0]);
    }

    function matchesSimple(el, sel) {
        if (!el || !el.tagName) return false;
        let rest = sel;
        const notMatches = [];
        rest = rest.replace(/:not\(([^)]+)\)/g, (_, inner) => {
            notMatches.push(inner.trim());
            return "";
        });
        for (const neg of notMatches) {
            if (matchesSimple(el, neg)) return false;
        }
        const pseudoMatches = [];
        rest = rest.replace(/:([a-zA-Z0-9-]+)/g, (_, p) => {
            pseudoMatches.push(p);
            return "";
        });
        for (const p of pseudoMatches) {
            if (p === "disabled" && !el.disabled) return false;
            if (p === "checked" && !el.checked) return false;
            if (p === "modal" && !(el.tagName === "DIALOG" && el.open)) return false;
        }
        const attrMatches = [];
        rest = rest.replace(/\[([^\]=]+)(?:="([^"]*)")?\]/g, (_, name, val) => {
            attrMatches.push([name.trim(), val]);
            return "";
        });
        for (const [name, val] of attrMatches) {
            if (name === "hidden") {
                if (!el.hidden) return false;
            } else if (name === "disabled") {
                if (!el.disabled && !el.hasAttribute("disabled")) return false;
            } else {
                const actual = el.getAttribute(name);
                if (val === undefined) {
                    if (actual === null) return false;
                } else if (actual !== val) {
                    return false;
                }
            }
        }
        const idMatch = rest.match(/#([a-zA-Z0-9_-]+)/);
        if (idMatch) {
            if (el.id !== idMatch[1]) return false;
            rest = rest.replace(idMatch[0], "");
        }
        const classes = [];
        rest = rest.replace(/\.([a-zA-Z0-9_-]+)/g, (_, cls) => {
            classes.push(cls);
            return "";
        });
        for (const cls of classes) {
            if (!el.classList.contains(cls)) return false;
        }
        const tag = rest.trim();
        if (tag && tag !== "*" && el.tagName !== tag.toUpperCase()) return false;
        return true;
    }

    function camelCase(dataKey) {
        return dataKey.replace(/-([a-z])/g, (_, c) => c.toUpperCase());
    }

    class FakeElement {
        constructor(tagName) {
            this.tagName = String(tagName || "div").toUpperCase();
            this.id = "";
            this.type = "";
            this.value = "";
            this.checked = false;
            this.open = false;
            this._textContent = "";
            this.innerText = "";
            this.title = "";
            this.children = [];
            this.parentNode = null;
            this._hidden = false;
            this._disabled = false;
            this._classes = new Set();
            this._attrs = {};
            this._listeners = {};
            this.dataset = {};
            const self = this;
            this._style = {};
            this.style = new Proxy(this._style, {
                set(target, prop, val) {
                    target[prop] = val;
                    if (prop === "display" && val === "none") {
                        dropFocusIfInside(self);
                    }
                    return true;
                },
                get(target, prop) {
                    if (prop === "setProperty") return (k, v) => { target[k] = v; };
                    return target[prop] || "";
                },
            });
            this.classList = {
                add: (...cls) => cls.forEach(c => c && self._classes.add(c)),
                remove: (...cls) => cls.forEach(c => self._classes.delete(c)),
                toggle: (c, force) => {
                    if (force === undefined) {
                        if (self._classes.has(c)) { self._classes.delete(c); return false; }
                        self._classes.add(c); return true;
                    }
                    if (force) self._classes.add(c); else self._classes.delete(c);
                    return Boolean(force);
                },
                contains: (c) => self._classes.has(c),
            };
        }

        get className() { return Array.from(this._classes).join(" "); }
        set className(v) {
            this._classes = new Set(String(v || "").split(/\s+/).filter(Boolean));
        }
        get textContent() { return this._textContent; }
        set textContent(v) {
            dropFocusIfInside(this);
            for (const c of this.children) c.parentNode = null;
            this.children = [];
            this._textContent = String(v ?? "");
        }
        get hidden() { return this._hidden; }
        set hidden(v) {
            this._hidden = Boolean(v);
            if (this._hidden) dropFocusIfInside(this);
        }
        get disabled() { return this._disabled; }
        set disabled(v) {
            this._disabled = Boolean(v);
            if (this._disabled) dropFocusIfInside(this);
        }
        get isConnected() {
            let cur = this;
            while (cur) {
                if (cur === doc.body || cur === doc.documentElement) return true;
                cur = cur.parentNode;
            }
            return false;
        }
        get offsetParent() {
            if (!this.isConnected || this.hidden || this.style.display === "none") return null;
            return this.parentNode || doc.body;
        }
        showModal() { this.open = true; }
        close() { this.open = false; }
        get parentElement() { return this.parentNode; }
        get nextElementSibling() {
            if (!this.parentNode) return null;
            const siblings = this.parentNode.children;
            const idx = siblings.indexOf(this);
            return idx >= 0 && idx + 1 < siblings.length ? siblings[idx + 1] : null;
        }
        get previousElementSibling() {
            if (!this.parentNode) return null;
            const siblings = this.parentNode.children;
            const idx = siblings.indexOf(this);
            return idx > 0 ? siblings[idx - 1] : null;
        }
        get innerHTML() { return this._innerHTML || ""; }
        set innerHTML(v) {
            dropFocusIfInside(this);
            for (const c of this.children) c.parentNode = null;
            this.children = [];
            this._innerHTML = String(v || "");
            const parsed = parseSimpleHtml(this._innerHTML, doc);
            for (const node of parsed) this.appendChild(node);
        }
        appendChild(child) {
            if (!child || typeof child === "string") return child;
            if (child.parentNode) child.remove();
            child.parentNode = this;
            this.children.push(child);
            return child;
        }
        insertBefore(child, ref) {
            if (!child || typeof child === "string") return child;
            if (child.parentNode) child.remove();
            child.parentNode = this;
            const idx = ref ? this.children.indexOf(ref) : -1;
            if (idx >= 0) this.children.splice(idx, 0, child);
            else this.children.push(child);
            return child;
        }
        append(...nodes) {
            for (const n of nodes) {
                if (n && typeof n === "object") this.appendChild(n);
            }
        }
        replaceChildren(...nodes) {
            dropFocusIfInside(this);
            for (const c of this.children) c.parentNode = null;
            this.children = [];
            for (const n of nodes) {
                if (n && typeof n === "object") this.appendChild(n);
            }
        }
        remove() {
            dropFocusIfInside(this);
            if (!this.parentNode) return;
            const idx = this.parentNode.children.indexOf(this);
            if (idx >= 0) this.parentNode.children.splice(idx, 1);
            this.parentNode = null;
        }
        replaceWith(node) {
            if (!this.parentNode) return;
            if (node && typeof node === "object") {
                this.parentNode.insertBefore(node, this);
            }
            this.remove();
        }
        contains(other) {
            let cur = other;
            while (cur) {
                if (cur === this) return true;
                cur = cur.parentNode;
            }
            return false;
        }
        matches(sel) { return selectorMatchesOne(this, sel); }
        closest(sel) {
            let cur = this;
            while (cur && cur.tagName) {
                if (selectorMatchesOne(cur, sel)) return cur;
                cur = cur.parentNode;
            }
            return null;
        }
        querySelectorAll(sel) {
            const out = [];
            const walk = (node) => {
                for (const c of (node.children || [])) {
                    if (c.tagName && selectorMatchesOne(c, sel)) out.push(c);
                    walk(c);
                }
            };
            walk(this);
            return out;
        }
        querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
        setAttribute(k, v) {
            const s = String(v);
            this._attrs[k] = s;
            if (k === "id") this.id = s;
            if (k === "hidden") this.hidden = true;
            if (k === "disabled") this.disabled = true;
            if (k.startsWith("data-")) {
                this.dataset[camelCase(k.slice(5))] = s;
            }
        }
        getAttribute(k) {
            if (k === "id") return this.id || null;
            return Object.hasOwn(this._attrs, k) ? this._attrs[k] : null;
        }
        hasAttribute(k) {
            if (k === "hidden") return this._hidden;
            if (k === "disabled") return this._disabled || Object.hasOwn(this._attrs, "disabled");
            return Object.hasOwn(this._attrs, k);
        }
        removeAttribute(k) {
            delete this._attrs[k];
            if (k === "hidden") this._hidden = false;
            if (k === "disabled") this._disabled = false;
            if (k.startsWith("data-")) delete this.dataset[camelCase(k.slice(5))];
        }
        addEventListener(type, fn) { (this._listeners[type] ||= []).push(fn); }
        removeEventListener(type, fn) {
            this._listeners[type] = (this._listeners[type] || []).filter(x => x !== fn);
        }
        click() {
            const evt = { target: this, currentTarget: this, preventDefault() {}, stopPropagation() {} };
            for (const fn of [...(this._listeners.click || [])]) fn(evt);
        }
        focus() {
            if (!this.isConnected) return;
            if (this.hidden || this.disabled) return;
            let cur = this;
            while (cur) {
                if (cur.hidden || cur.style.display === "none") return;
                cur = cur.parentNode;
            }
            const focusableTags = new Set(["BUTTON", "INPUT", "SELECT", "TEXTAREA", "A"]);
            const hasTabindex = this.getAttribute("tabindex") !== null;
            if (!focusableTags.has(this.tagName) && !hasTabindex) return;
            activeElement = this;
        }
        blur() {
            if (activeElement === this) activeElement = doc.body;
        }
        getClientRects() {
            if (!this.isConnected || this.hidden || this.style.display === "none") return [];
            let cur = this.parentNode;
            while (cur) {
                if (cur.hidden || cur.style.display === "none") return [];
                cur = cur.parentNode;
            }
            return [{ width: 80, height: 28, top: 0, left: 0, right: 80, bottom: 28 }];
        }
        getBoundingClientRect() {
            const rects = this.getClientRects();
            return rects[0] || { width: 0, height: 0, top: 0, left: 0, right: 0, bottom: 0 };
        }
    }

    const docListeners = {};
    const doc = {
        hidden: false,
        documentElement: null,
        body: null,
        get activeElement() { return activeElement; },
        set activeElement(v) { activeElement = v || doc.body; },
        createElement(tag) { return new FakeElement(tag); },
        createTextNode(text) { return { nodeType: 3, textContent: String(text || "") }; },
        getElementById(id) {
            if (!id) return null;
            if (doc.body.id === id) return doc.body;
            return doc.body.querySelector(`#${id}`);
        },
        querySelector(sel) { return doc.body.querySelector(sel); },
        querySelectorAll(sel) { return doc.body.querySelectorAll(sel); },
        addEventListener(type, fn) { (docListeners[type] ||= []).push(fn); },
        removeEventListener(type, fn) {
            docListeners[type] = (docListeners[type] || []).filter(x => x !== fn);
        },
        _dispatchDomContentLoaded() {
            for (const fn of [...(docListeners.DOMContentLoaded || [])]) fn();
        },
    };
    doc.documentElement = new FakeElement("html");
    doc.body = new FakeElement("body");
    doc.documentElement.appendChild(doc.body);
    activeElement = doc.body;

    const win = {
        document: doc,
        innerWidth: 1280,
        innerHeight: 900,
        getComputedStyle(el) {
            return {
                display: el.style.display || (el.hidden ? "none" : "block"),
                visibility: el.style.visibility || "visible",
            };
        },
        addEventListener() {},
        removeEventListener() {},
        matchMedia: () => ({ matches: false }),
    };

    return { document: doc, window: win, FakeElement };
}
"""


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_highlights_restaurar_corte_move_foco_para_controle_irmao():
    utils_js = (STATIC_DIR / "js" / "utils.js").read_text(encoding="utf-8")
    highlights_js = (STATIC_DIR / "js" / "highlights.js").read_text(encoding="utf-8")
    script = (
        f"const UTILS_SRC = {json.dumps(utils_js)};\n"
        f"const HIGHLIGHTS_SRC = {json.dumps(highlights_js)};\n"
        + MINI_DOM_JS
        + r"""
const vm = require("vm");
const assert = require("assert");

const { document, window } = createMiniDom();
const grid = document.createElement("div");
grid.id = "highlights-grid";
document.body.appendChild(grid);

const sandbox = {
    console,
    Math,
    Number,
    String,
    Boolean,
    Array,
    Object,
    Set,
    Map,
    WeakMap,
    JSON,
    Promise,
    Date,
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    document,
    window,
    activeVideoId: 1,
    allVideos: [{ id: 1, filename: "clip.mkv", duration: 300, data: { fps: 30 } }],
    selectedBatchCards: new Set(),
    batchCards: [],
    resetBatchCards() {},
    registerBatchCard() {},
    updateBatchButton() {},
    getCutExportOptions: () => ({ orientation: "landscape", vertical_layout: "center", cam_corner: "br" }),
    openClipPreview() {},
    cutHighlight() {},
    showToast() {},
};

vm.runInNewContext(UTILS_SRC + "\n" + HIGHLIGHTS_SRC, sandbox);

sandbox.renderHighlights(
    1,
    [{ title: "Jogada épica", start_sec: 10, end_sec: 25, reason: "Muito caos", score: 92 }],
    300,
    30,
);

const card = grid.querySelector(".highlight-card");
assert.ok(card, "Card de corte deve existir");
const plusBtn = card.querySelectorAll(".tweak-group .btn-tweak")[1];
const restoreBtn = card.querySelector(".btn-tweak-restore");
assert.strictEqual(restoreBtn.hidden, true);

// Edita o início (+5s) para exibir o botão Restaurar
plusBtn.click();
assert.strictEqual(restoreBtn.hidden, false);

// Foca o botão Restaurar e aciona (equivalente a Enter)
restoreBtn.focus();
assert.strictEqual(document.activeElement, restoreBtn);
restoreBtn.click();

assert.strictEqual(restoreBtn.hidden, true);
assert.notStrictEqual(document.activeElement, document.body, "Foco não pode cair em BODY ao restaurar corte");
assert.strictEqual(document.activeElement.textContent, "Pré-visualizar");

console.log(JSON.stringify({ ok: true, focused: document.activeElement.textContent }));
"""
    )
    out = _run_node_json(script)
    assert out["ok"] is True


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_backup_cancelar_e_concluir_restauracao_preservam_foco():
    utils_js = (STATIC_DIR / "js" / "utils.js").read_text(encoding="utf-8")
    backup_js = (STATIC_DIR / "backup.js").read_text(encoding="utf-8")
    script = (
        f"const UTILS_SRC = {json.dumps(utils_js)};\n"
        f"const BACKUP_SRC = {json.dumps(backup_js)};\n"
        + MINI_DOM_JS
        + r"""
const vm = require("vm");
const assert = require("assert");

const { document, window } = createMiniDom();

const createBtn = document.createElement("button");
createBtn.id = "backup-create";
document.body.appendChild(createBtn);

const msgEl = document.createElement("div");
msgEl.id = "backup-msg";
document.body.appendChild(msgEl);

const listEl = document.createElement("div");
listEl.id = "backup-list";
document.body.appendChild(listEl);

const previewEl = document.createElement("div");
previewEl.id = "backup-preview";
previewEl.style.display = "none";
document.body.appendChild(previewEl);

let restartSupported = true;
const sandbox = {
    console,
    Math,
    Number,
    String,
    Boolean,
    Array,
    Object,
    Set,
    Map,
    WeakMap,
    JSON,
    Promise,
    encodeURIComponent,
    setTimeout: () => 1,
    clearTimeout() {},
    document,
    window,
    formatApiError: (e) => String(e?.message || e),
    waitForServerAndReload() {},
    apiJson: async (url) => {
        if (url === "/api/backup/status") {
            return {
                folder: "C:/backups",
                can_pick_folder: false,
                privacy_notice: "",
                backups: [
                    { name: "bkp-1.zip", modified: "2026-12-31 10:00", kind: "manual", size_mb: "12.4" },
                ],
            };
        }
        if (url === "/api/backup/preview") {
            return {
                name: "bkp-1.zip",
                criado_em: "2026-12-31 10:00",
                vozes: ["Host"],
                arquivos_de_voz: 1,
                arquivos_de_voz_que_serao_substituidos: 1,
                videos_no_backup: 3,
                aviso: "Um backup de segurança será criado.",
            };
        }
        if (url === "/api/backup/restore") {
            return {
                restart_supported: restartSupported,
                backup_de_seguranca: "seguranca.zip",
            };
        }
        return {};
    },
};

vm.runInNewContext(UTILS_SRC + "\n" + BACKUP_SRC, sandbox);

(async () => {
    await window.BanidoBackupSettings.load();

    // 1. Abrir prévia e cancelar -> foco volta ao botão gatilho "Restaurar..."
    const restoreTrigger = listEl.querySelector('button[data-act="restore"]');
    assert.ok(restoreTrigger, "Botão Restaurar... deve existir");
    restoreTrigger.focus();
    restoreTrigger.click();
    await new Promise(r => setImmediate(r));

    const cancelBtn = document.getElementById("backup-cancel-restore");
    assert.ok(cancelBtn, "Botão cancelar prévia deve existir");
    cancelBtn.focus();
    assert.strictEqual(document.activeElement, cancelBtn);
    cancelBtn.click();

    assert.strictEqual(previewEl.style.display, "none");
    assert.strictEqual(document.activeElement, restoreTrigger, "Ao cancelar, foco deve voltar ao gatilho");

    // 2. Confirmar restauração com restart_supported = true -> foco vai para #backup-restart-now
    restartSupported = true;
    restoreTrigger.focus();
    restoreTrigger.click();
    await new Promise(r => setImmediate(r));

    const confirmBtn = document.getElementById("backup-confirm-restore");
    confirmBtn.focus();
    confirmBtn.click();
    await new Promise(r => setImmediate(r));
    await new Promise(r => setImmediate(r));

    assert.strictEqual(previewEl.style.display, "none");
    assert.strictEqual(document.activeElement.id, "backup-restart-now", "Foco deve ir para #backup-restart-now");

    // 3. Confirmar restauração com restart_supported = false -> foco vai para primeiro botão da lista de backups
    restartSupported = false;
    const restoreTrigger2 = listEl.querySelector('button[data-act="restore"]');
    restoreTrigger2.focus();
    restoreTrigger2.click();
    await new Promise(r => setImmediate(r));

    const confirmBtn2 = document.getElementById("backup-confirm-restore");
    confirmBtn2.focus();
    confirmBtn2.click();
    await new Promise(r => setImmediate(r));
    await new Promise(r => setImmediate(r));

    const firstListBtn = listEl.querySelector("button");
    assert.strictEqual(previewEl.style.display, "none");
    assert.strictEqual(document.activeElement, firstListBtn, "Sem botão reiniciar, foco deve ir para o primeiro botão da lista");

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
def test_tour_remover_dica_move_foco_para_aba_ativa_ou_content_panel():
    utils_js = (STATIC_DIR / "js" / "utils.js").read_text(encoding="utf-8")
    tour_js = (STATIC_DIR / "tour.js").read_text(encoding="utf-8")
    script = (
        f"const UTILS_SRC = {json.dumps(utils_js)};\n"
        f"const TOUR_SRC = {json.dumps(tour_js)};\n"
        + MINI_DOM_JS
        + r"""
const vm = require("vm");
const assert = require("assert");

const { document, window } = createMiniDom();

const contentPanel = document.createElement("div");
contentPanel.id = "content-panel";
contentPanel.setAttribute("tabindex", "-1");
document.body.appendChild(contentPanel);

const workspace = document.createElement("div");
workspace.id = "video-workspace";
contentPanel.appendChild(workspace);

const tabBtn = document.createElement("button");
tabBtn.id = "tab-btn-vozes";
tabBtn.className = "tab";
tabBtn.setAttribute("role", "tab");
tabBtn.setAttribute("aria-selected", "true");
workspace.appendChild(tabBtn);

const tabVozes = document.createElement("div");
tabVozes.id = "tab-vozes";
workspace.appendChild(tabVozes);

const ls = { banido_tour_visto: "1", banido_dicas_vistas: "[]" };
let scheduled = [];
let moCallbacks = [];
const sandbox = {
    console,
    Math,
    Number,
    String,
    Boolean,
    Array,
    Object,
    Set,
    Map,
    WeakMap,
    JSON,
    setTimeout(fn) { scheduled.push(fn); return scheduled.length; },
    clearTimeout() {},
    MutationObserver: class {
        constructor(cb) { this.cb = cb; moCallbacks.push(cb); }
        observe() {}
    },
    localStorage: {
        getItem: (k) => (Object.hasOwn(ls, k) ? ls[k] : null),
        setItem: (k, v) => { ls[k] = String(v); },
    },
    document,
    window,
};

vm.runInNewContext(UTILS_SRC + "\n" + TOUR_SRC, sandbox);

document._dispatchDomContentLoaded();
for (const cb of moCallbacks) cb([]);
while (scheduled.length) scheduled.shift()();

const dicaCard = document.getElementById("dica-card");
assert.ok(dicaCard, "#dica-card deve ser exibido na tela de vozes");
const okBtn = dicaCard.querySelector("button");
okBtn.focus();
assert.strictEqual(document.activeElement, okBtn);
okBtn.click();

assert.strictEqual(document.getElementById("dica-card"), null);
assert.notStrictEqual(document.activeElement, document.body, "Foco não pode cair em BODY ao dispensar dica");
assert.strictEqual(document.activeElement, tabBtn, "Foco deve mover para a aba ativa");

console.log(JSON.stringify({ ok: true, focusedId: document.activeElement.id }));
"""
    )
    out = _run_node_json(script)
    assert out["ok"] is True


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_setup_pular_configuracao_move_foco_para_visao_geral():
    utils_js = (STATIC_DIR / "js" / "utils.js").read_text(encoding="utf-8")
    setup_js = (STATIC_DIR / "setup.js").read_text(encoding="utf-8")
    script = (
        f"const UTILS_SRC = {json.dumps(utils_js)};\n"
        f"const SETUP_SRC = {json.dumps(setup_js)};\n"
        + MINI_DOM_JS
        + r"""
const vm = require("vm");
const assert = require("assert");

const { document, window } = createMiniDom();

const contentPanel = document.createElement("div");
contentPanel.id = "content-panel";
contentPanel.setAttribute("tabindex", "-1");
document.body.appendChild(contentPanel);

const emptyState = document.createElement("div");
emptyState.id = "empty-state";
contentPanel.appendChild(emptyState);

const welcomeLead = document.createElement("p");
welcomeLead.id = "welcome-lead";
emptyState.appendChild(welcomeLead);

const inlineLead = document.createElement("p");
inlineLead.id = "setup-inline-lead";
inlineLead.hidden = true;
emptyState.appendChild(inlineLead);

const setupInlineCard = document.createElement("section");
setupInlineCard.id = "setup-inline-card";
setupInlineCard.hidden = true;
emptyState.appendChild(setupInlineCard);

const howSteps = document.createElement("div");
howSteps.id = "how-steps";
emptyState.appendChild(howSteps);

const setupCheck = document.createElement("section");
setupCheck.id = "setup-check";
setupCheck.className = "setup-check";
emptyState.appendChild(setupCheck);

const recheckBtn = document.createElement("button");
recheckBtn.id = "btn-setup-recheck";
setupCheck.appendChild(recheckBtn);

const sandbox = {
    console,
    Math,
    Number,
    String,
    Boolean,
    Array,
    Object,
    Set,
    Map,
    WeakMap,
    JSON,
    Promise,
    document,
    window,
    formatApiError: (e) => String(e?.message || e),
    apiJson: async (url) => {
        if (url === "/api/setup") {
            return {
                needs_setup: true,
                obs_dir: "",
                host_name: "",
                group_name: "",
                has_google_api_key: false,
                can_pick_folder: false,
            };
        }
        return {};
    },
};

vm.runInNewContext(UTILS_SRC + "\n" + SETUP_SRC, sandbox);

(async () => {
    document._dispatchDomContentLoaded();
    await new Promise(r => setImmediate(r));

    assert.strictEqual(setupInlineCard.hidden, false, "#setup-inline-card deve estar visível");
    assert.strictEqual(setupCheck.hidden, true, "#setup-check deve iniciar oculto durante setup");

    const skipBtn = document.getElementById("setup-inline-skip");
    assert.ok(skipBtn, "#setup-inline-skip deve existir");
    skipBtn.focus();
    assert.strictEqual(document.activeElement, skipBtn);
    skipBtn.click();
    await new Promise(r => setImmediate(r));
    await new Promise(r => setImmediate(r));

    assert.strictEqual(setupInlineCard.hidden, true);
    assert.strictEqual(setupCheck.hidden, false);
    assert.notStrictEqual(document.activeElement, document.body, "Foco não pode cair em BODY ao pular configuração");
    assert.strictEqual(document.activeElement, recheckBtn, "Foco deve mover para #btn-setup-recheck");

    console.log(JSON.stringify({ ok: true, focusedId: document.activeElement.id }));
})().catch(err => {
    console.error(err);
    process.exit(1);
});
"""
    )
    out = _run_node_json(script)
    assert out["ok"] is True


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_transcript_edit_desfazer_lote_preserva_foco():
    utils_js = (STATIC_DIR / "js" / "utils.js").read_text(encoding="utf-8")
    transcript_js = (STATIC_DIR / "js" / "transcript_edit.js").read_text(encoding="utf-8")
    script = (
        f"const UTILS_SRC = {json.dumps(utils_js)};\n"
        f"const TRANSCRIPT_SRC = {json.dumps(transcript_js)};\n"
        + MINI_DOM_JS
        + r"""
const vm = require("vm");
const assert = require("assert");

const { document, window } = createMiniDom();

const searchInput = document.createElement("input");
searchInput.id = "transcript-search-input";
document.body.appendChild(searchInput);

const toggleReplaceBtn = document.createElement("button");
toggleReplaceBtn.id = "btn-toggle-transcript-replace";
document.body.appendChild(toggleReplaceBtn);

const strip = document.createElement("div");
strip.id = "transcript-feedback-strip";
document.body.appendChild(strip);

const glossaryEl = document.createElement("div");
glossaryEl.id = "glossary-suggestions";
glossaryEl.style.display = "none";
strip.appendChild(glossaryEl);

const undoBtn = document.createElement("button");
undoBtn.id = "btn-transcript-undo-batch";
strip.appendChild(undoBtn);

const sandbox = {
    console,
    Math,
    Number,
    String,
    Boolean,
    Array,
    Object,
    Set,
    Map,
    WeakMap,
    JSON,
    Promise,
    document,
    window,
    activeVideoId: 1,
    activeSegments: [{ start: 1, end: 3, text: "olá", speaker: "Host" }],
    allVideos: [{ id: 1, data: {} }],
    formatApiError: (e) => String(e?.message || e),
    renderTranscriptResults() {},
    updateTranscriptSegmentIndex() {},
    apiJson: async () => ({ edits: {}, updated_segments: [], glossary_suggestions: [], restored_segments: 1 }),
};

vm.runInNewContext(UTILS_SRC + "\n" + TRANSCRIPT_SRC, sandbox);

(async () => {
    // Caso 1: com sugestão de glossário visível -> foco vai para o botão de glossário
    const glossBtn = document.createElement("button");
    glossBtn.textContent = 'Adicionar "termo" ao glossário';
    glossaryEl.appendChild(glossBtn);
    glossaryEl.style.display = "flex";
    undoBtn.hidden = false;
    strip.hidden = false;

    undoBtn.focus();
    assert.strictEqual(document.activeElement, undoBtn);
    sandbox.syncTranscriptFeedbackStrip();
    assert.strictEqual(undoBtn.hidden, true);
    assert.strictEqual(document.activeElement, glossBtn, "Foco deve mover para #glossary-suggestions button");

    // Caso 2: sem sugestão de glossário -> foco vai para #transcript-search-input
    glossaryEl.replaceChildren();
    undoBtn.hidden = false;
    strip.hidden = false;
    undoBtn.focus();
    assert.strictEqual(document.activeElement, undoBtn);
    sandbox.syncTranscriptFeedbackStrip();
    assert.strictEqual(undoBtn.hidden, true);
    assert.strictEqual(strip.hidden, true);
    assert.strictEqual(document.activeElement, searchInput, "Foco deve mover para #transcript-search-input");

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
def test_fila_render_queue_preserva_foco_ao_remover_item():
    utils_js = (STATIC_DIR / "js" / "utils.js").read_text(encoding="utf-8")
    fila_js = (STATIC_DIR / "fila.js").read_text(encoding="utf-8")
    script = (
        f"const UTILS_SRC = {json.dumps(utils_js)};\n"
        f"const FILA_SRC = {json.dumps(fila_js)};\n"
        + MINI_DOM_JS
        + r"""
const vm = require("vm");
const assert = require("assert");

const { document, window } = createMiniDom();

const hostWrap = document.createElement("div");
const hostBtn = document.createElement("button");
hostBtn.id = "btn-open-history";
hostWrap.appendChild(hostBtn);
document.body.appendChild(hostWrap);

let queueSnap = {
    items: [
        { id: 10, video_id: 100, filename: "video_a.mkv", status: "waiting" },
        { id: 20, video_id: 200, filename: "video_b.mkv", status: "waiting" },
    ],
    settings: {},
    pending_power: null,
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
    Map,
    WeakMap,
    JSON,
    Promise,
    setTimeout: () => 1,
    clearTimeout() {},
    HTMLDialogElement: { prototype: {} },
    document,
    window,
    allVideos: [{ id: 300, filename: "video_c.mkv", status: "unprocessed" }],
    formatApiError: (e) => String(e?.message || e),
    showInlineFeedback() {},
    showToast() {},
    dismissToast() {},
    confirmDialog: async () => true,
    openDialogModal(d) { d.open = true; },
    closeDialog(d) { d.open = false; },
    createLabeledField({ id, control }) {
        if (id) control.id = id;
        return { wrapper: control };
    },
    apiJson: async (url) => {
        if (url === "/api/queue") return queueSnap;
        if (url === "/api/queue/remove/10") {
            queueSnap = {
                ...queueSnap,
                items: [{ id: 20, video_id: 200, filename: "video_b.mkv", status: "waiting" }],
            };
            return queueSnap;
        }
        if (url === "/api/queue/remove/20") {
            queueSnap = { ...queueSnap, items: [] };
            return queueSnap;
        }
        return queueSnap;
    },
};

vm.runInNewContext(UTILS_SRC + "\n" + FILA_SRC, sandbox);

(async () => {
    document._dispatchDomContentLoaded();
    document.getElementById("btn-open-fila").click();
    await new Promise(r => setImmediate(r));

    const box = document.getElementById("fila-items");
    const item10 = box.querySelector('.fila-item[data-item-id="10"]');
    assert.ok(item10, ".fila-item deve expor data-item-id");

    // 1. Remove o item 10 -> foco move para o botão remover do item vizinho (20)
    const remove10 = box.querySelector('button[data-remove="10"]');
    remove10.focus();
    assert.strictEqual(document.activeElement, remove10);
    // Simula clique delegado em #fila-items
    for (const fn of (box._listeners.click || [])) {
        fn({ target: remove10, preventDefault() {}, stopPropagation() {} });
    }
    await new Promise(r => setImmediate(r));
    await new Promise(r => setImmediate(r));

    assert.notStrictEqual(document.activeElement, document.body, "Foco não pode cair em BODY ao remover item da fila");
    assert.strictEqual(document.activeElement.getAttribute("data-remove"), "20");

    // 2. Remove o último item (20) -> foco move para #fila-add (ou #fila-videos input)
    const remove20 = box.querySelector('button[data-remove="20"]');
    remove20.focus();
    for (const fn of (box._listeners.click || [])) {
        fn({ target: remove20, preventDefault() {}, stopPropagation() {} });
    }
    await new Promise(r => setImmediate(r));
    await new Promise(r => setImmediate(r));

    assert.notStrictEqual(document.activeElement, document.body, "Foco não pode cair em BODY quando a fila esvazia");
    assert.ok(
        document.activeElement.id === "fila-add" || document.activeElement.tagName === "INPUT",
        `Fallback esperado #fila-add ou input em #fila-videos, obtido: ${document.activeElement.tagName}#${document.activeElement.id}`,
    );

    console.log(JSON.stringify({ ok: true }));
})().catch(err => {
    console.error(err);
    process.exit(1);
});
"""
    )
    out = _run_node_json(script)
    assert out["ok"] is True
