"""Garante que a interface continua carregando os scripts na ordem certa (issue #14, etapa 4).

O antigo app.js foi dividido em app/static/js/*.js. Sao scripts classicos (sem
`type="module"`), que compartilham o mesmo escopo global, como antes.
"""
import re
from pathlib import Path

ESTATICOS = Path(__file__).resolve().parent.parent / "app" / "static"
ORDEM = ["api", "state", "utils", "events", "status", "videos",
         "transcript", "transcript_edit", "speakers", "highlights", "processing", "history", "settings", "glossary",
         "cut_batch", "clip_preview", "tokens", "validation", "titles", "mosaics", "thumbnails"]


def _todos_scripts_do_html():
    html = (ESTATICOS / "index.html").read_text(encoding="utf-8")
    return re.findall(r'<script src="/static/([^"?]+)', html)


def _scripts_do_html():
    # theme.js fica no <head> de propósito, para aplicar o tema antes de a tela aparecer.
    return [s for s in _todos_scripts_do_html() if s != "theme.js"]


def test_scripts_da_interface_na_ordem():
    todos = _todos_scripts_do_html()
    assert todos[0] == "theme.js"
    scripts = _scripts_do_html()
    esperado = [f"js/{n}.js" for n in ORDEM]
    assert scripts[:len(esperado)] == esperado
    raiz_em_disco = sorted(p.name for p in ESTATICOS.glob("*.js"))
    assert "theme.js" in raiz_em_disco
    for outro in raiz_em_disco:
        if outro == "theme.js":
            continue
        assert outro in scripts, f"Script raiz ausente no index.html: {outro}"
        assert scripts.index(outro) > scripts.index("js/thumbnails.js"), outro


def test_todos_os_scripts_existem_e_nao_sao_modulos():
    html = (ESTATICOS / "index.html").read_text(encoding="utf-8")
    assert 'type="module"' not in html
    todos = _todos_scripts_do_html()
    assert len(todos) == len(set(todos)), "Script carregado mais de uma vez no index.html"
    for s in todos:
        assert (ESTATICOS / s).is_file(), s
    js_em_disco = sorted(f"js/{p.name}" for p in (ESTATICOS / "js").glob("*.js"))
    for s in js_em_disco:
        assert s in todos, f"Script em js/ ausente no index.html: {s}"
    assert not (ESTATICOS / "app.js").exists()


def test_nenhuma_funcao_global_duplicada_entre_os_arquivos():
    vistos = {}
    for n in ORDEM:
        texto = (ESTATICOS / "js" / f"{n}.js").read_text(encoding="utf-8")
        for nome in re.findall(r"^(?:async )?function (\w+)", texto, flags=re.M):
            assert nome not in vistos, f"{nome} em {n}.js e {vistos[nome]}.js"
            vistos[nome] = n


def test_scripts_raiz_nao_redefinem_helpers_compartilhados():
    helpers = ("api", "esc", "feedback", "waitForServerAndReload")
    padrao = re.compile(
        r"^\s*(?:(?:async\s+)?function\s+|(?:const|let|var)\s+)(" + "|".join(helpers) + r")\b",
        flags=re.M,
    )
    duplicados = []
    for arquivo in sorted(ESTATICOS.glob("*.js")):
        texto = arquivo.read_text(encoding="utf-8")
        for match in padrao.finditer(texto):
            linha = texto.count("\n", 0, match.start()) + 1
            duplicados.append(f"{arquivo.name}:{linha} redefine {match.group(1)}")
    assert not duplicados, "Helpers compartilhados redefinidos em app/static/*.js:\n" + "\n".join(duplicados)
