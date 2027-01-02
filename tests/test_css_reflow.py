"""Garante que os grids responsivos e linhas flex atendem WCAG 2.2 SC 1.4.10 Reflow (320px)."""

import re
from pathlib import Path

ESTATICOS = Path(__file__).resolve().parent.parent / "app" / "static"


def _regra_css(conteudo: str, seletor: str) -> str:
    padrao = re.compile(rf"{re.escape(seletor)}\s*\{{([^}}]*)\}}", re.MULTILINE)
    blocos = padrao.findall(conteudo)
    assert blocos, f"Seletor não encontrado no CSS: {seletor}"
    return "\n".join(blocos)


def test_css_grids_limitam_trilhas_com_min_100_porcento():
    style = (ESTATICOS / "style.css").read_text(encoding="utf-8")
    esperados = {
        ".advanced-grid": "minmax(min(220px, 100%), 1fr)",
        ".speaker-cards-grid": "minmax(min(280px, 100%), 1fr)",
        ".highlights-grid": "minmax(min(320px, 100%), 1fr)",
        ".thumbnail-grid": "minmax(min(220px, 100%), 1fr)",
    }
    for seletor, esperado in esperados.items():
        bloco = _regra_css(style, seletor)
        assert esperado in bloco, f"{seletor} deveria conter {esperado!r}, obtido: {bloco!r}"


def test_opcoes_de_titulo_quebram_intrinsecamente():
    style = (ESTATICOS / "style.css").read_text(encoding="utf-8")
    item = _regra_css(style, ".title-option-item")
    assert "flex-wrap: wrap" in item

    texto = _regra_css(style, ".title-option-text")
    assert "min-width: 0" in texto
    assert "overflow-wrap: anywhere" in texto

    acoes = _regra_css(style, ".title-option-actions")
    assert "flex-wrap: wrap" in acoes
    assert "flex-shrink: 0" not in acoes


def test_banner_de_atualizacao_quebra_intrinsecamente():
    updater = (ESTATICOS / "updater.css").read_text(encoding="utf-8")
    banner = _regra_css(updater, ".upd-banner")
    assert "flex-wrap: wrap" in banner

    texto = _regra_css(updater, ".upd-banner-text")
    assert "flex: 1 1 200px" in texto
    assert "min-width: 0" in texto

    acoes = _regra_css(updater, ".upd-banner-actions")
    assert "flex-wrap: wrap" in acoes
    assert "flex-shrink: 0" not in acoes


def test_cabecalhos_de_modal_e_historico_quebram_em_320px():
    style = (ESTATICOS / "style.css").read_text(encoding="utf-8")

    header = _regra_css(style, ".modal-header")
    assert "flex-wrap: wrap" in header

    titulo = _regra_css(style, ".modal-header h3")
    assert "min-width: 0" in titulo
    assert "overflow-wrap: anywhere" in titulo

    acoes = _regra_css(style, ".modal-header-actions")
    assert "flex-wrap: wrap" in acoes

    log_header = _regra_css(style, ".history-log-header")
    assert "flex-wrap: wrap" in log_header


def test_tabela_de_backup_usa_conteiner_rolavel_acessivel():
    style = (ESTATICOS / "style.css").read_text(encoding="utf-8")

    wrap = _regra_css(style, ".ui-table-wrap")
    assert "width: 100%" in wrap
    assert "max-width: 100%" in wrap
    assert "overflow-x: auto" in wrap

    foco = _regra_css(style, ".ui-table-wrap:focus-visible")
    assert "outline:" in foco

    backup_js = (ESTATICOS / "backup.js").read_text(encoding="utf-8")
    padrao_wrap = re.compile(
        r'<div\s+class="ui-table-wrap"\s+tabindex="0"\s+role="region"\s+aria-label="Lista de backups">\s*<table\s+class="ui-table">',
        re.MULTILINE,
    )
    assert padrao_wrap.search(backup_js), (
        'backup.js deve envolver <table class="ui-table"> em '
        '<div class="ui-table-wrap" tabindex="0" role="region" aria-label="Lista de backups">'
    )
    assert "</table></div>" in backup_js or "</table>\n" in backup_js


def _bloco_media(conteudo: str, condicao: str) -> str:
    inicio = conteudo.find(condicao)
    assert inicio != -1, f"Media query não encontrada no CSS: {condicao}"
    abre = conteudo.find("{", inicio)
    assert abre != -1, f"Bloco de media query malformado: {condicao}"
    nivel = 0
    for idx in range(abre, len(conteudo)):
        ch = conteudo[idx]
        if ch == "{":
            nivel += 1
        elif ch == "}":
            nivel -= 1
            if nivel == 0:
                return conteudo[abre + 1 : idx]
    raise AssertionError(f"Bloco de media query sem fechamento: {condicao}")


def test_modal_wide_ativa_rolagem_unificada_em_viewports_compactos():
    style = (ESTATICOS / "style.css").read_text(encoding="utf-8")

    # Mantém o layout desktop em telas amplas
    desktop = _regra_css(style, ".modal-wide")
    assert "height: 82dvh" in desktop
    assert "overflow: hidden" in desktop

    media = _bloco_media(style, "@media (max-width: 820px), (max-height: 520px)")

    modal_wide = _regra_css(media, ".modal-wide")
    assert "height: auto" in modal_wide
    assert "max-height: calc(100dvh - 16px)" in modal_wide
    assert "overflow-y: auto" in modal_wide
    assert "overflow-x: hidden" in modal_wide

    for seletor in (
        ".modal-wide .modal-body",
        ".modal-wide .history-modal-body",
        ".modal-wide .history-log-pane",
        ".modal-wide .cleanup-lists-grid",
        ".modal-wide .cleanup-col",
    ):
        bloco = _regra_css(media, seletor)
        assert "overflow: visible" in bloco, f"{seletor} deve liberar overflow: visible na media query"

    history_body = _regra_css(media, ".modal-wide .history-modal-body")
    assert "grid-template-columns: 1fr" in history_body
    assert "grid-template-rows: auto auto" in history_body

    cleanup_grid = _regra_css(media, ".modal-wide .cleanup-lists-grid")
    assert "grid-template-columns: 1fr" in cleanup_grid
    assert "grid-template-rows: auto auto" in cleanup_grid

    for seletor in (
        ".modal-wide #diag-report-text",
        ".modal-wide .cleanup-file-list",
        ".modal-wide .history-console",
    ):
        bloco = _regra_css(media, seletor)
        assert "min-height:" in bloco, f"{seletor} deve preservar altura mínima legível na media query"


def test_cabecalho_cleanup_e_rodape_diagnostico_quebram_sem_estouro():
    style = (ESTATICOS / "style.css").read_text(encoding="utf-8")

    cleanup_col = _regra_css(style, ".cleanup-col")
    assert "min-width: 0" in cleanup_col

    col_head = _regra_css(style, ".cleanup-col-head")
    assert "flex-wrap: wrap" in col_head

    col_head_title = _regra_css(style, ".cleanup-col-head > span")
    assert "min-width: 0" in col_head_title
    assert "overflow-wrap: anywhere" in col_head_title

    diag_zip = _regra_css(style, ".diag-zip-info")
    assert "flex: 1 1 min(260px, 100%)" in diag_zip
    assert "min-width: 0" in diag_zip
