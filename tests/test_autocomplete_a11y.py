"""Verificações automatizadas WCAG 2.2 SC 1.3.5 (Identify Input Purpose) e técnica H98.

Valida o utilitário compartilhado ``resolveAutocompleteToken`` em ``app/static/js/utils.js`` e sua
aplicação nos formulários de configuração inicial (``app/static/setup.js``) e configurações
avançadas (``app/static/env-settings.js``).
"""

import functools
import http.server
import json
import re
import subprocess
import threading
from pathlib import Path

import pytest

from app import env_settings

STATIC_DIR = Path(__file__).resolve().parent.parent / "app" / "static"


def _iniciar_servidor_estatico():
    env_payload = env_settings.describe(
        {
            "BANIDO_OBS_DIR": "C:/Videos/OBS",
            "BANIDO_CLIPS_DIR": "C:/Videos/Cortes",
            "BANIDO_VOICE_BANK_DIR": "C:/Banido/vozes",
            "BANIDO_MODELS_DIR": "C:/Banido/modelos",
            "BANIDO_TEMP_DIR": "",
        }
    )
    env_payload["can_pick_folder"] = False
    env_payload["restart_supported"] = False
    env_bytes = json.dumps(env_payload).encode("utf-8")

    setup_bytes = json.dumps(
        {
            "needs_setup": True,
            "obs_dir": "",
            "host_name": "Host",
            "group_name": "Banido Studio",
            "has_google_api_key": False,
            "can_pick_folder": False,
        }
    ).encode("utf-8")

    class Handler(http.server.SimpleHTTPRequestHandler):
        def do_GET(self):
            caminho = self.path.split("?", 1)[0]
            if caminho == "/":
                self.path = "/index.html"
                return super().do_GET()
            if caminho.startswith("/static/"):
                self.path = caminho[len("/static") :]
                return super().do_GET()
            if caminho.startswith("/api/"):
                if caminho == "/api/setup":
                    corpo = setup_bytes
                elif caminho == "/api/env-settings":
                    corpo = env_bytes
                elif caminho == "/api/setup/check":
                    corpo = b'{"items": [], "errors": 0, "ready": true}'
                elif caminho == "/api/videos":
                    corpo = b'{"videos": []}'
                elif caminho == "/api/settings":
                    corpo = b'{"theme": "dark", "separate_tracks_default": true}'
                else:
                    corpo = b"{}"
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(corpo)))
                self.end_headers()
                self.wfile.write(corpo)
                return
            self.send_error(404)

        def log_message(self, format, *args):  # noqa: A002
            pass

    handler = functools.partial(Handler, directory=str(STATIC_DIR))
    servidor = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=servidor.serve_forever, daemon=True)
    thread.start()
    return servidor, thread


def test_contrato_scripts_autocomplete():
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    utils_js = (STATIC_DIR / "js" / "utils.js").read_text(encoding="utf-8")
    setup_js = (STATIC_DIR / "setup.js").read_text(encoding="utf-8")
    env_js = (STATIC_DIR / "env-settings.js").read_text(encoding="utf-8")

    assert html.index("/static/js/utils.js") < html.index("/static/setup.js")
    assert html.index("/static/js/utils.js") < html.index("/static/env-settings.js")

    assert "function resolveAutocompleteToken(" in utils_js
    assert "resolveAutocompleteToken(" in setup_js
    assert "resolveAutocompleteToken(" in env_js


def test_resolve_autocomplete_token_valida_tokens_h98_e_fallback():
    utils_js = (STATIC_DIR / "js" / "utils.js").read_text(encoding="utf-8")
    script = (
        utils_js
        + r"""
const assert = require("assert");

assert.strictEqual(resolveAutocompleteToken("name"), "name");
assert.strictEqual(resolveAutocompleteToken("  NAME  "), "name");
assert.strictEqual(resolveAutocompleteToken("given-name"), "given-name");
assert.strictEqual(resolveAutocompleteToken("email"), "email");
assert.strictEqual(resolveAutocompleteToken("off"), "off");
assert.strictEqual(resolveAutocompleteToken("on"), "on");

// Falha comum F107: valores inválidos, ausentes ou maliciosos caem em "off"
assert.strictEqual(resolveAutocompleteToken(""), "off");
assert.strictEqual(resolveAutocompleteToken("   "), "off");
assert.strictEqual(resolveAutocompleteToken(null), "off");
assert.strictEqual(resolveAutocompleteToken(undefined), "off");
assert.strictEqual(resolveAutocompleteToken(123), "off");
assert.strictEqual(resolveAutocompleteToken("host"), "off");
assert.strictEqual(resolveAutocompleteToken("invalid-token"), "off");
assert.strictEqual(resolveAutocompleteToken('name" onclick="alert(1)'), "off");
console.log("OK");
"""
    )
    res = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", check=False)
    assert res.returncode == 0, f"Node falhou:\nstdout={res.stdout}\nstderr={res.stderr}"
    assert "OK" in res.stdout


def test_setup_e_env_settings_renderizam_autocomplete_correto_em_node():
    utils_js = (STATIC_DIR / "js" / "utils.js").read_text(encoding="utf-8")
    setup_js = (STATIC_DIR / "setup.js").read_text(encoding="utf-8")
    env_js = (STATIC_DIR / "env-settings.js").read_text(encoding="utf-8")

    # Expõe buildModal no escopo de teste sem alterar o arquivo de produção
    setup_testable = setup_js.replace(
        '    document.addEventListener("DOMContentLoaded",',
        '    global.__testBuildSetupModal = buildModal;\n    document.addEventListener("DOMContentLoaded",',
        1,
    )

    script = (
        r"""
const assert = require("assert");
const docListeners = {};
const byId = new Map();

class StubEl {
    constructor(tag, id = "") {
        this.tagName = tag.toUpperCase();
        this._id = id;
        this.innerHTML = "";
        this.textContent = "";
        this.value = "";
        this.placeholder = "";
        this.hidden = false;
        this.disabled = false;
        this.attributes = {};
        this.classList = { add() {}, remove() {} };
        if (id) byId.set(id, this);
    }
    get id() { return this._id; }
    set id(v) {
        this._id = String(v || "");
        if (this._id) byId.set(this._id, this);
    }
    setAttribute(k, v) { this.attributes[k] = String(v); }
    addEventListener() {}
}

const inlineCard = new StubEl("div", "setup-inline-card");
const envBody = new StubEl("div", "env-body");
let appendedModal = null;

global.window = {};
global.document = {
    body: {
        appendChild(el) {
            appendedModal = el;
            if (el.id) byId.set(el.id, el);
            return el;
        },
    },
    createElement(tag) { return new StubEl(tag); },
    getElementById(id) {
        if (byId.has(id)) return byId.get(id);
        if (id === "setup-modal") return null;
        if (id === "setup-inline-form" && !inlineCard.innerHTML) return null;
        return new StubEl("div", id);
    },
    addEventListener(type, fn) {
        if (!docListeners[type]) docListeners[type] = [];
        docListeners[type].push(fn);
    },
    querySelector() { return null; },
    querySelectorAll() { return []; },
};
global.showInlineFeedback = () => {};
global.apiJson = async (url) => {
    if (url === "/api/setup") {
        return {
            needs_setup: true,
            obs_dir: "",
            host_name: "Matheus",
            group_name: "Banido Studio",
            has_google_api_key: false,
            can_pick_folder: false,
        };
    }
    if (url === "/api/env-settings") {
        return {
            can_pick_folder: false,
            fields: [
                { key: "BANIDO_HOST_NAME", label: "Seu nome nas falas", kind: "text", group: "Identidade", default: "Host", autocomplete: "name" },
                { key: "BANIDO_GROUP_NAME", label: "Nome do canal", kind: "text", group: "Identidade", default: "Banido", autocomplete: "off" },
                { key: "BANIDO_OBS_DIR", label: "OBS", kind: "folder", group: "Pastas", default: "", autocomplete: "name" },
                { key: "BANIDO_CUSTOM", label: "Invalido", kind: "text", group: "Identidade", default: "", autocomplete: "token-invalido" },
                { key: "BANIDO_MAX_MOSAICS", label: "Mosaicos", kind: "number", group: "Mosaicos", default: "12", minimum: 1, maximum: 30, integer: true, autocomplete: "off" },
            ],
            values: {
                BANIDO_HOST_NAME: "Matheus",
                BANIDO_GROUP_NAME: "Banido Studio",
                BANIDO_OBS_DIR: "C:/OBS",
                BANIDO_CUSTOM: "",
                BANIDO_MAX_MOSAICS: "12",
            },
        };
    }
    return {};
};
"""
        + utils_js
        + "\n"
        + setup_testable
        + "\n"
        + env_js
        + r"""
(async () => {
    for (const fn of docListeners["DOMContentLoaded"] || []) {
        await fn();
    }
    global.__testBuildSetupModal();
    await window.BanidoEnvSettings.load();

    console.log(JSON.stringify({
        inlineHtml: inlineCard.innerHTML,
        modalHtml: appendedModal ? appendedModal.innerHTML : "",
        envHtml: envBody.innerHTML,
    }));
})();
"""
    )
    res = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", check=False)
    assert res.returncode == 0, f"Node falhou:\nstdout={res.stdout}\nstderr={res.stderr}"
    data = json.loads(res.stdout)

    def _extract_autocomplete(html_snippet: str, element_id: str) -> str | None:
        m = re.search(rf'<input\b[^>]*\bid="{re.escape(element_id)}"[^>]*>', html_snippet)
        assert m, f"Input #{element_id} não encontrado no HTML renderizado"
        ac = re.search(r'\bautocomplete="([^"]*)"', m.group(0))
        return ac.group(1) if ac else None

    # Cartão inline de onboarding
    assert _extract_autocomplete(data["inlineHtml"], "setup-inline-host") == "name"
    assert _extract_autocomplete(data["inlineHtml"], "setup-inline-obs") == "off"
    assert _extract_autocomplete(data["inlineHtml"], "setup-inline-key") == "off"

    # Modal de configuração inicial
    assert _extract_autocomplete(data["modalHtml"], "setup-host") == "name"
    assert _extract_autocomplete(data["modalHtml"], "setup-obs") == "off"
    assert _extract_autocomplete(data["modalHtml"], "setup-key") == "off"

    # Configurações avançadas (env-settings)
    assert _extract_autocomplete(data["envHtml"], "env-BANIDO_HOST_NAME") == "name"
    assert _extract_autocomplete(data["envHtml"], "env-BANIDO_GROUP_NAME") == "off"
    # Pasta nunca herda autocomplete diferente de "off"
    assert _extract_autocomplete(data["envHtml"], "env-BANIDO_OBS_DIR") == "off"
    # Token inválido cai com segurança em "off" (evita F107)
    assert _extract_autocomplete(data["envHtml"], "env-BANIDO_CUSTOM") == "off"
    assert _extract_autocomplete(data["envHtml"], "env-BANIDO_MAX_MOSAICS") == "off"


def test_autocomplete_no_dom_renderizado_com_playwright():
    playwright_sync = pytest.importorskip("playwright.sync_api")

    servidor, thread = _iniciar_servidor_estatico()
    porta = servidor.server_address[1]
    try:
        with playwright_sync.sync_playwright() as p:
            try:
                browser = p.chromium.launch()
            except Exception as exc:
                pytest.skip(f"Chromium do Playwright indisponível: {exc}")
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                page.add_init_script(
                    """() => {
                        window.localStorage.setItem("banido_tour_visto", "1");
                        window.localStorage.setItem(
                            "banido_dicas_vistas",
                            JSON.stringify(["inicio", "processar", "vozes", "publicar"])
                        );
                    }"""
                )
                page.goto(f"http://127.0.0.1:{porta}/", wait_until="networkidle")
                page.wait_for_selector("#setup-inline-host")

                inline_attrs = page.evaluate(
                    """() => ({
                        host: document.getElementById("setup-inline-host")?.getAttribute("autocomplete"),
                        obs: document.getElementById("setup-inline-obs")?.getAttribute("autocomplete"),
                        key: document.getElementById("setup-inline-key")?.getAttribute("autocomplete"),
                    })"""
                )
                assert inline_attrs == {"host": "name", "obs": "off", "key": "off"}

                # Abre Configurações -> Pastas e Transcrição
                page.click("#btn-open-settings")
                page.click("#settings-tab-btn-env")
                page.wait_for_selector("#env-BANIDO_HOST_NAME")

                env_inputs = page.evaluate(
                    """() => Array.from(document.querySelectorAll("#env-body input")).map(el => ({
                        id: el.id,
                        type: el.type,
                        autocomplete: el.getAttribute("autocomplete"),
                    }))"""
                )
                assert env_inputs, "Nenhum input renderizado em #env-body"
                by_id = {item["id"]: item["autocomplete"] for item in env_inputs}
                assert by_id["env-BANIDO_HOST_NAME"] == "name"
                for input_id, ac_val in by_id.items():
                    if input_id == "env-BANIDO_HOST_NAME":
                        continue
                    assert ac_val == "off", f"#{input_id} deveria ter autocomplete='off', veio {ac_val!r}"
            finally:
                browser.close()
    finally:
        servidor.shutdown()
        servidor.server_close()
        thread.join(timeout=2)
