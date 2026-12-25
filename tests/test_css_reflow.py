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
