"""Testes de regressão para o rodapé compacto, fila na barra superior e menu único de ferramentas."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC_DIR = Path(__file__).resolve().parent.parent / "app" / "static"
INDEX_HTML = STATIC_DIR / "index.html"
STYLE_CSS = STATIC_DIR / "style.css"
UPDATER_CSS = STATIC_DIR / "updater.css"
TOUR_JS = STATIC_DIR / "tour.js"


def test_index_html_rodape_compacto_sem_duplicatas_e_com_slots():
    html = INDEX_HTML.read_text(encoding="utf-8")

    # Controles redundantes removidos da barra lateral
    for removed in (
        'id="btn-open-history"',
        'id="btn-rebuild-voice-bank-sidebar"',
        'id="btn-open-voice-cleanup-sidebar"',
        'class="sidebar-batch"',
    ):
        assert removed not in html, f"{removed} não deveria mais existir em index.html"

    # Entradas canônicas preservadas na barra superior e na aba Vozes
    assert 'id="topbar-actions"' in html
    assert 'id="btn-topbar-history"' in html
    assert 'id="btn-rebuild-voice-bank"' in html
    assert 'id="btn-open-voice-cleanup"' in html

    # Estrutura de duas linhas e menu popover nativo no rodapé
    assert 'class="sidebar-footer-actions"' in html
    assert 'id="btn-open-settings"' in html
    assert 'id="btn-sidebar-tools"' in html
    assert 'popovertarget="sidebar-tools-menu"' in html
    assert 'aria-expanded="false"' in html
    assert 'id="sidebar-tools-menu"' in html
    assert 'popover="auto"' in html
    assert 'role="menu"' in html
    assert 'id="btn-normalize-batch"' in html
    assert 'id="batch-audio-status"' in html
    assert 'id="sidebar-tool-slot-obs"' in html
    assert 'id="sidebar-tool-slot-tour"' in html
    assert 'id="sidebar-tool-slot-diagnostics"' in html
    assert 'id="sidebar-footer-version"' in html

    # Ordem determinística dos slots dentro de #sidebar-tools-menu
    idx_norm = html.index('id="btn-normalize-batch"')
    idx_obs = html.index('id="sidebar-tool-slot-obs"')
    idx_tour = html.index('id="sidebar-tool-slot-tour"')
    idx_diag = html.index('id="sidebar-tool-slot-diagnostics"')
    assert idx_norm < idx_obs < idx_tour < idx_diag


def test_updater_css_e_tour_js_sem_margem_extra_nem_settimeout_de_montagem():
    updater_css = UPDATER_CSS.read_text(encoding="utf-8")
    match = re.search(r"\.upd-version-btn\s*\{([^}]*)\}", updater_css, re.DOTALL)
    assert match is not None, "Bloco .upd-version-btn não encontrado em updater.css"
    assert "margin-top" not in match.group(1), ".upd-version-btn não deve aplicar margin-top extra"

    tour_js = TOUR_JS.read_text(encoding="utf-8")
    assert "setTimeout(botaoReabrir" not in tour_js, "tour.js não deve atrasar a montagem com setTimeout"


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js não disponível")
def test_montagem_slots_topbar_e_menu_ferramentas_em_ordem_deterministica():
    """Executa fila.js, diagnostics.js, tour.js, obs.js, updater.js e events.js em Node VM."""
    script_paths = {
        "fila": str(STATIC_DIR / "fila.js"),
        "obs": str(STATIC_DIR / "obs.js"),
        "tour": str(STATIC_DIR / "tour.js"),
        "diagnostics": str(STATIC_DIR / "diagnostics.js"),
        "updater": str(STATIC_DIR / "updater.js"),
        "events": str(STATIC_DIR / "js" / "events.js"),
    }

    node_script = f"""
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

const PATHS = {json.dumps(script_paths)};

class FakeClassList {{
    constructor(el) {{
        this._el = el;
        this._set = new Set();
    }}
    _syncFromString(str) {{
        this._set = new Set(String(str || "").split(/\\s+/).filter(Boolean));
    }}
    add(...cls) {{ cls.forEach(c => this._set.add(c)); }}
    remove(...cls) {{ cls.forEach(c => this._set.delete(c)); }}
    toggle(c, force) {{
        if (force === undefined) {{
            if (this._set.has(c)) {{ this._set.delete(c); return false; }}
            this._set.add(c); return true;
        }}
        if (force) this._set.add(c); else this._set.delete(c);
        return Boolean(force);
    }}
    contains(c) {{ return this._set.has(c); }}
    toString() {{ return Array.from(this._set).join(" "); }}
}}

const byId = new Map();

class FakeEl {{
    constructor(tag, id = "") {{
        this.tagName = tag.toUpperCase();
        this._id = "";
        this._className = "";
        this.classList = new FakeClassList(this);
        this.children = [];
        this.parentNode = null;
        this.parentElement = null;
        this.style = {{}};
        this.attrs = new Map();
        this.listeners = new Map();
        this.textContent = "";
        this._innerHTML = "";
        this.disabled = false;
        this.hidden = false;
        this.isConnected = true;
        this._popoverOpen = false;
        if (id) this.id = id;
    }}
    get innerHTML() {{ return this._innerHTML; }}
    set innerHTML(val) {{
        this._innerHTML = String(val || "");
        const re = /id="([^"]+)"/g;
        let m;
        while ((m = re.exec(this._innerHTML)) !== null) {{
            if (!byId.has(m[1])) {{
                const child = new FakeEl("span", m[1]);
                this.appendChild(child);
            }}
        }}
    }}
    get id() {{ return this._id; }}
    set id(val) {{
        if (this._id && byId.get(this._id) === this) byId.delete(this._id);
        this._id = String(val || "");
        if (this._id) byId.set(this._id, this);
    }}
    get className() {{ return this.classList.toString(); }}
    set className(val) {{ this.classList._syncFromString(val); }}
    get firstChild() {{ return this.children[0] || null; }}
    get nextSibling() {{
        if (!this.parentNode) return null;
        const i = this.parentNode.children.indexOf(this);
        return i >= 0 && i + 1 < this.parentNode.children.length ? this.parentNode.children[i + 1] : null;
    }}
    appendChild(child) {{
        if (child.parentNode) {{
            const idx = child.parentNode.children.indexOf(child);
            if (idx >= 0) child.parentNode.children.splice(idx, 1);
        }}
        child.parentNode = this;
        child.parentElement = this;
        this.children.push(child);
        return child;
    }}
    insertBefore(child, ref) {{
        if (!ref) return this.appendChild(child);
        const idx = this.children.indexOf(ref);
        if (idx < 0) return this.appendChild(child);
        child.parentNode = this;
        child.parentElement = this;
        this.children.splice(idx, 0, child);
        return child;
    }}
    setAttribute(k, v) {{ this.attrs.set(k, String(v)); }}
    getAttribute(k) {{ return this.attrs.has(k) ? this.attrs.get(k) : null; }}
    addEventListener(type, fn) {{
        if (!this.listeners.has(type)) this.listeners.set(type, []);
        this.listeners.get(type).push(fn);
    }}
    dispatchEvent(ev) {{
        const list = this.listeners.get(ev.type) || [];
        for (const fn of list) fn(ev);
        return true;
    }}
    contains(other) {{
        if (other === this) return true;
        return this.children.some(c => c.contains(other));
    }}
    closest(sel) {{
        if (sel === '[role="menuitem"]' && this.getAttribute("role") === "menuitem") return this;
        return this.parentNode && typeof this.parentNode.closest === "function" ? this.parentNode.closest(sel) : null;
    }}
    querySelector(sel) {{
        if (sel.startsWith("#")) return byId.get(sel.slice(1)) || null;
        return null;
    }}
    querySelectorAll(sel) {{
        const out = [];
        const walk = (node) => {{
            for (const c of node.children) {{
                if (sel === '[role="menuitem"]' && c.getAttribute("role") === "menuitem") out.push(c);
                walk(c);
            }}
        }};
        walk(this);
        return out;
    }}
    matches(sel) {{
        if (sel === ":popover-open") return this._popoverOpen;
        return false;
    }}
    showPopover() {{
        this._popoverOpen = true;
        this.dispatchEvent({{ type: "toggle", newState: "open" }});
    }}
    hidePopover() {{
        this._popoverOpen = false;
        this.dispatchEvent({{ type: "toggle", newState: "closed" }});
    }}
    getBoundingClientRect() {{
        return {{ left: 160, right: 300, top: 640, bottom: 670, width: 140, height: 30 }};
    }}
    focus() {{ document.activeElement = this; }}
}}

const body = new FakeEl("body");
const mainContent = new FakeEl("main");
mainContent.className = "main-content";
const topbarActions = new FakeEl("div", "topbar-actions");
const btnTopbarHistory = new FakeEl("button", "btn-topbar-history");
btnTopbarHistory.className = "btn-secondary btn-sm";
topbarActions.appendChild(btnTopbarHistory);
mainContent.appendChild(topbarActions);
body.appendChild(mainContent);

const sidebarFooter = new FakeEl("div");
sidebarFooter.className = "sidebar-footer";
const btnSettings = new FakeEl("button", "btn-open-settings");
const btnTools = new FakeEl("button", "btn-sidebar-tools");
btnTools.setAttribute("aria-expanded", "false");
const toolsMenu = new FakeEl("div", "sidebar-tools-menu");
toolsMenu.setAttribute("popover", "auto");
toolsMenu.setAttribute("role", "menu");
const btnNormalize = new FakeEl("button", "btn-normalize-batch");
btnNormalize.setAttribute("role", "menuitem");
const slotObs = new FakeEl("div", "sidebar-tool-slot-obs");
const slotTour = new FakeEl("div", "sidebar-tool-slot-tour");
const slotDiag = new FakeEl("div", "sidebar-tool-slot-diagnostics");
toolsMenu.appendChild(btnNormalize);
toolsMenu.appendChild(slotObs);
toolsMenu.appendChild(slotTour);
toolsMenu.appendChild(slotDiag);

const versionSlot = new FakeEl("div", "sidebar-footer-version");
sidebarFooter.appendChild(btnSettings);
sidebarFooter.appendChild(btnTools);
sidebarFooter.appendChild(toolsMenu);
sidebarFooter.appendChild(versionSlot);
body.appendChild(sidebarFooter);

const docListeners = new Map();
const document = {{
    body,
    hidden: false,
    activeElement: null,
    getElementById(id) {{ return byId.get(id) || null; }},
    createElement(tag) {{ return new FakeEl(tag); }},
    querySelector(sel) {{
        if (sel === ".sidebar-footer") return sidebarFooter;
        if (sel === ".main-content") return mainContent;
        return null;
    }},
    querySelectorAll() {{ return []; }},
    addEventListener(type, fn) {{
        if (!docListeners.has(type)) docListeners.set(type, []);
        docListeners.get(type).push(fn);
    }},
    dispatchEvent(ev) {{
        for (const fn of (docListeners.get(ev.type) || [])) fn(ev);
    }},
}};

const ctx = {{
    console,
    document,
    window: {{ innerWidth: 1366, innerHeight: 768, addEventListener() {{}}, location: {{ reload() {{}} }} }},
    HTMLElement: {{ prototype: {{ popover: null }} }},
    localStorage: {{ getItem() {{ return "1"; }}, setItem() {{}} }},
    sessionStorage: {{ getItem() {{ return null; }}, setItem() {{}}, removeItem() {{}} }},
    MutationObserver: class {{ observe() {{}} disconnect() {{}} }},
    setTimeout: () => 0,
    clearTimeout: () => {{}},
    setInterval: () => 0,
    clearInterval: () => {{}},
    apiJson: async () => ({{ items: [], paused: false, update_available: false }}),
    fetch: async () => ({{ ok: true, json: async () => ({{}}) }}),
    supportsPopover: () => true,
    openDialogModal: () => {{}},
    closeDialog: () => {{}},
    showToast: () => {{}},
    showInlineFeedback: () => {{}},
    formatApiError: (e) => String(e),
    escapeHtml: (s) => String(s),
}};
ctx.globalThis = ctx;
vm.createContext(ctx);

// Carregar intencionalmente em ordem inversa (diagnostics -> tour -> obs -> fila -> updater)
// para comprovar que a ordem dos itens no menu é determinística e independe da ordem de carga.
for (const key of ["diagnostics", "tour", "obs", "fila", "updater", "events"]) {{
    vm.runInContext(fs.readFileSync(PATHS[key], "utf8"), ctx, {{ filename: PATHS[key] }});
}}

document.dispatchEvent({{ type: "DOMContentLoaded" }});
vm.runInContext("_setupSidebarToolsMenu()", ctx);

// 1. #btn-open-fila na barra superior antes de #btn-topbar-history
const filaBtn = byId.get("btn-open-fila");
assert(filaBtn, "#btn-open-fila deve ser montado");
assert.strictEqual(filaBtn.parentNode, topbarActions, "#btn-open-fila deve ficar dentro de #topbar-actions");
assert.strictEqual(topbarActions.children[0].id, "btn-open-fila");
assert.strictEqual(topbarActions.children[1].id, "btn-topbar-history");
assert(filaBtn.className.includes("btn-secondary"), "#btn-open-fila deve usar estilo da barra superior");

// 2. Ordem determinística no #sidebar-tools-menu
const menuItemIds = toolsMenu.querySelectorAll('[role="menuitem"]').map(el => el.id);
assert.deepStrictEqual(
    menuItemIds,
    ["btn-normalize-batch", "btn-open-obs", "btn-tour-de-novo", "btn-open-diagnostics"],
    "Ordem dos itens em #sidebar-tools-menu divergente"
);

// 3. #upd-version-btn no slot #sidebar-footer-version
const updBtn = byId.get("upd-version-btn");
assert(updBtn, "#upd-version-btn deve ser montado");
assert.strictEqual(updBtn.parentNode, versionSlot, "#upd-version-btn deve ficar em #sidebar-footer-version");

// 4. Nenhum botão do rodapé ou menu com marginTop inline extra
for (const id of ["btn-open-settings", "btn-sidebar-tools", "btn-normalize-batch", "btn-open-obs", "btn-tour-de-novo", "btn-open-diagnostics", "upd-version-btn"]) {{
    const el = byId.get(id);
    assert(el, `Elemento ${{id}} ausente`);
    assert(!el.style.marginTop, `${{id}} não deve definir style.marginTop inline`);
}}

// 5. Sincronização de aria-expanded ao abrir/fechar o popover e fechamento ao clicar item
toolsMenu.showPopover();
assert.strictEqual(btnTools.getAttribute("aria-expanded"), "true");
toolsMenu.dispatchEvent({{ type: "click", target: byId.get("btn-open-obs") }});
assert.strictEqual(btnTools.getAttribute("aria-expanded"), "false");

console.log("OK");
"""
    res = subprocess.run(
        ["node"],
        input=node_script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    assert res.returncode == 0, f"Falha no teste Node VM:\nSTDOUT: {res.stdout}\nSTDERR: {res.stderr}"
    assert "OK" in res.stdout
