"""Regressão de linguagem simples na UI e helper HTTP compartilhado (api.js)."""

import json
import re
import subprocess
from pathlib import Path

ESTATICOS = Path(__file__).resolve().parent.parent / "app" / "static"


def _run_node(script: str) -> str:
    res = subprocess.run(
        ["node"],
        input=script,
        text=True,
        encoding="utf-8",
        capture_output=True,
        check=True,
    )
    return res.stdout.strip()


def test_api_js_formata_erros_http_e_offline_em_portugues_simples():
    api_src = (ESTATICOS / "js" / "api.js").read_text(encoding="utf-8")
    script = f"""
const window = {{
    fetch: async () => ({{ ok: true, status: 200, json: async () => ({{}}) }}),
}};
const document = {{ querySelector: () => null }};
class Headers {{
    constructor() {{ this._m = new Map(); }}
    has(k) {{ return this._m.has(k.toLowerCase()); }}
    set(k, v) {{ this._m.set(k.toLowerCase(), v); }}
}}
{api_src}

const results = {{
    s401: formatApiError({{ status: 401 }}, {{}}),
    s404: formatApiError({{ status: 404 }}, {{}}),
    s429: formatApiError({{ status: 429 }}, {{}}),
    s500: formatApiError({{ status: 500 }}, {{}}),
    rawDetailIgnored: formatApiError({{ status: 500 }}, {{ detail: "HTTP 500" }}),
    serverDetailKept: formatApiError({{ status: 400 }}, {{ detail: "Vídeo não encontrado na fila." }}),
    offline: formatFetchError(new TypeError("Failed to fetch")),
}};
console.log(JSON.stringify(results));
"""
    out = json.loads(_run_node(script))
    for key in ("s401", "s404", "s429", "s500", "rawDetailIgnored", "offline"):
        msg = out[key]
        assert msg and len(msg) > 15, f"Mensagem vazia ou curta para {key}: {msg!r}"
        assert "HTTP " not in msg, f"Status bruto vazou em {key}: {msg!r}"
        assert "Failed to fetch" not in msg, f"Erro de rede bruto vazou em {key}: {msg!r}"
    assert out["rawDetailIgnored"] == out["s500"]
    assert out["serverDetailKept"] == "Vídeo não encontrado na fila."


def test_nenhum_script_estatico_expoe_http_status_bruto_ou_bat():
    padrao = re.compile(r'HTTP \$\{|"HTTP "\s*\+|Erro \$\{res\.status\}|Iniciar_Banido_Studio\.bat')
    achados = []
    for arquivo in sorted(ESTATICOS.rglob("*.js")):
        texto = arquivo.read_text(encoding="utf-8")
        for match in padrao.finditer(texto):
            linha = texto.count("\n", 0, match.start()) + 1
            achados.append(f"{arquivo.relative_to(ESTATICOS)}:{linha}: {match.group(0)}")
    assert not achados, "Textos brutos proibidos encontrados em app/static:\n" + "\n".join(achados)


def test_tooltips_modais_e_historico_sem_jargao_ou_rotulos_obsoletos():
    alvos = {
        "index.html": ("embedding.npy", "embeddings_bank.npy", "vozes_amigos/", "-15,5 LUFS", ".wav"),
        "js/speakers.js": ("embedding.npy", "embeddings_bank.npy", "vozes_amigos/", "Descrição copiada abaixo"),
        "js/processing.js": ("-15,5 LUFS", "ffprobe", "-c:v copy", "Histórico & Logs"),
        "js/videos.js": ("Job #", "PID "),
        "js/history.js": ("Job #", "Nenhum job registrado.", ".toUpperCase()"),
    }
    for rel, proibidos in alvos.items():
        texto = (ESTATICOS / rel).read_text(encoding="utf-8")
        for termo in proibidos:
            assert termo not in texto, f"Termo proibido {termo!r} encontrado em app/static/{rel}"
