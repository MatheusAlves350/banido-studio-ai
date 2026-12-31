"""Testes automatizados do modal de diagnóstico em app/static/diagnostics.js (Node.js)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC_DIR = Path(__file__).resolve().parent.parent / "app" / "static"
API_JS = STATIC_DIR / "js" / "api.js"
UTILS_JS = STATIC_DIR / "js" / "utils.js"
DIAGNOSTICS_JS = STATIC_DIR / "diagnostics.js"


def _run_node(script: str) -> dict:
    if not shutil.which("node"):
        pytest.skip("node ausente no ambiente")
    res = subprocess.run(
        ["node"],
        input=script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=30,
    )
    lines = [line for line in res.stdout.splitlines() if line.strip()]
    return json.loads(lines[-1])


_HARNESS_JS = r"""
function createDiagEnv() {
    const docListeners = new Map();
    const elements = new Map();
    const downloads = [];
    const openedUrls = [];
    const feedbacks = [];
    const copyCalls = [];

    function makeEl(id = "", tag = "div") {
        const listeners = new Map();
        const attrs = new Map();
        const el = {
            id,
            tagName: tag.toUpperCase(),
            style: {},
            children: [],
            textContent: "",
            value: "",
            checked: false,
            disabled: false,
            hidden: false,
            open: false,
            href: "",
            download: "",
            className: "",
            parentElement: null,
            _innerHTML: "",
            get innerHTML() { return this._innerHTML; },
            set innerHTML(html) {
                this._innerHTML = String(html);
                const openRe = /<([a-z0-9-]+)([^>]*)>/gi;
                let m;
                while ((m = openRe.exec(this._innerHTML)) !== null) {
                    const childTag = m[1].toLowerCase();
                    const attrStr = m[2] || "";
                    const idMatch = /\bid="([^"]+)"/.exec(attrStr);
                    if (idMatch) {
                        const cid = idMatch[1];
                        const child = elements.get(cid) || makeEl(cid, childTag);
                        child.checked = /\bchecked\b/.test(attrStr);
                        child.disabled = /\bdisabled\b/.test(attrStr);
                        child.hidden = /\bhidden\b/.test(attrStr);
                        if (childTag === "small" || childTag === "span" || childTag === "button") {
                            const closeIdx = this._innerHTML.indexOf(`</${childTag}>`, openRe.lastIndex);
                            if (closeIdx !== -1) {
                                child.textContent = this._innerHTML
                                    .slice(openRe.lastIndex, closeIdx)
                                    .replace(/<[^>]+>/g, "")
                                    .trim();
                            }
                        }
                        elements.set(cid, child);
                    }
                }
            },
            setAttribute(k, v) { attrs.set(k, String(v)); },
            getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
            addEventListener(type, fn) {
                if (!listeners.has(type)) listeners.set(type, []);
                listeners.get(type).push(fn);
            },
            dispatchEvent(ev) {
                const eventObj = typeof ev === "string" ? { type: ev } : ev;
                for (const fn of (listeners.get(eventObj.type) || [])) {
                    fn(eventObj);
                }
                return true;
            },
            click() {
                if (this.tagName === "A") {
                    downloads.push({ href: this.href, download: this.download });
                    return;
                }
                if (this.disabled) return;
                this.dispatchEvent({ type: "click" });
            },
            appendChild(child) {
                child.parentElement = this;
                this.children.push(child);
                if (child.id) elements.set(child.id, child);
                return child;
            },
            insertBefore(child, ref) {
                child.parentElement = this;
                const idx = this.children.indexOf(ref);
                if (idx === -1) this.children.push(child);
                else this.children.splice(idx, 0, child);
                if (child.id) elements.set(child.id, child);
                return child;
            },
            remove() {},
        };
        if (id) elements.set(id, el);
        return el;
    }

    const body = makeEl("body", "body");
    const errParent = makeEl("err-parent", "div");
    const errBtn = makeEl("btn-show-log-from-err", "button");
    errParent.appendChild(errBtn);
    body.appendChild(errParent);

    const histParent = makeEl("hist-parent", "div");
    const histCopyBtn = makeEl("btn-copy-history-log", "button");
    histParent.appendChild(histCopyBtn);
    body.appendChild(histParent);

    const sidebarFooter = makeEl("sidebar-footer", "div");
    body.appendChild(sidebarFooter);

    const document = {
        body,
        getElementById(id) {
            return elements.get(id) || null;
        },
        createElement(tag) {
            return makeEl("", tag);
        },
        querySelector(sel) {
            if (sel === ".sidebar-footer") return sidebarFooter;
            return null;
        },
        addEventListener(type, fn) {
            if (!docListeners.has(type)) docListeners.set(type, []);
            docListeners.get(type).push(fn);
        },
        dispatchEvent(ev) {
            for (const fn of (docListeners.get(ev.type) || [])) {
                fn(ev);
            }
            return true;
        },
    };

    const window = {
        open(url) {
            openedUrls.push(url);
        },
    };

    async function flushMicrotasks(rounds = 15) {
        for (let i = 0; i < rounds; i++) {
            await Promise.resolve();
        }
    }

    global.document = document;
    global.window = window;
    global.URL.createObjectURL = () => "blob:fake-url";
    global.URL.revokeObjectURL = () => {};
    global.openDialogModal = (dlg) => { dlg.open = true; };
    global.closeDialog = (dlg) => { dlg.open = false; dlg.dispatchEvent({ type: "close" }); };
    global.showInlineFeedback = (id, msg, kind = "") => {
        feedbacks.push({ id, msg, kind });
    };
    global.copyWithFeedback = async (_btn, text) => {
        copyCalls.push(text);
        return true;
    };

    return {
        document,
        window,
        elements,
        downloads,
        openedUrls,
        feedbacks,
        copyCalls,
        flushMicrotasks,
    };
}
"""


def test_diagnostics_zip_sync_privacy_race_and_export_locks():
    api_js = API_JS.read_text(encoding="utf-8")
    utils_js = UTILS_JS.read_text(encoding="utf-8")
    diag_js = DIAGNOSTICS_JS.read_text(encoding="utf-8")

    script = (
        f"const UTILS_SRC = {json.dumps(utils_js)};\n"
        + _HARNESS_JS
        + r"""
const env = createDiagEnv();
const _vm = require("vm");
const _utilsCtx = _vm.createContext({
    URL,
    document: env.document,
    window: env.window,
    setTimeout,
    decodeURIComponent,
});
_vm.runInContext(UTILS_SRC, _utilsCtx, { filename: "utils.js" });
global.parseDownloadFilename = _utilsCtx.parseDownloadFilename;
global.triggerBlobDownload = _utilsCtx.triggerBlobDownload;
global.activeHistoryJobId = 42;
global.activeVideoId = 7;

const reportRequests = [];
const packageRequests = [];

function createDeferred() {
    let resolve, reject;
    const promise = new Promise((res, rej) => {
        resolve = res;
        reject = rej;
    });
    return { promise, resolve, reject };
}

let mode = "manual";
let nextDeferreds = [];

global.window.fetch = (url, opts = {}) => {
    if (String(url).startsWith("/api/diagnostics/package")) {
        packageRequests.push(String(url));
        return Promise.resolve({
            ok: true,
            status: 200,
            headers: new Headers({ "Content-Disposition": 'attachment; filename="banido-relatorio-42.zip"' }),
            blob: async () => new Blob(["zip-bytes"]),
        });
    }
    if (String(url).startsWith("/api/diagnostics/report")) {
        const d = createDeferred();
        const rec = {
            url: String(url),
            signal: opts.signal || null,
            abortedDuringCall: false,
            deferred: d,
        };
        if (rec.signal) {
            rec.signal.addEventListener("abort", () => {
                rec.abortedDuringCall = true;
            });
        }
        reportRequests.push(rec);
        nextDeferreds.push(rec);
        return d.promise;
    }
    return Promise.resolve({ ok: true, status: 200, json: async () => ({}) });
};
global.fetch = global.window.fetch;
"""
        + "\n"
        + api_js
        + "\n"
        + diag_js
        + r"""
(async () => {
    env.document.dispatchEvent({ type: "DOMContentLoaded" });

    const histBtn = env.document.getElementById("btn-report-bug-from-history");
    const errBtn = env.document.getElementById("btn-report-bug-from-err");
    const copyBtn = env.document.getElementById("diag-copy-btn");
    const dlBtn = env.document.getElementById("diag-download-btn");
    const ghBtn = env.document.getElementById("diag-github-btn");
    const zipBtn = env.document.getElementById("diag-zip-btn");
    const stripCb = env.document.getElementById("diag-strip-transcripts");
    const box = env.document.getElementById("diag-report-text");
    const zipInfo = env.document.getElementById("diag-zip-info");

    // 1. Abre modal pelo Histórico (jobId = 42): botões devem ficar travados durante carregamento
    histBtn.click();
    await env.flushMicrotasks();

    const loadingDisabled = {
        copy: copyBtn.disabled,
        download: dlBtn.disabled,
        github: ghBtn.disabled,
    };

    // Mesmo disparando click diretamente no listener durante carregamento, nada deve exportar
    copyBtn.dispatchEvent("click");
    dlBtn.dispatchEvent("click");
    ghBtn.dispatchEvent("click");
    const exportsDuringLoading = {
        copy: env.copyCalls.length,
        downloads: env.downloads.length,
        github: env.openedUrls.length,
    };

    // Resolve carga inicial com sucesso (título anterior)
    reportRequests[0].deferred.resolve({
        ok: true,
        status: 200,
        json: async () => ({
            issue_title: "Erro anterior Job #42",
            report_markdown: "Relatório inicial limpo do Job #42",
            github_issue_url: "https://github.com/MatheusAlves350/banido-studio-ai/issues/new?title=old",
        }),
    });
    await env.flushMicrotasks();

    const readyDisabled = {
        copy: copyBtn.disabled,
        download: dlBtn.disabled,
        github: ghBtn.disabled,
    };

    // Baixa .zip e .txt no estado pronto e confere envio de job_id=42 + feedbacks "ok"
    zipBtn.click();
    await env.flushMicrotasks();
    dlBtn.click();
    await env.flushMicrotasks();

    // 2. Cenário de corrida de privacidade: desmarca e remarca strip_transcripts rapidamente
    stripCb.checked = false;
    stripCb.dispatchEvent("change");
    await env.flushMicrotasks();
    const reqUnstripped = reportRequests[1];

    stripCb.checked = true;
    stripCb.dispatchEvent("change");
    await env.flushMicrotasks();
    const reqStripped = reportRequests[2];

    const firstWasAborted = Boolean(reqUnstripped.signal && reqUnstripped.signal.aborted);

    // Resposta mais recente (com falas ocultas) chega primeiro
    reqStripped.deferred.resolve({
        ok: true,
        status: 200,
        json: async () => ({
            issue_title: "Diagnóstico limpo",
            report_markdown: "Relatório final sem falas",
            github_issue_url: "https://github.com/MatheusAlves350/banido-studio-ai/issues/new",
        }),
    });
    await env.flushMicrotasks();

    // Resposta antiga (com fala secreta) chega atrasada — precisa ser descartada!
    reqUnstripped.deferred.resolve({
        ok: true,
        status: 200,
        json: async () => ({
            issue_title: "Título obsoleto",
            report_markdown: "[FALA #0001] fala privada que nao pode vazar",
            github_issue_url: "https://github.com/MatheusAlves350/banido-studio-ai/issues/new",
        }),
    });
    await env.flushMicrotasks();
    const textAfterStaleResolve = box.value;

    // Também verifica que AbortError convertido em ApiError por apiJson na requisição obsoleta não sobrescreve a tela
    stripCb.checked = false;
    stripCb.dispatchEvent("change");
    await env.flushMicrotasks();
    const reqAbortedErr = reportRequests[3];

    stripCb.checked = true;
    stripCb.dispatchEvent("change");
    await env.flushMicrotasks();
    const reqGoodAfterAbort = reportRequests[4];

    reqGoodAfterAbort.deferred.resolve({
        ok: true,
        status: 200,
        json: async () => ({
            issue_title: "Relatório seguro final",
            report_markdown: "Texto seguro preservado",
            github_issue_url: "https://github.com/MatheusAlves350/banido-studio-ai/issues/new",
        }),
    });
    await env.flushMicrotasks();

    reqAbortedErr.deferred.reject(new DOMException("Aborted", "AbortError"));
    await env.flushMicrotasks();
    const textAfterStaleAbortReject = box.value;
    const readyAfterStaleAbortReject = !copyBtn.disabled && !dlBtn.disabled && !ghBtn.disabled;

    // 3. Erro de rede ao abrir pelo banner de erro (videoId = 7): limpa state.report e trava exportação
    errBtn.click();
    await env.flushMicrotasks();
    const reqFail = reportRequests[5];
    reqFail.deferred.reject(new TypeError("Failed to fetch"));
    await env.flushMicrotasks();

    const errorDisabled = {
        copy: copyBtn.disabled,
        download: dlBtn.disabled,
        github: ghBtn.disabled,
    };
    const errorBoxValue = box.value;

    // Mesmo forçando os handlers após erro, não deve copiar, baixar nem abrir issue com título antigo
    const copiesBefore = env.copyCalls.length;
    const downloadsBefore = env.downloads.length;
    const urlsBefore = env.openedUrls.length;
    copyBtn.dispatchEvent("click");
    dlBtn.dispatchEvent("click");
    ghBtn.dispatchEvent("click");
    await env.flushMicrotasks();
    const exportsDuringError = {
        copy: env.copyCalls.length - copiesBefore,
        downloads: env.downloads.length - downloadsBefore,
        github: env.openedUrls.length - urlsBefore,
    };

    // downloadZip a partir do banner de erro envia video_id=7
    zipBtn.click();
    await env.flushMicrotasks();

    // 4. Fechar o modal durante carregamento aborta a requisição pendente
    histBtn.click();
    await env.flushMicrotasks();
    const reqBeforeClose = reportRequests[6];
    env.document.getElementById("diag-close").click();
    await env.flushMicrotasks();
    const abortedOnClose = Boolean(reqBeforeClose.signal && reqBeforeClose.signal.aborted);

    console.log(JSON.stringify({
        zipInfoText: zipInfo.textContent,
        packageRequests,
        loadingDisabled,
        exportsDuringLoading,
        readyDisabled,
        firstWasAborted,
        textAfterStaleResolve,
        textAfterStaleAbortReject,
        readyAfterStaleAbortReject,
        errorDisabled,
        errorBoxValue,
        exportsDuringError,
        abortedOnClose,
        feedbacks: env.feedbacks,
    }));
})();
"""
    )

    out = _run_node(script)

    assert "execução selecionada" in out["zipInfoText"].lower()
    assert out["packageRequests"] == [
        "/api/diagnostics/package?job_id=42",
        "/api/diagnostics/package?video_id=7",
    ]
    assert out["loadingDisabled"] == {"copy": True, "download": True, "github": True}
    assert out["exportsDuringLoading"] == {"copy": 0, "downloads": 0, "github": 0}
    assert out["readyDisabled"] == {"copy": False, "download": False, "github": False}

    assert out["firstWasAborted"] is True
    assert out["textAfterStaleResolve"] == "Relatório final sem falas"
    assert "fala privada" not in out["textAfterStaleResolve"]
    assert out["textAfterStaleAbortReject"] == "Texto seguro preservado"
    assert out["readyAfterStaleAbortReject"] is True

    assert out["errorDisabled"] == {"copy": True, "download": True, "github": True}
    assert "Não foi possível gerar o relatório" in out["errorBoxValue"]
    assert out["exportsDuringError"] == {"copy": 0, "downloads": 0, "github": 0}
    assert out["abortedOnClose"] is True

    ok_feedbacks = [f["msg"] for f in out["feedbacks"] if f["id"] == "diag-feedback" and f["kind"] == "ok"]
    assert any(".zip" in msg and "baixado" in msg.lower() for msg in ok_feedbacks)
    assert any(".txt" in msg and "baixado" in msg.lower() for msg in ok_feedbacks)
