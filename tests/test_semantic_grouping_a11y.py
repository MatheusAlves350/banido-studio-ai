"""Verificações automatizadas de agrupamento semântico e nomes acessíveis contextuais.

Valida os helpers compartilhados em ``app/static/js/utils.js`` e sua aplicação em:
- Configurações (``app/static/index.html`` e ``app/static/js/events.js``)
- Cortes (``app/static/js/highlights.js``)
- Pré-visualização de cortes (``app/static/js/clip_preview.js``)
- Transcrição (``app/static/js/transcript.js``)

Critérios WCAG 2.2 cobertos:
- SC 2.4.6 Headings and Labels (Nível AA)
- SC 4.1.2 Name, Role, Value (Nível A)
- SC 2.5.3 Label in Name (Nível A)
"""

import functools
import http.server
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

STATIC_DIR = Path(__file__).resolve().parent.parent / "app" / "static"


def _iniciar_servidor_estatico():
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
                    corpo = b'{"needs_setup": false}'
                elif caminho == "/api/videos":
                    corpo = b"[]"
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


def test_contrato_helpers_a11y_e_ordem_de_carregamento():
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    utils_js = (STATIC_DIR / "js" / "utils.js").read_text(encoding="utf-8")
    events_js = (STATIC_DIR / "js" / "events.js").read_text(encoding="utf-8")
    highlights_js = (STATIC_DIR / "js" / "highlights.js").read_text(encoding="utf-8")
    clip_preview_js = (STATIC_DIR / "js" / "clip_preview.js").read_text(encoding="utf-8")
    transcript_js = (STATIC_DIR / "js" / "transcript.js").read_text(encoding="utf-8")

    # utils.js precisa ser carregado antes dos quatro módulos afetados
    utils_pos = html.index("/static/js/utils.js")
    for script_path in (
        "/static/js/events.js",
        "/static/js/transcript.js",
        "/static/js/highlights.js",
        "/static/js/clip_preview.js",
    ):
        assert utils_pos < html.index(script_path)

    # Helpers compartilhados em utils.js
    assert "function composeAccessibleLabel(" in utils_js
    assert "function createAdjustmentGroup(" in utils_js
    assert 'group.setAttribute("role", "group")' in utils_js

    # HTML inicial com aria-label contextual nos botões de chave e webhook
    assert 'id="btn-toggle-google-key" class="btn-link" aria-label="Mostrar chave do Google Gemini"' in html
    assert 'id="btn-toggle-nvidia-key" class="btn-link" aria-label="Mostrar chave da NVIDIA NIM"' in html
    assert 'id="btn-test-google-key" class="btn-secondary" aria-label="Testar chave do Google Gemini"' in html
    assert 'id="btn-test-nvidia-key" class="btn-secondary" aria-label="Testar chave da NVIDIA NIM"' in html
    assert 'aria-label="Remover chave do Google Gemini"' in html
    assert 'aria-label="Remover chave da NVIDIA NIM"' in html
    assert 'aria-label="Remover link do webhook do Discord"' in html

    # Uso dos helpers nos quatro módulos
    assert 'bindKeyToggle("btn-toggle-google-key", "input-google-key", "chave do Google Gemini")' in events_js
    assert 'bindKeyToggle("btn-toggle-nvidia-key", "input-nvidia-key", "chave da NVIDIA NIM")' in events_js
    assert "composeAccessibleLabel(" in events_js
    assert "createAdjustmentGroup(" in highlights_js
    assert "composeAccessibleLabel(" in highlights_js
    assert "createAdjustmentGroup(" in clip_preview_js
    assert 'timeline.setAttribute("role", "group")' in clip_preview_js
    assert 'bar.setAttribute("role", "group")' in clip_preview_js
    assert "composeAccessibleLabel(" in transcript_js


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_helpers_node_compose_accessible_label_e_create_adjustment_group():
    utils_js = (STATIC_DIR / "js" / "utils.js").read_text(encoding="utf-8")
    script = (
        r"""
const assert = require("assert");
class FakeEl {
    constructor(tag) {
        this.tagName = tag.toUpperCase();
        this.className = "";
        this.textContent = "";
        this.title = "";
        this.type = "";
        this.attrs = {};
        this.children = [];
        this.listeners = {};
    }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    getAttribute(k) { return this.attrs[k] ?? null; }
    appendChild(n) { this.children.push(n); return n; }
    addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
    click() { (this.listeners.click || []).forEach(fn => fn()); }
}
global.document = {
    createElement: (tag) => new FakeEl(tag),
};
"""
        + "\n"
        + utils_js
        + r"""
assert.strictEqual(
    composeAccessibleLabel("Mostrar", "chave do Google Gemini"),
    "Mostrar chave do Google Gemini"
);
assert.strictEqual(
    composeAccessibleLabel("-5s", "no início do corte Clutch 1v4"),
    "-5s no início do corte Clutch 1v4"
);
assert.strictEqual(composeAccessibleLabel("Editar", ""), "Editar");
assert.strictEqual(composeAccessibleLabel("", "contexto"), "contexto");

let clicks = [];
const grp = createAdjustmentGroup({
    tag: "span",
    className: "tweak-group",
    groupLabel: "Ajustar início do corte Clutch 1v4",
    visibleLabel: "Início:",
    labelClass: "row-lbl",
    buttonContext: "no início do corte Clutch 1v4",
    buttons: [
        { label: "-5s", onClick: () => clicks.push("-5s") },
        { label: "Marcar agora", context: "do corte Clutch 1v4", className: "btn-mark", onClick: () => clicks.push("mark") },
    ],
});

assert.strictEqual(grp.tagName, "SPAN");
assert.strictEqual(grp.className, "tweak-group");
assert.strictEqual(grp.getAttribute("role"), "group");
assert.strictEqual(grp.getAttribute("aria-label"), "Ajustar início do corte Clutch 1v4");
assert.strictEqual(grp.children.length, 3);
assert.strictEqual(grp.children[0].getAttribute("aria-hidden"), "true");
assert.strictEqual(grp.children[0].textContent, "Início:");
assert.strictEqual(grp.children[0].className, "row-lbl");

const b1 = grp.children[1];
const b2 = grp.children[2];
assert.strictEqual(b1.textContent, "-5s");
assert.strictEqual(b1.getAttribute("aria-label"), "-5s no início do corte Clutch 1v4");
assert.strictEqual(b1.className, "btn-tweak");
assert.strictEqual(b2.textContent, "Marcar agora");
assert.strictEqual(b2.getAttribute("aria-label"), "Marcar agora do corte Clutch 1v4");
assert.strictEqual(b2.className, "btn-mark");

b1.click();
b2.click();
assert.deepStrictEqual(clicks, ["-5s", "mark"]);
console.log("OK");
"""
    )
    proc = subprocess.run(
        ["node"],
        input=script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0, f"Node falhou:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "OK" in proc.stdout


def test_criterios_de_aceitacao_a11y_no_navegador():
    playwright_sync = pytest.importorskip("playwright.sync_api")

    servidor, _thread = _iniciar_servidor_estatico()
    porta = servidor.server_address[1]
    try:
        with playwright_sync.sync_playwright() as p:
            try:
                browser = p.chromium.launch(args=["--no-sandbox"])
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

                # 1. Configurações: toggle de chaves sincroniza textContent, aria-pressed e aria-label
                settings_check = page.evaluate(
                    """() => {
                        const gBtn = document.getElementById("btn-toggle-google-key");
                        const nBtn = document.getElementById("btn-toggle-nvidia-key");
                        const before = {
                            google: {
                                text: gBtn.textContent.trim(),
                                ariaLabel: gBtn.getAttribute("aria-label"),
                                pressed: gBtn.getAttribute("aria-pressed"),
                            },
                            nvidia: {
                                text: nBtn.textContent.trim(),
                                ariaLabel: nBtn.getAttribute("aria-label"),
                                pressed: nBtn.getAttribute("aria-pressed"),
                            },
                        };
                        gBtn.click();
                        nBtn.click();
                        const afterClick = {
                            google: {
                                text: gBtn.textContent.trim(),
                                ariaLabel: gBtn.getAttribute("aria-label"),
                                pressed: gBtn.getAttribute("aria-pressed"),
                            },
                            nvidia: {
                                text: nBtn.textContent.trim(),
                                ariaLabel: nBtn.getAttribute("aria-label"),
                                pressed: nBtn.getAttribute("aria-pressed"),
                            },
                        };
                        gBtn.click();
                        nBtn.click();
                        const restored = {
                            google: {
                                text: gBtn.textContent.trim(),
                                ariaLabel: gBtn.getAttribute("aria-label"),
                                pressed: gBtn.getAttribute("aria-pressed"),
                            },
                            nvidia: {
                                text: nBtn.textContent.trim(),
                                ariaLabel: nBtn.getAttribute("aria-label"),
                                pressed: nBtn.getAttribute("aria-pressed"),
                            },
                        };
                        return { before, afterClick, restored };
                    }"""
                )
                assert settings_check["before"]["google"] == {
                    "text": "Mostrar",
                    "ariaLabel": "Mostrar chave do Google Gemini",
                    "pressed": "false",
                }
                assert settings_check["before"]["nvidia"] == {
                    "text": "Mostrar",
                    "ariaLabel": "Mostrar chave da NVIDIA NIM",
                    "pressed": "false",
                }
                assert settings_check["afterClick"]["google"] == {
                    "text": "Esconder",
                    "ariaLabel": "Esconder chave do Google Gemini",
                    "pressed": "true",
                }
                assert settings_check["afterClick"]["nvidia"] == {
                    "text": "Esconder",
                    "ariaLabel": "Esconder chave da NVIDIA NIM",
                    "pressed": "true",
                }
                assert settings_check["restored"] == settings_check["before"]

                # 2. Cortes (highlights.js): role="group", botões contextuais e checkbox Incluir no lote
                highlights_check = page.evaluate(
                    """() => {
                        renderHighlights(1, [
                            { title: "Clutch 1v4", start: 60, end: 95, score: 92, reason: "Jogada tensa" },
                            { title: "Risada no lobby", start: 180, end: 215, score: 88, reason: "Todo mundo riu" },
                        ], 600, 60);
                        return Array.from(document.querySelectorAll("#highlights-grid .highlight-card")).map(card => {
                            const groups = Array.from(card.querySelectorAll('[role="group"]')).map(g => ({
                                ariaLabel: g.getAttribute("aria-label"),
                                buttons: Array.from(g.querySelectorAll("button")).map(b => ({
                                    text: b.textContent.trim(),
                                    ariaLabel: b.getAttribute("aria-label"),
                                })),
                            }));
                            const batchChk = card.querySelector('.check-row input[type="checkbox"]');
                            const batchText = card.querySelector('.check-row span')?.textContent.trim() || "";
                            const previewBtn = Array.from(card.querySelectorAll(".highlight-tweak-row button"))
                                .find(b => b.textContent.trim() === "Pré-visualizar");
                            const cutBtn = card.querySelector(".btn-cut");
                            return {
                                groups,
                                batchText,
                                batchAriaLabel: batchChk?.getAttribute("aria-label"),
                                previewBtn: { text: previewBtn?.textContent.trim(), ariaLabel: previewBtn?.getAttribute("aria-label") },
                                cutBtn: { text: cutBtn?.textContent.trim(), ariaLabel: cutBtn?.getAttribute("aria-label") },
                            };
                        });
                    }"""
                )
                assert len(highlights_check) == 2
                for card_data, expected_title in zip(highlights_check, ["Clutch 1v4", "Risada no lobby"], strict=True):
                    assert len(card_data["groups"]) == 2
                    assert card_data["groups"][0]["ariaLabel"] == f"Ajustar início do corte {expected_title}"
                    assert card_data["groups"][1]["ariaLabel"] == f"Ajustar fim do corte {expected_title}"
                    for grp in card_data["groups"]:
                        for btn in grp["buttons"]:
                            assert btn["ariaLabel"].startswith(btn["text"])
                            assert expected_title in btn["ariaLabel"]
                    assert card_data["batchAriaLabel"].startswith(card_data["batchText"])
                    assert expected_title in card_data["batchAriaLabel"]
                    assert card_data["previewBtn"]["ariaLabel"].startswith(card_data["previewBtn"]["text"])
                    assert expected_title in card_data["previewBtn"]["ariaLabel"]
                    assert card_data["cutBtn"]["ariaLabel"].startswith(card_data["cutBtn"]["text"])
                    assert expected_title in card_data["cutBtn"]["ariaLabel"]

                # 3. Pré-visualização (clip_preview.js): timeline role="group", aria-label dinâmico, grupos de ajuste e zero div com aria-label sem role
                preview_check = page.evaluate(
                    """() => {
                        activeSegments = [
                            { start: 62, end: 66, speaker: "Host", text: "Olha essa jogada" },
                            { start: 70, end: 75, speaker: "Lucas", text: "Caramba!" },
                            { start: 300, end: 305, speaker: "Host", text: "Fora da janela" },
                        ];
                        openClipPreview({
                            videoId: 1,
                            title: "Clutch 1v4",
                            startSec: 60,
                            endSec: 90,
                            totalDurationSec: 600,
                            fps: 60,
                        });
                        const dlg = document.querySelector("dialog.clip-preview-card");
                        const timeline = dlg.querySelector(".clip-preview-timeline");
                        const shortcuts = dlg.querySelector(".clip-preview-shortcuts");
                        const tweakGroups = Array.from(dlg.querySelectorAll(".clip-preview-tweak-row")).map(row => ({
                            role: row.getAttribute("role"),
                            ariaLabel: row.getAttribute("aria-label"),
                            buttons: Array.from(row.querySelectorAll("button")).map(b => ({
                                text: b.textContent.trim(),
                                ariaLabel: b.getAttribute("aria-label"),
                            })),
                        }));
                        const prohibitedDivs = Array.from(dlg.querySelectorAll("div[aria-label]"))
                            .filter(el => !el.getAttribute("role"))
                            .map(el => el.className);
                        const result = {
                            timelineRole: timeline?.getAttribute("role"),
                            timelineAriaLabel: timeline?.getAttribute("aria-label"),
                            shortcutsRole: shortcuts?.getAttribute("role"),
                            shortcutsAriaLabel: shortcuts?.getAttribute("aria-label"),
                            tweakGroups,
                            prohibitedDivs,
                        };
                        closeDialog(dlg);
                        return result;
                    }"""
                )
                assert preview_check["timelineRole"] == "group"
                assert "00:00:55" in preview_check["timelineAriaLabel"]
                assert "00:01:35" in preview_check["timelineAriaLabel"]
                assert "2 trechos de fala visíveis" in preview_check["timelineAriaLabel"]
                assert preview_check["shortcutsRole"] == "group"
                assert preview_check["shortcutsAriaLabel"]
                assert preview_check["prohibitedDivs"] == []
                assert len(preview_check["tweakGroups"]) == 2
                assert preview_check["tweakGroups"][0]["role"] == "group"
                assert preview_check["tweakGroups"][0]["ariaLabel"] == "Ajustar início do corte Clutch 1v4"
                assert preview_check["tweakGroups"][1]["role"] == "group"
                assert preview_check["tweakGroups"][1]["ariaLabel"] == "Ajustar fim do corte Clutch 1v4"
                for grp in preview_check["tweakGroups"]:
                    assert len(grp["buttons"]) == 5
                    for btn in grp["buttons"]:
                        assert btn["ariaLabel"].startswith(btn["text"])
                        assert "Clutch 1v4" in btn["ariaLabel"]

                # 4. Transcrição (transcript.js): Ouvir, Editar, Início e Fim com falante e timestamp
                transcript_check = page.evaluate(
                    """() => {
                        activeSegments = [
                            { start: 65, end: 70, speaker: "Host", text: "Bora começar a partida" },
                            { start: 125, end: 132, speaker: "Lucas", text: "Segura o ponto B" },
                        ];
                        indexedSegments = [];
                        renderTranscriptResults();
                        return Array.from(document.querySelectorAll("#transcript-results-list .transcript-row")).map(row =>
                            Array.from(row.querySelectorAll(".transcript-row-actions button")).map(b => ({
                                text: b.textContent.trim(),
                                ariaLabel: b.getAttribute("aria-label"),
                            }))
                        );
                    }"""
                )
                assert len(transcript_check) == 2
                expected_rows = [
                    ("Host", "00:01:05", "00:01:10"),
                    ("Lucas", "00:02:05", "00:02:12"),
                ]
                for row_btns, (spk, ts_start, ts_end) in zip(transcript_check, expected_rows, strict=True):
                    by_text = {b["text"]: b["ariaLabel"] for b in row_btns}
                    assert set(by_text.keys()) == {"Ouvir", "Editar", "Início", "Fim"}
                    for text, aria_label in by_text.items():
                        assert aria_label.startswith(text), f"{aria_label!r} não começa com {text!r}"
                        assert spk in aria_label
                    assert ts_start in by_text["Ouvir"]
                    assert ts_start in by_text["Editar"]
                    assert ts_start in by_text["Início"]
                    assert ts_end in by_text["Fim"]
            finally:
                browser.close()
    finally:
        servidor.shutdown()
        servidor.server_close()
