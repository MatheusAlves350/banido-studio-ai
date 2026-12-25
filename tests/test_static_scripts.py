"""Garante que a interface continua carregando os scripts na ordem certa (issue #14, etapa 4).

O antigo app.js foi dividido em app/static/js/*.js. Sao scripts classicos (sem
`type="module"`), que compartilham o mesmo escopo global, como antes.
"""
import json
import re
import subprocess
from html.parser import HTMLParser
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


class _HelpPopoverParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.help_buttons: list[dict[str, str | None]] = []
        self.help_popover_ids: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        classes = set((attr_map.get("class") or "").split())
        if tag == "button" and "help" in classes and "popovertarget" in attr_map:
            self.help_buttons.append(attr_map)
        if "help-popover" in classes and attr_map.get("id"):
            self.help_popover_ids.add(attr_map["id"])


def test_botoes_de_ajuda_usam_popovertargetaction_toggle():
    html = (ESTATICOS / "index.html").read_text(encoding="utf-8")
    parser = _HelpPopoverParser()
    parser.feed(html)

    assert len(parser.help_buttons) >= 10, (
        f"Esperados ao menos 10 botões .help[popovertarget], encontrados {len(parser.help_buttons)}"
    )
    for btn in parser.help_buttons:
        alvo = btn.get("popovertarget")
        acao = btn.get("popovertargetaction")
        assert acao != "show", f"Botão de ajuda '{alvo}' não deve usar popovertargetaction='show'"
        assert acao == "toggle", (
            f"Botão de ajuda '{alvo}' deve usar popovertargetaction='toggle', encontrado {acao!r}"
        )
        assert btn.get("aria-expanded") == "false", (
            f"Botão de ajuda '{alvo}' deve iniciar com aria-expanded='false'"
        )
        assert alvo in parser.help_popover_ids, (
            f"Botão de ajuda aponta para popover inexistente: {alvo!r}"
        )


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


def test_modulos_js_usam_api_json_e_preservam_apenas_excecoes_nao_json():
    fetch_matches = []
    json_matches = []
    for arquivo in sorted((ESTATICOS / "js").glob("*.js")):
        if arquivo.name == "api.js":
            continue
        for idx, linha in enumerate(arquivo.read_text(encoding="utf-8").splitlines(), start=1):
            if "fetch(" in linha:
                fetch_matches.append((arquivo.name, idx, linha.strip()))
            if ".json(" in linha:
                json_matches.append((arquivo.name, idx, linha.strip()))

    assert [m[0] for m in fetch_matches] == [
        "clip_preview.js",
        "highlights.js",
        "speakers.js",
        "utils.js",
    ], f"Chamadas fetch() inesperadas em app/static/js/: {fetch_matches}"

    assert [m[0] for m in json_matches] == [
        "clip_preview.js",
        "highlights.js",
        "speakers.js",
    ], f"Chamadas .json() inesperadas em app/static/js/: {json_matches}"
    for nome, idx, linha in json_matches:
        assert ".catch(" in linha, f".json() sem proteção em {nome}:{idx}: {linha}"


def test_modulos_migrados_tratam_erro_http_html_sem_syntax_error():
    api_js = (ESTATICOS / "js" / "api.js").read_text(encoding="utf-8")
    settings_js = (ESTATICOS / "js" / "settings.js").read_text(encoding="utf-8")
    processing_js = (ESTATICOS / "js" / "processing.js").read_text(encoding="utf-8")
    script = (
        r"""
const elements = new Map();
function makeEl(id, extra = {}) {
    const el = { id, value: "", textContent: "", innerHTML: "", style: {}, checked: false, hidden: false, ...extra };
    elements.set(id, el);
    return el;
}
makeEl("input-google-key", { value: "AIzaTest" });
makeEl("select-google-default-model", { value: "gemini-2.5-flash" });
makeEl("google-key-feedback");
makeEl("custom-game-input", { value: "Valorant" });
makeEl("session-context-input", { value: "" });
makeEl("select-engine", { value: "gemini" });
makeEl("select-active-model", { value: "gemini-2.5-flash" });
makeEl("chk-normalize-on-process", { checked: false });
makeEl("chk-separate-tracks", { checked: true });

global.document = {
    getElementById: (id) => elements.get(id) || null,
    querySelector: () => null,
};
global.window = global;
global.activeVideoId = 7;
global.lastRawLogText = "";
global.allVideos = [];
global.studioConfig = {};
global.escapeHtml = (s) => String(s);
global.confirmTokenLimitIfNeeded = async () => true;
const toasts = [];
global.showToast = (msg, opts) => toasts.push({ msg, opts });

const calls = [];
global.fetch = async (url, opts = {}) => {
    const headers = opts.headers instanceof Headers ? Object.fromEntries(opts.headers.entries()) : (opts.headers || {});
    calls.push({ url, method: opts.method, headers, body: opts.body });
    if (url === "/api/test-google-key") {
        return {
            ok: false,
            status: 502,
            json: async () => { throw new SyntaxError("Unexpected token '<'"); },
        };
    }
    return {
        ok: false,
        status: 500,
        json: async () => { throw new SyntaxError("Unexpected end of JSON input"); },
    };
};
"""
        + api_js
        + "\n"
        + settings_js
        + "\n"
        + processing_js
        + r"""
(async () => {
    await testGoogleKey();
    await startProcessing();
    console.log(JSON.stringify({
        calls,
        googleFeedback: elements.get("google-key-feedback").innerHTML,
        toasts,
    }));
})();
"""
    )
    res = subprocess.run(["node"], input=script, encoding="utf-8", capture_output=True, text=True)
    assert res.returncode == 0, f"Node falhou: {res.stderr}"
    out = json.loads(res.stdout.strip())
    assert len(out["calls"]) == 2
    assert out["calls"][0]["headers"]["content-type"] == "application/json"
    assert json.loads(out["calls"][0]["body"]) == {"key": "AIzaTest", "model": "gemini-2.5-flash"}
    assert "Erro 502" in out["googleFeedback"]
    assert "SyntaxError" not in out["googleFeedback"]
    assert out["calls"][1]["headers"]["content-type"] == "application/json"
    assert out["toasts"] == [{"msg": "Não foi possível iniciar: Erro 500", "opts": {"kind": "error"}}]

