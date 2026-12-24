"""Verificações automatizadas WCAG 2.2 SC 1.4.1 (Use of Color) e forced-colors.

Valida o padrão reutilizável de indicador de estado em ``app/static/js/utils.js``,
``app/static/guide.js``, ``app/static/pacote.js`` e ``app/static/style.css``:
- Rótulos textuais visíveis (G14, G205) sem depender de ``.sr-only`` nem de ``style.color`` inline.
- Ícones SVG inline com ``aria-hidden="true"`` e formas geométricas distintas por estado (G182).
- Contraste >= 4.5:1 para texto e >= 3.0:1 para ícones nos temas escuro e claro.
- Distinção visual preservada em ``@media (forced-colors: active)``.
"""
import functools
import http.server
import json
import re
import threading
from pathlib import Path

import pytest

from tests.test_control_border_contrast import (
    _blend_alpha,
    _contrast_ratio,
    _hex_to_rgb,
    _load_theme_vars,
    _resolve_var,
)

STATIC_DIR = Path(__file__).resolve().parent.parent / "app" / "static"


def _iniciar_servidor_estatico(setup_payload: dict | None = None):
    payload_bytes = json.dumps(
        setup_payload
        if setup_payload is not None
        else {"items": [], "errors": 0}
    ).encode("utf-8")

    class Handler(http.server.SimpleHTTPRequestHandler):
        def do_GET(self):
            caminho = self.path.split("?", 1)[0]
            if caminho == "/":
                self.path = "/index.html"
                return super().do_GET()
            if caminho.startswith("/static/"):
                self.path = caminho[len("/static"):]
                return super().do_GET()
            if caminho.startswith("/api/"):
                if caminho == "/api/setup/check":
                    corpo = payload_bytes
                elif caminho == "/api/setup":
                    corpo = b'{"needs_setup": false}'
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


def test_contrato_scripts_sem_dependencia_exclusiva_de_cor():
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    utils_js = (STATIC_DIR / "js" / "utils.js").read_text(encoding="utf-8")
    guide_js = (STATIC_DIR / "guide.js").read_text(encoding="utf-8")
    pacote_js = (STATIC_DIR / "pacote.js").read_text(encoding="utf-8")
    css = (STATIC_DIR / "style.css").read_text(encoding="utf-8")

    # Ordem de carregamento sem bundler: utils.js antes de guide.js e pacote.js
    assert html.index("/static/js/utils.js") < html.index("/static/guide.js")
    assert html.index("/static/js/utils.js") < html.index("/static/pacote.js")

    # Helper compartilhado em utils.js
    assert "function createStatusIconSvg(" in utils_js
    assert "function createStatusIndicator(" in utils_js
    assert "function updateStatusBadge(" in utils_js
    assert 'svg.setAttribute("aria-hidden", "true")' in utils_js

    # guide.js não usa .setup-dot nem oculta status em .sr-only
    assert "setup-dot" not in guide_js
    assert "sr-only" not in guide_js
    assert "createStatusIndicator(" in guide_js

    # pacote.js não usa style.color inline e usa updateStatusBadge
    assert ".style.color" not in pacote_js
    assert "updateStatusBadge(" in pacote_js

    # style.css removeu .setup-dot de forced-color-adjust: none e definiu bordas em forced-colors
    assert ".setup-dot" not in css
    forced_blocks = re.findall(r"@media\s*\(forced-colors:\s*active\)\s*\{(.*?)\n\}", css, re.S)
    assert forced_blocks
    fc = "\n".join(forced_blocks)
    assert ".status-indicator" in fc
    assert "border-style: dotted;" in fc
    assert "border-style: dashed;" in fc
    assert "border-style: solid;" in fc
    assert "border-width: 2px;" in fc


def test_contraste_indicadores_de_estado_temas_escuro_e_claro():
    dark_vars, light_vars = _load_theme_vars()

    for theme_name, theme_vars in (("dark", dark_vars), ("light", light_vars)):
        panel_rgb = _hex_to_rgb(_resolve_var("--panel", theme_vars))
        for token in ("--ok", "--warn", "--err"):
            fg_rgb = _hex_to_rgb(_resolve_var(token, theme_vars))
            # Fundo de .status-indicator / .tag-badge usa 8% do token sobre --panel
            badge_bg = _blend_alpha(fg_rgb, panel_rgb, 0.08)
            text_ratio = _contrast_ratio(fg_rgb, badge_bg)
            assert text_ratio >= 4.5, (
                f"{theme_name} {token} sobre fundo do badge: {text_ratio:.2f}:1 (< 4.5:1)"
            )
            # Ícones SVG usam currentColor, atendendo também >= 3.0:1 (SC 1.4.11)
            assert text_ratio >= 3.0


def test_setup_items_e_pacote_exibem_icones_rotulos_e_forced_colors_no_navegador():
    playwright_sync = pytest.importorskip("playwright.sync_api")

    setup_payload = {
        "errors": 1,
        "ready": False,
        "items": [
            {
                "key": "gpu",
                "status": "ok",
                "title": "Placa de vídeo pronta",
                "detail": "RTX 4070",
            },
            {
                "key": "disk",
                "status": "warn",
                "title": "Pouco espaço em disco",
                "detail": "Restam 12 GB livres",
                "fix": "Libere espaço antes de gravar vídeos longos.",
            },
            {
                "key": "ai_key",
                "status": "error",
                "title": "Chave de IA não configurada",
                "detail": "Nenhuma chave encontrada",
                "fix": "Abra as configurações e informe sua chave.",
                "action": "open-settings",
            },
        ],
    }

    servidor, thread = _iniciar_servidor_estatico(setup_payload)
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
                page.wait_for_selector("#setup-items .setup-item")

                # 1. #setup-items: ordem error -> warn -> ok, ícones distintos e rótulos visíveis
                setup_data = page.evaluate(
                    """() => Array.from(document.querySelectorAll("#setup-items .setup-item")).map(li => {
                        const ind = li.querySelector(".status-indicator");
                        const svg = ind?.querySelector("svg.status-indicator-icon");
                        const label = ind?.querySelector(".status-indicator-label");
                        const rect = svg?.getBoundingClientRect();
                        return {
                            classes: li.className,
                            hasDot: Boolean(li.querySelector(".setup-dot")),
                            hasSrOnly: Boolean(li.querySelector(".sr-only")),
                            status: ind?.dataset.status || "",
                            labelText: label?.textContent?.trim() || "",
                            labelVisible: Boolean(label && label.getBoundingClientRect().width > 0),
                            svgAriaHidden: svg?.getAttribute("aria-hidden"),
                            svgShape: svg?.getAttribute("data-status-shape"),
                            svgVisible: Boolean(rect && rect.width > 0 && rect.height > 0),
                            hasActionBtn: Boolean(li.querySelector('[data-action="open-settings"]')),
                        };
                    })"""
                )

                assert len(setup_data) == 3
                assert [item["status"] for item in setup_data] == ["error", "warn", "ok"]
                assert [item["labelText"] for item in setup_data] == [
                    "Precisa resolver",
                    "Atenção",
                    "Tudo certo",
                ]
                assert len({item["svgShape"] for item in setup_data}) == 3
                assert [item["svgShape"] for item in setup_data] == [
                    "circle-x",
                    "triangle-alert",
                    "square-check",
                ]
                for item in setup_data:
                    assert not item["hasDot"]
                    assert not item["hasSrOnly"]
                    assert item["labelVisible"]
                    assert item["svgAriaHidden"] == "true"
                    assert item["svgVisible"]
                assert setup_data[0]["hasActionBtn"] is True

                # 2. #tab-publicar: normal, aviso e erro nos quatro contadores
                page.evaluate(
                    """() => {
                        document.getElementById("empty-state").style.display = "none";
                        document.getElementById("video-workspace").style.display = "block";
                        document.getElementById("results-container").style.display = "block";
                        document.getElementById("tab-btn-publicar").click();
                        document.getElementById("custom-title-input").value = "A".repeat(95);
                        window.renderPublishPack({
                            youtube_description: "D".repeat(5005),
                            youtube_tags_csv: "T".repeat(460),
                            chapters: [
                                { timestamp: "00:00:00", title: "Início" },
                                { timestamp: "00:02:10", title: "Partida" },
                            ],
                        });
                    }"""
                )

                def _inspect_badge(selector: str) -> dict:
                    return page.eval_on_selector(
                        selector,
                        """el => {
                            const svg = el.querySelector("svg.status-indicator-icon");
                            const label = el.querySelector(".status-indicator-label");
                            return {
                                text: el.textContent.trim(),
                                classList: Array.from(el.classList),
                                inlineColor: el.style.color,
                                svgAriaHidden: svg?.getAttribute("aria-hidden") || null,
                                svgShape: svg?.getAttribute("data-status-shape") || null,
                                labelText: label?.textContent?.trim() || "",
                            };
                        }""",
                    )

                title_warn = _inspect_badge("#pack-title-count")
                assert "is-warn" in title_warn["classList"]
                assert title_warn["inlineColor"] == ""
                assert title_warn["svgAriaHidden"] == "true"
                assert title_warn["svgShape"] == "triangle-alert"
                assert title_warn["labelText"] == "Quase no limite"
                assert "95 / 100" in title_warn["text"]

                desc_err = _inspect_badge("#pack-desc-count")
                assert "is-error" in desc_err["classList"]
                assert desc_err["inlineColor"] == ""
                assert desc_err["svgAriaHidden"] == "true"
                assert desc_err["svgShape"] == "circle-x"
                assert desc_err["labelText"] == "Acima do limite"
                assert "5.005 / 5.000" in desc_err["text"]

                tags_warn = _inspect_badge("#pack-tags-count")
                assert "is-warn" in tags_warn["classList"]
                assert tags_warn["inlineColor"] == ""
                assert tags_warn["svgShape"] == "triangle-alert"
                assert tags_warn["labelText"] == "Quase no limite"

                chapters_warn = _inspect_badge("#pack-chapters-count")
                assert "is-warn" in chapters_warn["classList"]
                assert chapters_warn["inlineColor"] == ""
                assert chapters_warn["svgShape"] == "triangle-alert"
                assert chapters_warn["labelText"] == "Mínimo 3"
                assert "2 capítulos" in chapters_warn["text"]

                # 3. Retorno ao estado normal remove classes de alerta e mantém contagem limpa
                page.evaluate(
                    """() => {
                        document.getElementById("custom-title-input").value = "Título curto";
                        window.renderPublishPack({
                            youtube_description: "Descrição normal",
                            youtube_tags_csv: "tag1, tag2",
                            chapters: [
                                { timestamp: "00:00:00", title: "Início" },
                                { timestamp: "00:02:10", title: "Meio" },
                                { timestamp: "00:05:00", title: "Fim" },
                            ],
                        });
                    }"""
                )
                title_ok = _inspect_badge("#pack-title-count")
                assert "is-warn" not in title_ok["classList"]
                assert "is-error" not in title_ok["classList"]
                assert title_ok["inlineColor"] == ""
                assert title_ok["svgShape"] is None
                assert title_ok["text"] == f"{len('Título curto')} / 100"

                chapters_ok = _inspect_badge("#pack-chapters-count")
                assert "is-warn" not in chapters_ok["classList"]
                assert chapters_ok["inlineColor"] == ""
                assert chapters_ok["text"] == "3 capítulos"

                # 4. Emulação de forced-colors: active valida estilos de borda distintos
                page.emulate_media(forced_colors="active")
                page.evaluate(
                    """() => {
                        document.getElementById("empty-state").style.display = "grid";
                        document.getElementById("video-workspace").style.display = "block";
                        document.getElementById("custom-title-input").value = "A".repeat(105);
                        window.renderPublishPack({
                            youtube_description: "D".repeat(4600),
                            youtube_tags_csv: "T".repeat(510),
                            chapters: [{ timestamp: "00:00:00", title: "Início" }],
                        });
                    }"""
                )

                fc_setup = page.evaluate(
                    """() => Array.from(document.querySelectorAll("#setup-items .status-indicator")).map(el => {
                        const cs = getComputedStyle(el);
                        return {
                            status: el.dataset.status,
                            borderStyle: cs.borderTopStyle,
                            borderWidth: cs.borderTopWidth,
                        };
                    })"""
                )
                assert fc_setup == [
                    {"status": "error", "borderStyle": "solid", "borderWidth": "2px"},
                    {"status": "warn", "borderStyle": "dashed", "borderWidth": "1px"},
                    {"status": "ok", "borderStyle": "dotted", "borderWidth": "1px"},
                ]

                fc_pack = page.evaluate(
                    """() => ({
                        titleErr: {
                            borderStyle: getComputedStyle(document.getElementById("pack-title-count")).borderTopStyle,
                            borderWidth: getComputedStyle(document.getElementById("pack-title-count")).borderTopWidth,
                        },
                        descWarn: {
                            borderStyle: getComputedStyle(document.getElementById("pack-desc-count")).borderTopStyle,
                            borderWidth: getComputedStyle(document.getElementById("pack-desc-count")).borderTopWidth,
                        },
                    })"""
                )
                assert fc_pack["titleErr"] == {"borderStyle": "solid", "borderWidth": "2px"}
                assert fc_pack["descWarn"] == {"borderStyle": "dashed", "borderWidth": "1px"}
            finally:
                browser.close()
    finally:
        servidor.shutdown()
        servidor.server_close()
        thread.join(timeout=2)
