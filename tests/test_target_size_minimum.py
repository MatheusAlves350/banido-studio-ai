"""Verificações automatizadas de tamanho mínimo de alvo WCAG 2.2 SC 2.5.8 (Técnica C42).

Garante que o token compartilhado ``--target-min: 24px`` esteja definido em ``:root``
no arquivo ``app/static/style.css`` e aplicado aos controles compactos ``.help``,
``.chip-del``, ``.sidebar-search-clear``, ``.btn-chip`` e ``.filter-pill``, mantendo
espaçamento adequado em ``.sidebar-search input`` e ``.btn-chip-wrap``.
"""

import re
from pathlib import Path

STYLE_CSS = Path(__file__).resolve().parent.parent / "app" / "static" / "style.css"


def _extract_block(css_text: str, selector: str) -> str:
    pattern = re.compile(rf"(?:^|\n)\s*{re.escape(selector)}\s*\{{([^}}]*)\}}", re.S)
    match = pattern.search(css_text)
    assert match is not None, f"Bloco CSS não encontrado para: {selector}"
    return match.group(1)


def _extract_px(value: str) -> float:
    match = re.search(r"([0-9]+(?:\.[0-9]+)?)px", value)
    assert match is not None, f"Valor em px não encontrado em: {value}"
    return float(match.group(1))


def test_target_min_token_defined_in_root():
    css = STYLE_CSS.read_text(encoding="utf-8")
    root_block = _extract_block(css, ":root")

    match = re.search(r"--target-min\s*:\s*([^;]+);", root_block)
    assert match is not None, "Token --target-min deve ser definido em :root"
    assert match.group(1).strip() == "24px"
    assert _extract_px(match.group(1)) >= 24.0


def test_compact_square_targets_use_target_min_and_centering():
    css = STYLE_CSS.read_text(encoding="utf-8")

    for selector in (".help", ".chip-del", ".sidebar-search-clear"):
        block = _extract_block(css, selector)
        assert re.search(r"min-width\s*:\s*var\(--target-min\)\s*;", block), (
            f"{selector} deve definir min-width: var(--target-min);"
        )
        assert re.search(r"min-height\s*:\s*var\(--target-min\)\s*;", block), (
            f"{selector} deve definir min-height: var(--target-min);"
        )

    for selector in (".chip-del", ".sidebar-search-clear"):
        block = _extract_block(css, selector)
        assert re.search(r"display\s*:\s*inline-flex\s*;", block), f"{selector} deve usar display: inline-flex;"
        assert re.search(r"align-items\s*:\s*center\s*;", block), f"{selector} deve usar align-items: center;"
        assert re.search(r"justify-content\s*:\s*center\s*;", block), f"{selector} deve usar justify-content: center;"

    help_block = _extract_block(css, ".help")
    assert re.search(r"display\s*:\s*inline-grid\s*;", help_block), ".help deve manter display: inline-grid;"
    assert re.search(r"place-items\s*:\s*center\s*;", help_block), ".help deve manter place-items: center;"
    assert not re.search(r"(?<![a-z-])width\s*:\s*18px\s*;", help_block), ".help não deve fixar width: 18px;"
    assert not re.search(r"(?<![a-z-])height\s*:\s*18px\s*;", help_block), ".help não deve fixar height: 18px;"


def test_chip_and_filter_pill_meet_min_height_and_separation():
    css = STYLE_CSS.read_text(encoding="utf-8")

    btn_chip_block = _extract_block(css, ".btn-chip-wrap .btn-chip, .btn-chip")
    assert re.search(r"min-height\s*:\s*var\(--target-min\)\s*;", btn_chip_block), (
        ".btn-chip deve definir min-height: var(--target-min);"
    )

    filter_pill_block = _extract_block(css, ".filter-pill")
    assert re.search(r"min-height\s*:\s*var\(--target-min\)\s*;", filter_pill_block), (
        ".filter-pill deve definir min-height: var(--target-min);"
    )

    chip_wrap_block = _extract_block(css, ".btn-chip-wrap")
    chip_del_block = _extract_block(css, ".chip-del")
    gap_match = re.search(r"gap\s*:\s*([^;]+);", chip_wrap_block)
    has_gap = gap_match is not None and _extract_px(gap_match.group(1)) >= 2.0
    has_divider = re.search(r"border-(?:left|inline-start)\s*:\s*1px\s+solid\s+[^;]+;", chip_del_block) is not None
    assert has_gap or has_divider, (
        ".btn-chip-wrap deve separar .btn-chip e .chip-del com gap >= 2px ou borda sutil em .chip-del"
    )


def test_sidebar_search_input_padding_avoids_clear_button_overlap():
    css = STYLE_CSS.read_text(encoding="utf-8")
    input_block = _extract_block(css, ".sidebar-search input")

    padding_match = re.search(r"padding\s*:\s*([^;]+);", input_block)
    assert padding_match is not None, ".sidebar-search input deve declarar padding"
    parts = padding_match.group(1).strip().split()
    assert len(parts) == 4, f"Formato inesperado de padding em .sidebar-search input: {parts}"
    padding_right = _extract_px(parts[1])
    assert padding_right >= 34.0, (
        f"padding-right de .sidebar-search input ({padding_right}px) deve ser >= 34px "
        "para não sobrepor .sidebar-search-clear"
    )


def test_btn_tweak_and_accessibility_rules_preserved():
    css = STYLE_CSS.read_text(encoding="utf-8")

    btn_tweak_block = _extract_block(css, ".btn-tweak")
    assert "padding: 2px 7px;" in btn_tweak_block
    assert "border: 1px solid var(--line-control);" in btn_tweak_block

    assert ":focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }" in css
    assert "@media (forced-colors: active)" in css
    assert "button[hidden] { display: none !important; }" in css
