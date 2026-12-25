"""Item E2: o pacote de publicação existe na interface e usa só o que o programa já gera."""

import functools
import http.server
import re
import threading
from pathlib import Path

import pytest

ESTATICOS = Path(__file__).resolve().parent.parent / "app" / "static"


def _html():
    return (ESTATICOS / "index.html").read_text(encoding="utf-8")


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
                if caminho == "/api/setup/check":
                    corpo = b'{"items": [], "errors": 0}'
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

    handler = functools.partial(Handler, directory=str(ESTATICOS))
    servidor = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=servidor.serve_forever, daemon=True)
    thread.start()
    return servidor, thread


def test_aba_do_pacote_esta_ligada_ao_painel_e_a_etapa_publicar():
    html = _html()
    assert 'id="tab-btn-publicar" aria-controls="tab-publicar"' in html
    assert 'id="tab-publicar"' in html
    assert re.search(r'data-step="4" data-tab="tab-publicar"', html)


def test_cada_bloco_tem_botao_de_copiar_e_ha_copiar_tudo():
    html = _html()
    for chave in ("title", "desc", "tags", "chapters"):
        assert f'data-pack-copy="{chave}"' in html
    assert 'id="pack-copy-all"' in html


def test_script_carregado_depois_dos_scripts_do_painel_e_sem_envio_de_dados():
    html = _html()
    assert html.index("/static/js/settings.js") < html.index("/static/pacote.js")
    js = (ESTATICOS / "pacote.js").read_text(encoding="utf-8")
    assert "renderPublishPack" in js
    # publicação é manual: o pacote não chama a rede
    assert "fetch(" not in js and "XMLHttpRequest" not in js
    # ordem do YouTube Studio
    assert js.index("TÍTULO") < js.index("DESCRIÇÃO") < js.index("TAGS")


def test_videos_js_entrega_os_dados_ao_pacote():
    assert "renderPublishPack" in (ESTATICOS / "js" / "videos.js").read_text(encoding="utf-8")


def test_guide_dispara_e_pacote_escuta_evento_guide_tabchange():
    guide_js = (ESTATICOS / "guide.js").read_text(encoding="utf-8")
    pacote_js = (ESTATICOS / "pacote.js").read_text(encoding="utf-8")

    assert 'new CustomEvent("guide:tabchange"' in guide_js
    assert "bubbles: true" in guide_js
    assert 'addEventListener("guide:tabchange"' in pacote_js
    assert 'panelId === "tab-publicar"' in pacote_js
    assert '$("tab-btn-publicar")?.addEventListener("click"' not in pacote_js
    assert 'querySelector(\'[data-step="4"]\')?.addEventListener("click"' not in pacote_js


def test_navegacao_teclado_atualiza_pacote_no_navegador():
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
                page = browser.new_page()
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
                page.evaluate(
                    """() => {
                        document.getElementById("empty-state").style.display = "none";
                        document.getElementById("video-workspace").style.display = "block";
                        document.getElementById("results-container").style.display = "block";
                    }"""
                )

                # 1. Navegação com ArrowRight a partir da primeira aba até #tab-btn-publicar
                titulo_1 = "Título via ArrowRight"
                page.eval_on_selector("#custom-title-input", "(el, v) => { el.value = v; }", titulo_1)
                page.focus("#tab-btn-titulo")
                for _ in range(3):
                    page.keyboard.press("ArrowRight")

                assert page.get_attribute("#tab-btn-publicar", "aria-selected") == "true"
                assert page.input_value("#custom-title-input") == titulo_1
                assert page.text_content("#pack-title-count") == f"{len(titulo_1)} / 100"
                assert page.locator("#pack-empty").is_hidden()

                # 2. Navegação com Home para voltar à primeira aba, editar título,
                #    ir ao fim com End e voltar com ArrowLeft até #tab-btn-publicar
                page.keyboard.press("Home")
                assert page.get_attribute("#tab-btn-titulo", "aria-selected") == "true"

                titulo_2 = "Título via End e ArrowLeft"
                page.eval_on_selector("#custom-title-input", "(el, v) => { el.value = v; }", titulo_2)
                page.focus("#tab-btn-titulo")
                page.keyboard.press("End")
                assert page.get_attribute("#tab-btn-avancado", "aria-selected") == "true"
                for aba in ("transcricao", "publicar"):
                    # Espera cada seleção antes da próxima tecla: sem isso o teste falha de forma intermitente.
                    page.keyboard.press("ArrowLeft")
                    page.wait_for_selector(f'#tab-btn-{aba}[aria-selected="true"]:focus')

                assert page.get_attribute("#tab-btn-publicar", "aria-selected") == "true"
                assert page.input_value("#custom-title-input") == titulo_2
                assert page.text_content("#pack-title-count") == f"{len(titulo_2)} / 100"
                assert page.locator("#pack-empty").is_hidden()

                # 3. Limpar título e voltar via Home + ArrowRight exibe o aviso de pacote vazio
                page.keyboard.press("Home")
                page.eval_on_selector("#custom-title-input", "(el, v) => { el.value = v; }", "")
                page.focus("#tab-btn-titulo")
                for _ in range(3):
                    page.keyboard.press("ArrowRight")

                assert page.input_value("#custom-title-input") == ""
                assert page.text_content("#pack-title-count") == "0 / 100"
                assert not page.locator("#pack-empty").is_hidden()
            finally:
                browser.close()
    finally:
        servidor.shutdown()
        servidor.server_close()
        thread.join(timeout=2)


def test_lista_de_abas_tem_seis_abas_sem_tab_youtube():
    html = _html()
    tablist = re.search(r'<div class="tabs"[^>]*>(.*?)</div>', html, re.S)
    assert tablist is not None
    tabs = re.findall(r'role="tab"[^>]*id="([^"]+)"[^>]*>(.*?)</button>', tablist.group(1), re.S)
    ids = [t[0] for t in tabs]
    labels = [re.sub(r"<[^>]+>", "", t[1]).strip() for t in tabs]
    assert ids == [
        "tab-btn-titulo",
        "tab-btn-vozes",
        "tab-btn-momentos",
        "tab-btn-publicar",
        "tab-btn-transcricao",
        "tab-btn-avancado",
    ]
    assert labels == ["Resumo", "Vozes", "Melhores momentos", "Publicar", "Legenda", "Avançado"]
    assert 'id="tab-youtube"' not in html
    assert 'id="tab-btn-youtube"' not in html


def test_tab_publicar_consolida_titulo_validacao_capitulos_e_miniaturas():
    html = _html()
    start = html.index('id="tab-publicar"')
    end = html.index('id="tab-transcricao"')
    panel = html[start:end]
    for elemento_id in (
        "pack-copy-all",
        "yt-validation",
        "title-options-list",
        "custom-title-input",
        "btn-apply-rename",
        "pack-title-count",
        "pack-desc",
        "pack-desc-count",
        "pack-tags",
        "pack-tags-count",
        "pack-chapters",
        "pack-chapters-count",
        "btn-copy-chapters",
        "btn-save-chapters-txt",
        "thumbnail-card",
        "btn-suggest-thumbnails",
    ):
        assert f'id="{elemento_id}"' in panel, f"Elemento ausente em tab-publicar: {elemento_id}"


def test_sem_ids_orfaos_da_antiga_aba_youtube():
    orfaos = (
        "tab-youtube",
        "tab-btn-youtube",
        "yt-description-box",
        "yt-desc-char-count",
        "btn-copy-yt-desc",
        "btn-copy-yt-tags",
    )
    arquivos = [
        ESTATICOS / "index.html",
        ESTATICOS / "pacote.js",
        ESTATICOS / "tour.js",
        ESTATICOS / "js" / "videos.js",
        ESTATICOS / "js" / "events.js",
        ESTATICOS / "js" / "transcript_edit.js",
    ]
    for arq in arquivos:
        conteudo = arq.read_text(encoding="utf-8")
        for orfao in orfaos:
            assert orfao not in conteudo, f"Referência órfã '{orfao}' encontrada em {arq.name}"
