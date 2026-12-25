"""Item E8: tour inicial de 4 passos e dicas contextuais (verificação estática; o comportamento foi conferido no navegador)."""

import re
from pathlib import Path

ESTATICOS = Path(__file__).resolve().parent.parent / "app" / "static"


def _js():
    return (ESTATICOS / "tour.js").read_text(encoding="utf-8")


def test_script_carregado_por_ultimo_entre_os_do_painel():
    html = (ESTATICOS / "index.html").read_text(encoding="utf-8")
    assert html.index("/static/js/settings.js") < html.index("/static/tour.js")
    assert (ESTATICOS / "tour.js").is_file()


def test_tour_tem_quatro_passos_com_texto_curto():
    js = _js()
    bloco = js[js.index("passos: [") : js.index("botoes:")]
    assert len(re.findall(r"titulo:", bloco)) == 4
    for texto in re.findall(r'texto: "([^"]+)"', bloco):
        assert len(texto) <= 190, texto


def test_dicas_tem_botao_entendi_e_so_aparecem_uma_vez_por_tela():
    js = _js()
    assert '"Entendi"' in js
    assert "dicasVistas().includes(tela)" in js
    bloco_dicas = js[js.index("const DICAS = {") : js.index("};", js.index("const DICAS = {"))]
    assert not re.search(r'\binicio:\s*"', bloco_dicas)
    for tela in ("processar", "vozes", "publicar"):
        assert re.search(rf'\b{tela}:\s*"', bloco_dicas)


def test_estado_fica_no_navegador_e_o_armazenamento_pode_falhar():
    js = _js()
    assert "localStorage" in js
    # leitura e gravação protegidas com try/catch (navegador pode bloquear o armazenamento)
    assert js.count("try {") >= 3
    assert "fetch(" not in js  # nada sai do navegador


def test_tem_botao_para_mostrar_o_tour_de_novo_e_nao_abre_sobre_janelas():
    js = _js()
    assert "Mostrar o tour de novo" in js
    assert "haModalAberto()" in js


def test_tour_nao_abre_automaticamente_e_filtra_passos_visiveis():
    js = _js()
    assert 'addEventListener("close"' not in js
    bloco_verificar = js[js.index("function verificar()") : js.index("function agendarVerificar()")]
    assert "abrirTour(" not in bloco_verificar
    bloco_dom = js[js.index('addEventListener("DOMContentLoaded"') :]
    assert "setTimeout(verificar" not in bloco_dom
    assert "passosVisiveis()" in js
    assert "resolverAlvo(p.alvo)" in js
    assert "window.BanidoTour" in js


def test_setup_inicial_em_linha_sem_abrir_modal_automaticamente():
    setup_js = (ESTATICOS / "setup.js").read_text(encoding="utf-8")
    html = (ESTATICOS / "index.html").read_text(encoding="utf-8")
    assert "setup-inline-card" in html
    assert "showInlineSetup()" in setup_js
    assert "if (info && info.needs_setup) open();" not in setup_js
    assert 'openDialogModal($("setup-modal"))' in setup_js
    assert "loadSetupCheck" in setup_js


def test_tour_fecha_com_escape_sem_fechar_sobre_modal_ou_ajuda():
    js = _js()
    assert 'setAttribute("popover", "manual")' in js
    assert 'setAttribute("open", "")' in js
    assert 'addEventListener("keydown"' in js
    assert 'e.key !== "Escape"' in js
    assert "haModalAberto()" in js
    assert ".help-popover:popover-open" in js
    assert "e.preventDefault();" in js
    assert "fecharTour(true);" in js


def test_tour_salva_e_restaura_foco_ao_fechar():
    js = _js()
    abrir_bloco = js[js.index("function abrirTour") : js.index("function onTourClick")]
    assert "document.activeElement" in abrir_bloco
    assert abrir_bloco.index("document.activeElement") < abrir_bloco.index("mostrarPasso")

    fechar_bloco = js[js.index("function fecharTour") : js.index("function mostrarPasso")]
    assert "card.contains(document.activeElement)" in fechar_bloco
    assert fechar_bloco.index("card.contains(document.activeElement)") < fechar_bloco.index("card.remove()")
    assert '$("btn-tour-de-novo")' in fechar_bloco
    assert ".focus()" in fechar_bloco


def test_utils_tem_scroll_com_movimento_reduzido_usado_pelos_scripts():
    html = (ESTATICOS / "index.html").read_text(encoding="utf-8")
    utils_idx = html.index("/static/js/utils.js")
    for script in (
        "/static/js/events.js",
        "/static/js/transcript.js",
        "/static/guide.js",
        "/static/env-settings.js",
        "/static/tour.js",
    ):
        assert utils_idx < html.index(script)

    utils_js = (ESTATICOS / "js" / "utils.js").read_text(encoding="utf-8")
    assert "function scrollIntoViewRespectingMotion(el, options = {})" in utils_js
    assert 'window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches' in utils_js
    assert 'reduced ? "auto" : "smooth"' in utils_js

    for rel in (
        "tour.js",
        "guide.js",
        "js/events.js",
        "js/transcript.js",
        "env-settings.js",
    ):
        src = (ESTATICOS / rel).read_text(encoding="utf-8")
        assert "scrollIntoViewRespectingMotion(" in src, rel
        assert 'behavior: "smooth"' not in src, rel
