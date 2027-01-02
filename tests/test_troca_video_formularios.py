"""Testes JS (Node VM) para limpeza de formulários e avisos ao trocar de vídeo e ao importar Claude."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
JS_DIR = REPO_ROOT / "app" / "static" / "js"


def _run_node(script: str) -> dict:
    res = subprocess.run(
        ["node"],
        input=script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert res.returncode == 0, f"Node falhou:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    lines = [line for line in res.stdout.strip().splitlines() if line.strip()]
    return json.loads(lines[-1])


def _build_vm_harness(test_body: str) -> str:
    utils_js = (JS_DIR / "utils.js").read_text(encoding="utf-8")
    highlights_js = (JS_DIR / "highlights.js").read_text(encoding="utf-8")
    processing_js = (JS_DIR / "processing.js").read_text(encoding="utf-8")
    videos_js = (JS_DIR / "videos.js").read_text(encoding="utf-8")

    return f"""
const vm = require("vm");
const assert = require("assert");

class FakeClassList {{
    constructor() {{
        this._set = new Set();
    }}
    add(...items) {{
        for (const item of items) if (item) this._set.add(item);
    }}
    remove(...items) {{
        for (const item of items) this._set.delete(item);
    }}
    toggle(item, force) {{
        if (force === undefined) {{
            if (this._set.has(item)) this._set.delete(item);
            else this._set.add(item);
        }} else if (force) {{
            this._set.add(item);
        }} else {{
            this._set.delete(item);
        }}
    }}
    contains(item) {{
        return this._set.has(item);
    }}
}}

class FakeElement {{
    constructor(tag, id = "") {{
        this.tagName = String(tag || "div").toUpperCase();
        this.id = id;
        this.className = "";
        this.textContent = "";
        this.innerText = "";
        this.innerHTML = "";
        this.value = "";
        this.checked = false;
        this.disabled = false;
        this.hidden = false;
        this.style = {{}};
        this.dataset = {{}};
        this.attrs = {{}};
        this.children = [];
        this.classList = new FakeClassList();
        this.focused = false;
    }}
    setAttribute(k, v) {{
        this.attrs[k] = String(v);
    }}
    getAttribute(k) {{
        return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null;
    }}
    removeAttribute(k) {{
        delete this.attrs[k];
    }}
    addEventListener() {{}}
    focus() {{
        this.focused = true;
    }}
    replaceChildren(...nodes) {{
        this.children = [...nodes];
        this.innerHTML = "";
    }}
    appendChild(node) {{
        this.children.push(node);
        return node;
    }}
    querySelector() {{
        return null;
    }}
    querySelectorAll() {{
        return [];
    }}
    contains() {{
        return false;
    }}
}}

const elements = new Map();
function registerEl(id, tag = "div", props = {{}}) {{
    const el = new FakeElement(tag, id);
    Object.assign(el, props);
    elements.set(id, el);
    return el;
}}

registerEl("empty-state", "div");
registerEl("video-workspace", "div");
registerEl("claude-response-input", "textarea");
registerEl("claude-import-feedback", "p", {{ hidden: true }});
registerEl("btn-import-claude-response", "button", {{ textContent: "2. Aplicar resposta" }});
registerEl("manual-cut-start", "input");
registerEl("manual-cut-end", "input");
registerEl("manual-cut-title", "input");
registerEl("manual-cut-feedback", "p", {{ hidden: true }});
registerEl("btn-manual-cut-export", "button", {{ textContent: "Exportar corte" }});
registerEl("cut-filename-preview", "p");
registerEl("highlights-grid", "div");
registerEl("custom-title-input", "input");
registerEl("custom-game-input", "input");
registerEl("rename-feedback", "p", {{ hidden: true }});
registerEl("btn-apply-rename", "button", {{ textContent: "Renomear arquivo" }});
registerEl("title-regen-status", "p");
registerEl("select-name-pattern", "select", {{ value: "padrao" }});
registerEl("chk-group-subfolder", "input", {{ checked: false }});
registerEl("chk-keep-all-tracks", "input", {{ checked: false }});
registerEl("chk-exact-cut", "input", {{ checked: false }});

const fakeDocument = {{
    hidden: false,
    body: new FakeElement("body"),
    getElementById(id) {{
        return elements.get(id) || null;
    }},
    querySelector(sel) {{
        if (sel && sel.startsWith("#") && !sel.includes(" ")) {{
            return elements.get(sel.slice(1)) || null;
        }}
        return null;
    }},
    querySelectorAll() {{
        return [];
    }},
    createElement(tag) {{
        return new FakeElement(tag);
    }},
    addEventListener() {{}},
}};

const apiCalls = [];
const toasts = [];
let apiHandler = async () => ({{ ok: true }});

const sandbox = {{
    assert,
    console,
    Math,
    Number,
    String,
    Array,
    Object,
    Intl,
    Map,
    WeakMap,
    Set,
    Promise,
    Error,
    setTimeout,
    clearTimeout,
    document: fakeDocument,
    window: {{
        addEventListener() {{}},
        localStorage: {{
            _map: new Map(),
            getItem(k) {{ return this._map.has(k) ? this._map.get(k) : null; }},
            setItem(k, v) {{ this._map.set(k, String(v)); }},
            removeItem(k) {{ this._map.delete(k); }},
        }},
    }},
    localStorage: {{
        _map: new Map(),
        getItem(k) {{ return this._map.has(k) ? this._map.get(k) : null; }},
        setItem(k, v) {{ this._map.set(k, String(v)); }},
        removeItem(k) {{ this._map.delete(k); }},
    }},
    activeVideoId: null,
    activeVideoStatus: null,
    activeVideoLatestJob: undefined,
    isSetupExpandedForCompleted: false,
    isConsoleExpanded: false,
    logsLoadedForVideoId: null,
    shouldAutoSelectResultTab: false,
    lastRawLogText: "",
    pollInterval: null,
    studioConfig: {{ obs_dir: "C:/OBS", clips_dir: "C:/Cortes" }},
    allVideos: [
        {{ id: 1, filename: "2026-04-10 19-00-00 - Overwatch 2.mkv", game_name: "Overwatch 2", session_context: "" }},
        {{ id: 2, filename: "2026-04-12 20-15-00 - Valorant.mkv", game_name: "Valorant", session_context: "" }},
    ],
    apiCalls,
    toasts,
    async apiJson(url, opts) {{
        apiCalls.push({{ url, opts }});
        return await apiHandler(url, opts);
    }},
    setApiHandler(fn) {{
        apiHandler = fn;
    }},
    formatApiError(e) {{
        return (e && e.message) ? e.message : String(e);
    }},
    showToast(msg, opts) {{
        toasts.push({{ msg, opts }});
    }},
    revokeAllPreviewUrls() {{}},
    syncActiveVideoListSelection() {{}},
    syncGameSelectorInput() {{}},
    resetBatchCutState() {{}},
    resetBatchCards() {{}},
    syncActiveBatchCut() {{}},
    refreshTokenEstimate() {{}},
    updateBatchButton() {{}},
    describeCutVerification() {{ return ""; }},
    async loadGameHistory() {{}},
    async loadVideos() {{}},
}};
sandbox.globalThis = sandbox;
sandbox.window.document = fakeDocument;
sandbox.localStorage = sandbox.window.localStorage;

const ctx = vm.createContext(sandbox);
vm.runInContext({json.dumps(utils_js)}, ctx, {{ filename: "utils.js" }});
vm.runInContext({json.dumps(highlights_js)}, ctx, {{ filename: "highlights.js" }});
vm.runInContext({json.dumps(processing_js)}, ctx, {{ filename: "processing.js" }});
vm.runInContext({json.dumps(videos_js)}, ctx, {{ filename: "videos.js" }});

// Stub de detalhes/logs/toasts para isolar o teste e evitar timers de 5s
vm.runInContext(`
const fetchDetailsCalls = [];
showToast = function(msg, opts) {{
    toasts.push({{ msg, opts }});
}};
fetchVideoDetails = async function(videoId) {{
    fetchDetailsCalls.push(videoId);
    if (videoId === 2) {{
        renderHighlights(2, []);
    }}
}};
fetchVideoLogs = async function() {{}};
`, ctx);

(async () => {{
    {test_body}
    console.log(JSON.stringify({{ ok: true }}));
}})().catch((err) => {{
    console.error(err && err.stack ? err.stack : String(err));
    process.exit(1);
}});
"""


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_trocar_video_limpa_formularios_avisos_e_previa():
    """Trocar do vídeo A para o vídeo B limpa campos, avisos inline e prévia sem herdar título anterior."""
    body = """
    await vm.runInContext(`(async () => {
        await selectVideo(1);

        document.getElementById("claude-response-input").value = '{"titles": ["Vídeo 1"]}';
        showInlineFeedback("claude-import-feedback", "Resposta do Claude aplicada com sucesso!", "ok");
        document.getElementById("manual-cut-start").value = "00:01:00";
        document.getElementById("manual-cut-end").value = "00:02:00";
        document.getElementById("manual-cut-title").value = "Jogada do Vídeo 1";
        showInlineFeedback("manual-cut-feedback", "Corte exportado: clip1.mkv", "ok");
        showInlineFeedback("rename-feedback", "Arquivo renomeado para video1.mkv", "ok");
        document.getElementById("title-regen-status").textContent = "Título atualizado.";
        updateCutFilenamePreview("Jogada do Vídeo 1", 60);

        assert.ok(
            document.getElementById("cut-filename-preview").textContent.includes("Jogada do Vídeo 1"),
            "prévia deveria refletir o título digitado no vídeo 1"
        );

        await selectVideo(2);

        assert.strictEqual(document.getElementById("claude-response-input").value, "");
        assert.strictEqual(document.getElementById("manual-cut-start").value, "");
        assert.strictEqual(document.getElementById("manual-cut-end").value, "");
        assert.strictEqual(document.getElementById("manual-cut-title").value, "");
        assert.strictEqual(document.getElementById("claude-import-feedback").textContent, "");
        assert.strictEqual(document.getElementById("claude-import-feedback").hidden, true);
        assert.strictEqual(document.getElementById("manual-cut-feedback").textContent, "");
        assert.strictEqual(document.getElementById("manual-cut-feedback").hidden, true);
        assert.strictEqual(document.getElementById("rename-feedback").textContent, "");
        assert.strictEqual(document.getElementById("rename-feedback").hidden, true);
        assert.strictEqual(document.getElementById("title-regen-status").textContent, "");

        const preview = document.getElementById("cut-filename-preview").textContent;
        assert.ok(preview.includes("2026-04-12 20-15-00"), "prévia deve usar data do vídeo 2: " + preview);
        assert.ok(preview.includes("Melhor momento"), "prévia deve usar padrão sem título residual: " + preview);
        assert.ok(!preview.includes("Jogada do Vídeo 1"), "prévia não pode herdar título do vídeo 1: " + preview);
    })()`, ctx);
    """
    assert _run_node(_build_vm_harness(body))["ok"] is True


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_recarregar_mesmo_video_apos_apply_rename_preserva_feedback():
    """Recarregar o mesmo vídeo em selectVideo(activeVideoId) após applyRename() mantém #rename-feedback."""
    body = """
    await vm.runInContext(`(async () => {
        await selectVideo(1);
        document.getElementById("custom-title-input").value = "Partida Épica";
        document.getElementById("custom-game-input").value = "Overwatch 2";
        setApiHandler(async (url) => {
            if (url === "/api/rename/1") {
                return { new_name: "2026-04-10 19-00-00 - Partida Épica.mkv" };
            }
            return { ok: true };
        });

        await applyRename();

        const fb = document.getElementById("rename-feedback");
        assert.strictEqual(fb.hidden, false);
        assert.ok(fb.className.includes("is-ok"), "feedback deveria ser verde (is-ok): " + fb.className);
        assert.ok(fb.textContent.includes("Partida Épica.mkv"), "mensagem de renomeação perdida: " + fb.textContent);
    })()`, ctx);
    """
    assert _run_node(_build_vm_harness(body))["ok"] is True


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_import_claude_limpa_textarea_apos_sucesso():
    """Após importar uma resposta válida do Claude, #claude-response-input fica vazio e feedback aparece."""
    body = """
    await vm.runInContext(`(async () => {
        await selectVideo(1);
        document.getElementById("claude-response-input").value = '{"titles": ["Novo título"]}';
        setApiHandler(async (url) => {
            assert.strictEqual(url, "/api/claude-import/1");
            return { ok: true };
        });

        await importClaudeResponse();

        assert.strictEqual(document.getElementById("claude-response-input").value, "");
        const fb = document.getElementById("claude-import-feedback");
        assert.strictEqual(fb.hidden, false);
        assert.ok(fb.className.includes("is-ok"));
        assert.ok(fb.textContent.includes("sucesso"));
    })()`, ctx);
    """
    assert _run_node(_build_vm_harness(body))["ok"] is True


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_resposta_tardia_apos_troca_video_nao_escreve_feedback_inline():
    """Retorno tardio de importClaudeResponse, applyRename e exportManualCut não escreve aviso no vídeo novo."""
    body = """
    await vm.runInContext(`(async () => {
        function deferred() {
            let resolve, reject;
            const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
            return { promise, resolve, reject };
        }

        // 1. importClaudeResponse tardio (sucesso)
        await selectVideo(1);
        document.getElementById("claude-response-input").value = '{"titles": ["A"]}';
        const dClaude = deferred();
        setApiHandler(() => dClaude.promise);
        const pClaude = importClaudeResponse();
        await selectVideo(2);
        document.getElementById("claude-response-input").value = "Rascunho do vídeo 2";
        dClaude.resolve({ ok: true });
        await pClaude;
        assert.strictEqual(document.getElementById("claude-import-feedback").textContent, "");
        assert.strictEqual(document.getElementById("claude-import-feedback").hidden, true);
        assert.strictEqual(
            document.getElementById("claude-response-input").value,
            "Rascunho do vídeo 2",
            "retorno tardio do vídeo 1 não deve apagar texto digitado no vídeo 2"
        );

        // 2. importClaudeResponse tardio (erro)
        await selectVideo(1);
        document.getElementById("claude-response-input").value = "invalido";
        const dClaudeErr = deferred();
        setApiHandler(() => dClaudeErr.promise);
        const pClaudeErr = importClaudeResponse();
        await selectVideo(2);
        dClaudeErr.reject(new Error("falha de rede"));
        await pClaudeErr;
        assert.strictEqual(document.getElementById("claude-import-feedback").textContent, "");
        assert.strictEqual(document.getElementById("claude-import-feedback").hidden, true);

        // 3. applyRename tardio (sucesso)
        await selectVideo(1);
        document.getElementById("custom-title-input").value = "Título 1";
        const dRename = deferred();
        setApiHandler(() => dRename.promise);
        const pRename = applyRename();
        await selectVideo(2);
        dRename.resolve({ new_name: "video1_novo.mkv" });
        await pRename;
        assert.strictEqual(activeVideoId, 2);
        assert.strictEqual(document.getElementById("rename-feedback").textContent, "");
        assert.strictEqual(document.getElementById("rename-feedback").hidden, true);

        // 4. exportManualCut tardio (sucesso e erro)
        await selectVideo(1);
        document.getElementById("manual-cut-start").value = "00:00:10";
        document.getElementById("manual-cut-end").value = "00:00:25";
        document.getElementById("manual-cut-title").value = "Corte 1";
        const dCut = deferred();
        setApiHandler(() => dCut.promise);
        const pCut = exportManualCut();
        await selectVideo(2);
        dCut.resolve({ filename: "corte1.mkv", clip_path: "C:/Cortes/corte1.mkv" });
        await pCut;
        assert.strictEqual(document.getElementById("manual-cut-feedback").textContent, "");
        assert.strictEqual(document.getElementById("manual-cut-feedback").hidden, true);

        await selectVideo(1);
        document.getElementById("manual-cut-start").value = "00:00:10";
        document.getElementById("manual-cut-end").value = "00:00:25";
        const dCutErr = deferred();
        setApiHandler(() => dCutErr.promise);
        const pCutErr = exportManualCut();
        await selectVideo(2);
        dCutErr.reject(new Error("ffmpeg falhou"));
        await pCutErr;
        assert.strictEqual(document.getElementById("manual-cut-feedback").textContent, "");
        assert.strictEqual(document.getElementById("manual-cut-feedback").hidden, true);
    })()`, ctx);
    """
    assert _run_node(_build_vm_harness(body))["ok"] is True
