"""Verificações automatizadas de contraste WCAG 2.2 SC 1.4.11 e G195.

Garante que o token semântico ``--line-control`` (e o alias ``--control-border-color``),
as bordas de controles interativos, os indicadores gráficos, os contornos ``:focus-visible``
e a página ``/login`` atinjam pelo menos 3.0:1 de contraste sem alterar divisores estruturais
nem o modo ``forced-colors: active``.
"""

import re
from pathlib import Path

from app import security

STATIC_DIR = Path(__file__).resolve().parent.parent / "app" / "static"
STYLE_CSS = STATIC_DIR / "style.css"
UPDATER_CSS = STATIC_DIR / "updater.css"
DIAGNOSTICS_JS = STATIC_DIR / "diagnostics.js"


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(ch * 2 for ch in cleaned)
    return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))


def _relative_luminance(rgb: tuple[int, int, int]) -> float:
    def _channel(value: int) -> float:
        srgb = value / 255.0
        return srgb / 12.92 if srgb <= 0.04045 else ((srgb + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def _contrast_ratio(fg: tuple[int, int, int], bg: tuple[int, int, int]) -> float:
    l1 = _relative_luminance(fg)
    l2 = _relative_luminance(bg)
    lighter, darker = (l1, l2) if l1 >= l2 else (l2, l1)
    return (lighter + 0.05) / (darker + 0.05)


def _blend_alpha(fg: tuple[int, int, int], bg: tuple[int, int, int], alpha: float) -> tuple[int, int, int]:
    return (
        round(fg[0] * alpha + bg[0] * (1.0 - alpha)),
        round(fg[1] * alpha + bg[1] * (1.0 - alpha)),
        round(fg[2] * alpha + bg[2] * (1.0 - alpha)),
    )


def _extract_block(css_text: str, selector: str) -> str:
    pattern = re.compile(rf"(?:^|\n)\s*{re.escape(selector)}\s*\{{([^}}]*)\}}", re.S)
    match = pattern.search(css_text)
    assert match is not None, f"Bloco CSS não encontrado para: {selector}"
    return match.group(1)


def _extract_vars(block: str) -> dict[str, str]:
    return dict(re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;]+);", block))


def _resolve_var(name: str, theme_vars: dict[str, str]) -> str:
    value = theme_vars[name].strip()
    seen: set[str] = set()
    while value.startswith("var("):
        ref = value[4:-1].split(",")[0].strip()
        assert ref not in seen, f"Ciclo de variáveis CSS em {ref}"
        seen.add(ref)
        value = theme_vars[ref].strip()
    return value


def _load_theme_vars() -> tuple[dict[str, str], dict[str, str]]:
    css = STYLE_CSS.read_text(encoding="utf-8")
    dark_vars = _extract_vars(_extract_block(css, ":root"))
    light_overrides = _extract_vars(_extract_block(css, ':root[data-theme="light"]'))
    light_vars = {**dark_vars, **light_overrides}
    return dark_vars, light_vars


def test_line_control_token_and_alias_meet_non_text_contrast():
    dark_vars, light_vars = _load_theme_vars()

    assert dark_vars["--line-control"].lower() == "#828b98"
    assert light_vars["--line-control"].lower() == "#736f65"
    assert dark_vars["--control-border-color"] == "var(--line-control)"

    surfaces = ("--bg", "--panel", "--panel-2", "--bg-sidebar")
    for theme_name, theme_vars in (("dark", dark_vars), ("light", light_vars)):
        border_rgb = _hex_to_rgb(_resolve_var("--line-control", theme_vars))
        alias_rgb = _hex_to_rgb(_resolve_var("--control-border-color", theme_vars))
        assert alias_rgb == border_rgb

        for surface in surfaces:
            surface_rgb = _hex_to_rgb(_resolve_var(surface, theme_vars))
            ratio = _contrast_ratio(border_rgb, surface_rgb)
            assert ratio >= 3.0, f"{theme_name} --line-control vs {surface}: {ratio:.2f}:1 (< 3.0:1)"

        # .btn-danger usa var(--err) sólido contra --panel e --bg
        err_rgb = _hex_to_rgb(_resolve_var("--err", theme_vars))
        for surface in ("--bg", "--panel", "--panel-2"):
            ratio = _contrast_ratio(err_rgb, _hex_to_rgb(_resolve_var(surface, theme_vars)))
            assert ratio >= 3.0, f"{theme_name} --err vs {surface}: {ratio:.2f}:1 (< 3.0:1)"

        # Hover em controles fortalece para --muted
        muted_rgb = _hex_to_rgb(_resolve_var("--muted", theme_vars))
        ratio_hover = _contrast_ratio(muted_rgb, _hex_to_rgb(_resolve_var("--panel-2", theme_vars)))
        assert ratio_hover >= 3.0, f"{theme_name} --muted vs --panel-2: {ratio_hover:.2f}:1 (< 3.0:1)"

        # Contorno :focus-visible usa --accent (G195)
        accent_rgb = _hex_to_rgb(_resolve_var("--accent", theme_vars))
        for surface in surfaces:
            ratio_focus = _contrast_ratio(accent_rgb, _hex_to_rgb(_resolve_var(surface, theme_vars)))
            assert ratio_focus >= 3.0, f"{theme_name} :focus-visible --accent vs {surface}: {ratio_focus:.2f}:1"


def test_interactive_controls_use_line_control_and_solid_err_in_style_css():
    css = STYLE_CSS.read_text(encoding="utf-8")

    expected_line_control_selectors = [
        'input[type="text"], input[type="search"], input[type="password"], input[type="number"], select, textarea',
        ".btn-primary, .btn-secondary, .btn-settings, .btn-cut, .btn-danger, .btn-close",
        ".btn-chip-wrap",
        ".help",
        "progress.progress-bar",
        ".title-option-item",
        ".btn-tweak",
        ".clip-preview-timeline",
        '.fila-card input[type="time"]',
        ".obs-layout",
        ".diag-report-text",
    ]
    for selector in expected_line_control_selectors:
        block = _extract_block(css, selector)
        assert "border: 1px solid var(--line-control);" in block, (
            f"Seletor {selector} deve usar border: 1px solid var(--line-control);"
        )

    btn_danger = _extract_block(css, ".btn-danger")
    assert "border-color: var(--err);" in btn_danger
    assert "color-mix(" not in btn_danger

    title_hover = _extract_block(css, ".title-option-item:hover")
    assert "border-color: var(--muted);" in title_hover

    fila_time = _extract_block(css, '.fila-card input[type="time"]')
    assert "color-scheme: dark" not in fila_time
    assert "color-scheme" not in fila_time


def test_clip_preview_speech_opacity_and_contrast():
    css = STYLE_CSS.read_text(encoding="utf-8")
    block = _extract_block(css, ".clip-preview-speech")
    opacity_match = re.search(r"opacity\s*:\s*([0-9.]+)", block)
    assert opacity_match is not None
    opacity = float(opacity_match.group(1))
    assert opacity >= 0.8

    dark_vars, light_vars = _load_theme_vars()
    for theme_name, theme_vars in (("dark", dark_vars), ("light", light_vars)):
        muted_rgb = _hex_to_rgb(_resolve_var("--muted", theme_vars))
        sidebar_rgb = _hex_to_rgb(_resolve_var("--bg-sidebar", theme_vars))
        blended = _blend_alpha(muted_rgb, sidebar_rgb, opacity)
        ratio = _contrast_ratio(blended, sidebar_rgb)
        assert ratio >= 3.0, f"{theme_name} .clip-preview-speech vs --bg-sidebar: {ratio:.2f}:1 (< 3.0:1)"


def test_updater_buttons_use_control_border_color_with_fallback():
    css = UPDATER_CSS.read_text(encoding="utf-8")
    style_css = STYLE_CSS.read_text(encoding="utf-8")

    version_btn = _extract_block(css, ".upd-version-btn")
    assert "border: 1px solid var(--control-border-color, #828b98);" in version_btn

    # Divisores estruturais do atualizador continuam com --border-color
    banner = _extract_block(css, ".upd-banner")
    assert "--control-border-color" not in banner

    # Classes paralelas de botão e modal removidas em favor do sistema compartilhado
    for removed in (".upd-btn", "dialog.upd-modal", ".upd-modal-head", ".upd-modal-foot", ".upd-modal-body"):
        assert removed not in css
    assert "dialog.upd-dialog" not in style_css


def test_structural_borders_and_forced_colors_preserved():
    css = STYLE_CSS.read_text(encoding="utf-8")

    for selector in (".card", ".setup-check", ".sidebar", ".topbar", ".modal-header", ".modal-footer", ".ui-table td"):
        block = _extract_block(css, selector)
        assert "--line-control" not in block, f"Borda estrutural {selector} não deve usar --line-control"
        assert "var(--line" in block

    assert ":focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }" in css
    assert "@media (forced-colors: active)" in css
    assert "border-color: CanvasText;" in css


def test_login_page_html_contrast_focus_visible_and_isolation():
    html = security.login_page_html()

    # Não-objetivo de segurança: /login nunca deve carregar style.css
    assert "style.css" not in html
    assert "border:1px solid #828b98" in html
    assert ":focus-visible{outline:2px solid #f0be4a;outline-offset:2px}" in html

    border_rgb = _hex_to_rgb("#828b98")
    form_rgb = _hex_to_rgb("#1b1b1b")
    input_bg_rgb = _hex_to_rgb("#0e0e0e")
    focus_rgb = _hex_to_rgb("#f0be4a")

    assert _contrast_ratio(border_rgb, form_rgb) >= 3.0
    assert _contrast_ratio(border_rgb, input_bg_rgb) >= 3.0
    assert _contrast_ratio(focus_rgb, form_rgb) >= 3.0


def test_diagnostics_sidebar_button_inherits_btn_settings_border():
    js = DIAGNOSTICS_JS.read_text(encoding="utf-8")
    header = re.search(r'if\s*\(\s*footer\s*&&\s*!\$\("btn-open-diagnostics"\)\s*\)\s*\{', js)
    assert header is not None, "Bloco de criação de #btn-open-diagnostics não encontrado em diagnostics.js"

    depth = 1
    idx = header.end()
    while idx < len(js) and depth > 0:
        if js[idx] == "{":
            depth += 1
        elif js[idx] == "}":
            depth -= 1
        idx += 1
    assert depth == 0, "Chaves desbalanceadas no bloco de #btn-open-diagnostics em diagnostics.js"
    block = js[header.end() : idx - 1]

    assert 'b.id = "btn-open-diagnostics";' in block
    assert 'b.className = "btn-settings";' in block
    assert "borderColor" not in block
    assert "border-color" not in block
    assert "style.border" not in block
    assert "rgba(" not in block

    css = STYLE_CSS.read_text(encoding="utf-8")
    hover_block = _extract_block(
        css,
        ".btn-secondary:hover:not(:disabled), .btn-settings:hover, .btn-cut:hover:not(:disabled), .btn-close:hover",
    )
    assert "border-color: var(--muted);" in hover_block

    dark_vars, light_vars = _load_theme_vars()
    for theme_name, theme_vars in (("dark", dark_vars), ("light", light_vars)):
        muted_rgb = _hex_to_rgb(_resolve_var("--muted", theme_vars))
        sidebar_rgb = _hex_to_rgb(_resolve_var("--bg-sidebar", theme_vars))
        ratio_hover = _contrast_ratio(muted_rgb, sidebar_rgb)
        assert ratio_hover >= 3.0, (
            f"{theme_name} .btn-settings:hover --muted vs --bg-sidebar: {ratio_hover:.2f}:1 (< 3.0:1)"
        )


def test_btn_settings_state_borders_are_solid_and_meet_non_text_contrast():
    css = STYLE_CSS.read_text(encoding="utf-8")
    dark_vars, light_vars = _load_theme_vars()

    state_tokens = (
        (".btn-settings.is-error", "--err"),
        (".btn-settings.is-ok", "--ok"),
        (".btn-settings.is-warn", "--warn"),
        (".btn-settings.is-accent", "--accent"),
    )

    for selector, token in state_tokens:
        block = _extract_block(css, selector)
        assert f"border-color: var({token});" in block, (
            f"Seletor {selector} deve usar border-color: var({token}); sólido"
        )
        assert "color-mix(" not in block, f"Seletor {selector} não deve usar color-mix() na borda"

        for theme_name, theme_vars in (("dark", dark_vars), ("light", light_vars)):
            border_rgb = _hex_to_rgb(_resolve_var(token, theme_vars))
            for surface in ("--bg-sidebar", "--panel"):
                surface_rgb = _hex_to_rgb(_resolve_var(surface, theme_vars))
                ratio = _contrast_ratio(border_rgb, surface_rgb)
                assert ratio >= 3.0, f"{theme_name} {selector} ({token}) vs {surface}: {ratio:.2f}:1 (< 3.0:1)"
