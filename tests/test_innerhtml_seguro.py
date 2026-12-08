"""Guarda de segurança da interface: todo valor colocado dentro de um innerHTML
precisa passar por escapeHtml/esc, virar número, ou estar na lista abaixo
(trechos de HTML montados pelo próprio programa, já escapados na origem)."""
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"

SAFE_START = re.compile(r"^(escapeHtml|esc|escHtml)\(|^Number\(|^Math\.(round|floor|ceil)\(")

# Expressões aceitas sem escape: HTML interno, classes fixas ou valores já escapados.
ALLOWED = {
    "vozes", "badgeHtml", "badgeCls", "tsHtml", "tagsHtml", "statusBadge", "statusCls",
    "audioNormTag", "aviso", "layouts", "rows", "hideAttrs", "ultimo ? hideAttrs : \"\"",
    "ultimo ? \"fim\" : \"proximo\"", "ts", "spk", "i", "speakers.length",
    "badgeStyle[j.status] || j.status", "formatDuration(j.elapsed_sec)",
    "_formatCleanupSize(item.total_bytes)", "_formatCleanupSize(item.delete_bytes)",
    "_formatCleanupSize(current.total_bytes)", "_formatCleanupSize(current.keep_bytes)",
    "_formatCleanupSize(current.delete_bytes)", "_formatCleanupSize(file.size_bytes)",
    "(info.text || \"\").length > 90 ? \"...\" : \"\"",
    "i === 0 ? \"checked\" : \"\"",
    "obsDir",  # já passou por escapeHtml na linha anterior
    "j.id",  # número do banco de dados
    "j.status === 'error' ? '#f87171' : '#94a3b8'",  # só duas cores fixas
}
ALLOWED_PREFIXES = ('edit ? \'<button type="button" class="btn-secondary btn-sm" data-act="',)


def _templates(src):
    for m in re.finditer(r"innerHTML\s*\+?=\s*`", src):
        j, depth, n = m.end(), 0, len(src)
        while j < n:
            ch = src[j]
            if ch == "\\":
                j += 2
                continue
            if ch == "$" and src[j + 1] == "{":
                depth += 1
                j += 2
                continue
            if ch == "{" and depth:
                depth += 1
            elif ch == "}" and depth:
                depth -= 1
            elif ch == "`" and not depth:
                break
            j += 1
        yield src.count("\n", 0, m.start()) + 1, src[m.end():j]


def _exprs(tpl):
    k = 0
    while (k := tpl.find("${", k)) >= 0:
        e, d = k + 2, 1
        while d and e < len(tpl):
            d += {"{": 1, "}": -1}.get(tpl[e], 0)
            e += 1
        yield tpl[k + 2:e - 1].strip()
        k = e


def test_interpolacoes_em_innerhtml_sao_seguras():
    problemas = []
    for f in sorted(list(STATIC.glob("*.js")) + list((STATIC / "js").glob("*.js"))):
        for line, tpl in _templates(f.read_text(encoding="utf-8")):
            for expr in _exprs(tpl):
                if SAFE_START.match(expr) or "escapeHtml(" in expr or "esc(" in expr:
                    continue
                if expr in ALLOWED or expr.startswith(ALLOWED_PREFIXES):
                    continue
                problemas.append(f"{f.name}:{line}: ${{{expr[:70]}}}")
    assert not problemas, "Valores sem escape em innerHTML:\n" + "\n".join(problemas)
