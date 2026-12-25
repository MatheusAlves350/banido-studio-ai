"""Guarda de segurança da interface: todo valor colocado dentro de um innerHTML
ou de um helper que monta HTML precisa passar por escapeHtml/esc, virar número,
ou estar na lista abaixo (trechos de HTML montados pelo próprio programa, já escapados na origem)."""

import re
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"

SAFE_CALL_RE = re.compile(r"^(escapeHtml|esc|escHtml|Number|Math\.(?:round|floor|ceil))\(")
MAP_ESC_JOIN_RE = re.compile(r"^[\w.]+\.map\((?:esc|escapeHtml|escHtml)\)\.join\((?:\"[^\"]*\"|'[^']*')\)$")
QUOTED_STR_RE = re.compile(r'^(?:"[^"\\]*(?:\\.[^"\\]*)*"|\'[^\'\\]*(?:\\.[^\'\\]*)*\')$')
NUMERIC_OR_RE = re.compile(r"^Number\([^)]+\)\s*\|\|\s*0$")

# Expressões aceitas sem escape: HTML interno, classes fixas ou valores já escapados.
ALLOWED = {
    "vozes",
    "badgeHtml",
    "badgeCls",
    "tsHtml",
    "tagsHtml",
    "statusBadge",
    "statusCls",
    "audioNormTag",
    "aviso",
    "layouts",
    "rows",
    "hideAttrs",
    "ts",
    "spk",
    "i",
    "speakers.length",
    "formatDuration(j.elapsed_sec)",
    "_formatCleanupSize(item.total_bytes)",
    "_formatCleanupSize(item.delete_bytes)",
    "_formatCleanupSize(current.total_bytes)",
    "_formatCleanupSize(current.keep_bytes)",
    "_formatCleanupSize(current.delete_bytes)",
    "_formatCleanupSize(file.size_bytes)",
    "obsDir",  # já passou por escapeHtml na linha anterior
    "badgeStyle[j.status]",  # HTML fixo do mapa badgeStyle
    "safe",  # já passou por escapeHtml(line) em colorizeLogHtml (utils.js)
    # helpers de env-settings.js (todos constroem HTML escapando com esc())
    "key",
    "id",
    "opts",
    "ph",
    "input",
    "pick",
    "help",
    "opt",
    "inner",
    "controlHtml(f, value)",
    # helpers de fila.js (já escapados)
    "erro",
    "tirar",
    "nextHtml",
    # helper de guide.js
    "STATUS_TEXT[i.status]",
}
ALLOWED_PREFIXES = ('edit ? \'<button type="button" class="btn-secondary btn-sm" data-act="',)


def _scan_backtick(src, start):
    """Dado o índice logo após a crase inicial, retorna o índice da crase final."""
    j, depth, n = start, 0, len(src)
    while j < n:
        ch = src[j]
        if ch == "\\":
            j += 2
            continue
        if ch == "$" and j + 1 < n and src[j + 1] == "{":
            depth += 1
            j += 2
            continue
        if ch == "{" and depth:
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
        elif ch == "`" and not depth:
            return j
        j += 1
    return n


def _is_balanced_single_call(expr):
    m = SAFE_CALL_RE.match(expr)
    if not m:
        return False
    i, depth, n = m.end(), 1, len(expr)
    while i < n and depth:
        ch = expr[i]
        if ch in ('"', "'"):
            q = ch
            i += 1
            while i < n and expr[i] != q:
                i += 2 if expr[i] == "\\" else 1
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        i += 1
    return depth == 0 and expr[i:].strip() == ""


def _split_top_level_ternary(expr):
    """Se expr for `cond ? a : b` no nível superior, retorna (a, b); senão None."""
    depth_p = depth_b = depth_c = 0
    q_idx = None
    i, n = 0, len(expr)
    while i < n:
        ch = expr[i]
        if ch in ('"', "'"):
            q = ch
            i += 1
            while i < n and expr[i] != q:
                i += 2 if expr[i] == "\\" else 1
        elif ch == "`":
            i = _scan_backtick(expr, i + 1)
        elif ch == "(":
            depth_p += 1
        elif ch == ")":
            depth_p -= 1
        elif ch == "[":
            depth_b += 1
        elif ch == "]":
            depth_b -= 1
        elif ch == "{":
            depth_c += 1
        elif ch == "}":
            depth_c -= 1
        elif not (depth_p or depth_b or depth_c):
            if ch == "?" and q_idx is None:
                # Ignorar optional chaining (?.) e nullish coalescing (??)
                nxt = expr[i + 1] if i + 1 < n else ""
                if nxt not in (".", "?"):
                    q_idx = i
            elif ch == ":" and q_idx is not None:
                return expr[q_idx + 1 : i].strip(), expr[i + 1 :].strip()
        i += 1
    return None


def _templates(src):
    seen = set()
    # 1) innerHTML = `...` e innerHTML = ... (ex.: "<ul>" + arr.map(x => `...`).join("") + "</ul>")
    for m in re.finditer(r"innerHTML\s*\+?=\s*", src):
        pos = m.end()
        while pos < len(src):
            ch = src[pos]
            if ch in ('"', "'"):
                q = ch
                pos += 1
                while pos < len(src) and src[pos] != q:
                    pos += 2 if src[pos] == "\\" else 1
                pos += 1
                continue
            if ch == "`":
                end = _scan_backtick(src, pos + 1)
                key = (pos, end)
                if key not in seen:
                    seen.add(key)
                    yield src.count("\n", 0, pos) + 1, src[pos + 1 : end]
                pos = end + 1
                continue
            if ch == ";":
                break
            pos += 1
    # 2) return `...` de funções helper que devolvem trechos de HTML
    for m in re.finditer(r"\breturn\s*`", src):
        pos = m.end() - 1
        end = _scan_backtick(src, m.end())
        tpl = src[m.end() : end]
        if re.search(r"<[a-zA-Z/]", tpl) and (pos, end) not in seen:
            seen.add((pos, end))
            yield src.count("\n", 0, pos) + 1, tpl
    # 3) .map(... => `...`) que montam trechos de HTML em variáveis antes de innerHTML
    for m in re.finditer(r"\.map\([^`]*=>\s*`", src):
        pos = m.end() - 1
        end = _scan_backtick(src, m.end())
        tpl = src[m.end() : end]
        if re.search(r"<[a-zA-Z/]", tpl) and (pos, end) not in seen:
            seen.add((pos, end))
            yield src.count("\n", 0, pos) + 1, tpl


def _exprs(tpl):
    k = 0
    while (k := tpl.find("${", k)) >= 0:
        e, d = k + 2, 1
        while d and e < len(tpl):
            ch = tpl[e]
            if ch in ('"', "'"):
                q = ch
                e += 1
                while e < len(tpl) and tpl[e] != q:
                    e += 2 if tpl[e] == "\\" else 1
            elif ch == "`":
                e = _scan_backtick(tpl, e + 1)
            else:
                d += {"{": 1, "}": -1}.get(ch, 0)
            e += 1
        yield tpl[k + 2 : e - 1].strip()
        k = e


def _nested_templates(expr):
    """Retorna todos os template literals de nível superior dentro de expr."""
    out = []
    i, n = 0, len(expr)
    while i < n:
        ch = expr[i]
        if ch in ('"', "'"):
            q = ch
            i += 1
            while i < n and expr[i] != q:
                i += 2 if expr[i] == "\\" else 1
        elif ch == "`":
            end = _scan_backtick(expr, i + 1)
            out.append(expr[i + 1 : end])
            i = end
        i += 1
    return out


def _validar_expr(expr):
    """Retorna lista de subexpressões sem escape dentro de expr."""
    if not expr:
        return []
    if expr in ALLOWED or expr.startswith(ALLOWED_PREFIXES):
        return []
    if QUOTED_STR_RE.match(expr) or _is_balanced_single_call(expr) or NUMERIC_OR_RE.match(expr):
        return []
    if MAP_ESC_JOIN_RE.match(expr):
        return []
    if "||" in expr:
        parts = [p.strip() for p in expr.split("||")]
        if len(parts) > 1 and all(not _validar_expr(p) for p in parts):
            return []
    tern = _split_top_level_ternary(expr)
    if tern is not None:
        a, b = tern
        return _validar_expr(a) + _validar_expr(b)
    if expr.startswith("`") and expr.endswith("`") and _scan_backtick(expr, 1) == len(expr) - 1:
        erros = []
        for sub in _exprs(expr[1:-1]):
            erros.extend(_validar_expr(sub))
        return erros
    if ".map(" in expr:
        nested = _nested_templates(expr)
        if nested:
            erros = []
            for tpl in nested:
                for sub in _exprs(tpl):
                    erros.extend(_validar_expr(sub))
            return erros
    return [expr]


def _problemas_em_fonte(nome, src):
    problemas = []
    for line, tpl in _templates(src):
        for expr in _exprs(tpl):
            for ruim in _validar_expr(expr):
                problemas.append(f"{nome}:{line}: ${{{ruim[:70]}}}")
    return problemas


def test_interpolacoes_em_innerhtml_sao_seguras():
    problemas = []
    for f in sorted(list(STATIC.glob("*.js")) + list((STATIC / "js").glob("*.js"))):
        problemas.extend(_problemas_em_fonte(f.name, f.read_text(encoding="utf-8")))
    assert not problemas, "Valores sem escape em innerHTML:\n" + "\n".join(problemas)


def test_guarda_pega_brechas_conhecidas():
    # Interpolação não escapada dentro de .map() mesmo quando outro campo usa esc()
    assert _problemas_em_fonte(
        "x.js",
        'el.innerHTML = `${items.map(i => `<span data-id="${i.id}">${esc(i.name)}</span>`).join("")}`;',
    )
    # Fallback não escapado após mapa de estilo
    assert _problemas_em_fonte(
        "h.js",
        "card.innerHTML = `${badgeStyle[j.status] || j.status}`;",
    )
    # Helper que retorna template literal HTML sem escape
    assert _problemas_em_fonte(
        "e.js",
        'function field(f) { return `<input data-key="${f.key}" value="${esc(f.val)}">`; }',
    )
    # Expressão concatenada após esc(...)
    assert _problemas_em_fonte(
        "c.js",
        "el.innerHTML = `${esc(a) + b}`;",
    )
