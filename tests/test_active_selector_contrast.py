"""Verificações automatizadas de contraste WCAG 2.1/2.2 AA para seletores ativos.

Garante que:
- ``.filter-pill.is-active``, ``.filter-pill[aria-pressed="true"]`` e ``.cut-seg-btn.is-active``
  usem texto principal (``var(--text)``) com borda reforçada sobre ``var(--accent-soft)``,
  atingindo contraste >= 4.5:1 (SC 1.4.3) nos temas claro e escuro.
- Exista um único bloco ``@media (forced-colors: active)`` ao final de ``app/static/style.css``,
  após todas as regras de componentes, ``@media (max-width: 720px)`` e ``@media (prefers-contrast: more)``.
- Os quatro grupos de seletores ativos (filtros, botões segmentados de corte, predefinições
  verticais e abas de Configurações) recebam destaque do sistema (``Highlight`` / ``HighlightText``)
  em ``forced-colors: active`` e borda reforçada ``2px solid var(--accent)`` em ``prefers-contrast: more``.
"""

import re
from pathlib import Path

from tests.test_control_border_contrast import (
    _blend_alpha,
    _contrast_ratio,
    _extract_block,
    _hex_to_rgb,
    _load_theme_vars,
    _resolve_var,
)

STYLE_CSS = Path(__file__).resolve().parent.parent / "app" / "static" / "style.css"

ACTIVE_SELECTORS = (
    ".filter-pill.is-active",
    '.filter-pill[aria-pressed="true"]',
    ".cut-seg-btn.is-active",
    ".vertical-preset-btn.is-active",
    '.settings-nav-item[aria-selected="true"]',
)


def _extract_media_blocks(css_text: str, media_query: str) -> list[tuple[int, str]]:
    """Retorna ``(posicao_inicio, corpo)`` de todos os blocos ``@media (<media_query>)``."""
    pattern = re.compile(rf"@media\s*\(\s*{re.escape(media_query)}\s*\)\s*\{{", re.S)
    blocks: list[tuple[int, str]] = []
    for match in pattern.finditer(css_text):
        depth = 1
        idx = match.end()
        while idx < len(css_text) and depth > 0:
            if css_text[idx] == "{":
                depth += 1
            elif css_text[idx] == "}":
                depth -= 1
            idx += 1
        assert depth == 0, f"Chaves desbalanceadas em @media ({media_query})"
        blocks.append((match.start(), css_text[match.end() : idx - 1]))
    return blocks


def _parse_rules(css_body: str) -> list[tuple[list[str], str]]:
    """Extrai pares ``(lista_de_seletores, declaracoes)`` de um bloco CSS plano."""
    cleaned = re.sub(r"/\*.*?\*/", "", css_body, flags=re.S)
    rules: list[tuple[list[str], str]] = []
    for match in re.finditer(r"([^{}]+?)\s*\{([^{}]*)\}", cleaned, re.S):
        selectors = [re.sub(r"\s+", " ", s.strip()) for s in match.group(1).split(",") if s.strip()]
        declarations = match.group(2)
        rules.append((selectors, declarations))
    return rules


def _parse_declarations(decl_block: str) -> dict[str, str]:
    decls: dict[str, str] = {}
    for prop, value in re.findall(r"([a-z-]+)\s*:\s*([^;]+);", decl_block):
        decls[prop.strip().lower()] = re.sub(r"\s+", " ", value.strip())
    return decls


def _extract_accent_soft_alpha(accent_soft_value: str) -> float:
    match = re.search(r"(\d+(?:\.\d+)?)%", accent_soft_value)
    assert match is not None, f"Porcentagem não encontrada em --accent-soft: {accent_soft_value}"
    return float(match.group(1)) / 100.0


def test_active_filter_pill_and_cut_seg_use_primary_text_with_reinforced_border_and_aa_contrast():
    css = STYLE_CSS.read_text(encoding="utf-8")
    dark_vars, light_vars = _load_theme_vars()

    filter_block = _extract_block(css, '.filter-pill.is-active,\n.filter-pill[aria-pressed="true"]')
    cut_block = _extract_block(css, ".cut-seg-btn.is-active")

    for name, block in (
        ('.filter-pill.is-active, .filter-pill[aria-pressed="true"]', filter_block),
        (".cut-seg-btn.is-active", cut_block),
    ):
        decls = _parse_declarations(block)
        assert decls.get("color") == "var(--text)", f"{name} deve usar color: var(--text)"
        assert decls.get("background") == "var(--accent-soft)", f"{name} deve usar background: var(--accent-soft)"
        assert decls.get("border-color") == "var(--accent)", f"{name} deve usar border-color: var(--accent)"
        assert decls.get("box-shadow") == "inset 0 0 0 1px var(--accent)", (
            f"{name} deve reforçar a borda com box-shadow: inset 0 0 0 1px var(--accent)"
        )

    alpha = _extract_accent_soft_alpha(dark_vars["--accent-soft"])

    # Verifica contraste >= 4.5:1 nos temas claro e escuro contra as superfícies reais
    # (.filter-pill sobre --bg-sidebar; .cut-seg-btn sobre --panel)
    for theme_name, theme_vars in (("light", light_vars), ("dark", dark_vars)):
        text_rgb = _hex_to_rgb(_resolve_var("--text", theme_vars))
        accent_rgb = _hex_to_rgb(_resolve_var("--accent", theme_vars))
        for surface in ("--bg-sidebar", "--panel"):
            surface_rgb = _hex_to_rgb(_resolve_var(surface, theme_vars))
            effective_bg = _blend_alpha(accent_rgb, surface_rgb, alpha)
            ratio = _contrast_ratio(text_rgb, effective_bg)
            assert ratio >= 4.5, f"{theme_name} var(--text) sobre --accent-soft em {surface}: {ratio:.2f}:1 (< 4.5:1)"
            if theme_name == "light" and surface == "--bg-sidebar":
                assert ratio >= 10.0, f"Contraste esperado > 10:1 no tema claro, obtido {ratio:.2f}:1"


def test_single_forced_colors_block_placed_at_end_after_components_and_media_queries():
    css = STYLE_CSS.read_text(encoding="utf-8")

    forced_blocks = _extract_media_blocks(css, "forced-colors: active")
    assert len(forced_blocks) == 1, (
        f"Esperado exatamente 1 bloco @media (forced-colors: active) consolidado, encontrados {len(forced_blocks)}"
    )
    forced_start, _ = forced_blocks[0]

    # Deve aparecer depois de todas as regras base dos quatro grupos de seletores
    preceding_markers = (
        ".filter-pill.is-active",
        ".cut-seg-btn.is-active",
        ".vertical-preset-btn.is-active",
        '.settings-nav-item[aria-selected="true"]',
        "@media (max-width: 720px)",
        "@media (prefers-contrast: more)",
    )
    before_forced = css[:forced_start]
    for marker in preceding_markers:
        assert marker in before_forced, (
            f"Regra/bloco '{marker}' deve aparecer antes do bloco final @media (forced-colors: active)"
        )

    # Nenhuma regra desses seletores pode aparecer depois do bloco forced-colors
    after_forced_start = css[forced_start:]
    # Remove o próprio bloco forced-colors para inspecionar o restante do arquivo
    _, forced_body = forced_blocks[0]
    after_forced = after_forced_start[after_forced_start.find(forced_body) + len(forced_body) :]
    for selector in ACTIVE_SELECTORS:
        assert selector not in after_forced, (
            f"Seletor '{selector}' não pode reaparecer após @media (forced-colors: active)"
        )


def test_forced_colors_covers_all_four_active_selector_groups_and_preset_icon():
    css = STYLE_CSS.read_text(encoding="utf-8")
    forced_blocks = _extract_media_blocks(css, "forced-colors: active")
    assert len(forced_blocks) == 1
    _, forced_body = forced_blocks[0]

    rules = _parse_rules(forced_body)

    def _effective_decls(target_selector: str) -> dict[str, str]:
        merged: dict[str, str] = {}
        for selectors, decl_block in rules:
            if target_selector in selectors:
                merged.update(_parse_declarations(decl_block))
        return merged

    for selector in ACTIVE_SELECTORS:
        decls = _effective_decls(selector)
        assert decls.get("forced-color-adjust") == "none", (
            f"{selector} precisa de forced-color-adjust: none em forced-colors para evitar backplate sobre HighlightText"
        )
        assert decls.get("background") == "Highlight", f"{selector} precisa de background: Highlight em forced-colors"
        assert decls.get("color") == "HighlightText", f"{selector} precisa de color: HighlightText em forced-colors"
        assert decls.get("border-color") == "Highlight", (
            f"{selector} precisa de border-color: Highlight em forced-colors"
        )
        assert decls.get("box-shadow") == "none", f"{selector} precisa de box-shadow: none em forced-colors"

    # Ícone interno do preset vertical ativo precisa manter contraste contra Highlight
    icon_decls = _effective_decls(".vertical-preset-btn.is-active .preset-icon")
    assert icon_decls.get("border-color") == "HighlightText", (
        ".vertical-preset-btn.is-active .preset-icon precisa de border-color: HighlightText em forced-colors"
    )

    span_decls = _effective_decls(".vertical-preset-btn.is-active .preset-icon > span")
    assert span_decls.get("background") == "HighlightText", (
        ".vertical-preset-btn.is-active .preset-icon > span precisa de background: HighlightText em forced-colors"
    )

    # Garante que regras legadas importantes de alto contraste foram preservadas na consolidação
    for legacy_selector in (".btn-primary", ".flow-step.is-current", ".status-indicator"):
        assert _effective_decls(legacy_selector), (
            f"Regra legada '{legacy_selector}' deve permanecer no bloco @media (forced-colors: active)"
        )


def test_prefers_contrast_more_reinforces_active_borders_for_all_four_groups():
    css = STYLE_CSS.read_text(encoding="utf-8")
    contrast_blocks = _extract_media_blocks(css, "prefers-contrast: more")
    assert len(contrast_blocks) >= 1, "Bloco @media (prefers-contrast: more) não encontrado em style.css"

    merged_by_selector: dict[str, dict[str, str]] = {}
    for _, body in contrast_blocks:
        for selectors, decl_block in _parse_rules(body):
            decls = _parse_declarations(decl_block)
            for sel in selectors:
                merged_by_selector.setdefault(sel, {}).update(decls)

    for selector in ACTIVE_SELECTORS:
        decls = merged_by_selector.get(selector, {})
        assert decls.get("border") == "2px solid var(--accent)", (
            f"{selector} deve usar border: 2px solid var(--accent) em @media (prefers-contrast: more)"
        )
