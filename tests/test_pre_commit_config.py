"""Verificações estruturais e comportamentais dos hooks locais de pre-commit."""

from __future__ import annotations

import re
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
PRE_COMMIT_CONFIG = RAIZ / ".pre-commit-config.yaml"
REQUIREMENTS_DEV = RAIZ / "requirements-dev.txt"
README = RAIZ / "README.md"
AGENTS = RAIZ / "AGENTS.md"


def _ler_texto(caminho: Path) -> str:
    return caminho.read_text(encoding="utf-8")


def _extrair_hooks_locais(conteudo: str) -> dict[str, dict[str, str]]:
    """Extrai os hooks do bloco repo: local sem depender de parser YAML externo."""
    assert re.search(r"(?m)^\s*-\s*repo:\s*local\s*$", conteudo), ".pre-commit-config.yaml deve declarar 'repo: local'"
    hooks: dict[str, dict[str, str]] = {}
    hook_atual: dict[str, str] | None = None
    for linha in conteudo.splitlines():
        match_id = re.match(r"^\s*-\s*id:\s*([A-Za-z0-9_-]+)\s*$", linha)
        if match_id:
            hook_id = match_id.group(1)
            hook_atual = {"id": hook_id}
            hooks[hook_id] = hook_atual
            continue
        if hook_atual is not None:
            match_campo = re.match(r"^\s+([A-Za-z0-9_-]+):\s*(.+?)\s*$", linha)
            if match_campo:
                chave, valor = match_campo.group(1), match_campo.group(2)
                if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in {"'", '"'}:
                    valor = valor[1:-1]
                hook_atual[chave] = valor
    return hooks


def test_requirements_dev_declara_pre_commit_sem_dependencias_pesadas():
    linhas = [
        linha.strip()
        for linha in _ler_texto(REQUIREMENTS_DEV).splitlines()
        if linha.strip() and not linha.strip().startswith("#")
    ]
    assert any(re.match(r"^pre-commit>=[\d.]+,<[\d.]+$", linha) for linha in linhas), (
        "requirements-dev.txt deve declarar pre-commit com faixa de versão compatível"
    )
    dependencias_pesadas = ("torch", "faster-whisper", "speechbrain")
    for pesada in dependencias_pesadas:
        assert not any(linha.lower().startswith(pesada) for linha in linhas), (
            f"requirements-dev.txt não deve incluir dependência pesada '{pesada}'"
        )


def test_pre_commit_config_contem_hooks_com_paridade_ao_ci():
    hooks = _extrair_hooks_locais(_ler_texto(PRE_COMMIT_CONFIG))
    esperados = {"ruff-check", "ruff-format-check", "mypy", "js-syntax-check", "biome-lint"}
    assert esperados.issubset(hooks.keys()), f"Hooks ausentes: {esperados - set(hooks.keys())}"

    for hook_id in esperados:
        assert hooks[hook_id].get("language") == "system", f"Hook '{hook_id}' deve usar language: system"

    assert hooks["ruff-check"].get("entry") == "ruff check"
    assert hooks["ruff-check"].get("files") == "^(app|tests)/"
    assert hooks["ruff-check"].get("types_or") == "[python, pyi]"

    assert hooks["ruff-format-check"].get("entry") == "ruff format --check"
    assert hooks["ruff-format-check"].get("files") == "^(app|tests)/"
    assert hooks["ruff-format-check"].get("types_or") == "[python, pyi]"

    assert hooks["mypy"].get("entry") == "mypy app"
    assert hooks["mypy"].get("pass_filenames") == "false"
    assert hooks["mypy"].get("types_or") == "[python, pyi]"
    assert hooks["mypy"].get("files") == "^app/"

    js_entry = hooks["js-syntax-check"].get("entry", "")
    assert js_entry.startswith("node ")
    assert "--check" in js_entry
    assert hooks["js-syntax-check"].get("files") == r"^app/static/.*\.js$"

    assert hooks["biome-lint"].get("entry") == "biome lint"
    assert hooks["biome-lint"].get("files") == r"^app/static/.*\.js$"


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js não disponível no ambiente.")
def test_js_syntax_check_hook_valida_todos_os_arquivos_recebidos(tmp_path: Path):
    hooks = _extrair_hooks_locais(_ler_texto(PRE_COMMIT_CONFIG))
    assert "js-syntax-check" in hooks, "Hook 'js-syntax-check' ausente em .pre-commit-config.yaml"

    valido = tmp_path / "valido.js"
    invalido = tmp_path / "invalido.js"
    valido.write_text("const ok = 1;\n", encoding="utf-8")
    invalido.write_text("const quebrado = ;\n", encoding="utf-8")

    cmd = shlex.split(hooks["js-syntax-check"]["entry"])
    proc_ok = subprocess.run(
        [*cmd, str(valido)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc_ok.returncode == 0, proc_ok.stderr

    # Passa um arquivo válido antes de um inválido para garantir que múltiplos arquivos sejam validados.
    proc_erro = subprocess.run(
        [*cmd, str(valido), str(invalido)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc_erro.returncode != 0, (
        "Hook js-syntax-check deve falhar quando qualquer arquivo recebido tiver erro de sintaxe"
    )


def test_readme_documenta_pre_commit_ci_local_e_variaveis_banido():
    conteudo = _ler_texto(README)
    for trecho in (
        "pre-commit install",
        "pre-commit run --all-files",
        "mypy app",
        "ruff check app tests",
        "ruff format --check app tests",
        "node --check",
        "biome lint app/static",
        "2.6.12",
        "BANIDO_BASE_DIR",
        "BANIDO_OBS_DIR",
        "BANIDO_TEMP_DIR",
    ):
        assert trecho in conteudo, f"README.md deve documentar '{trecho}'"


def test_agents_documenta_todos_os_hooks_e_comandos_do_ci():
    conteudo = _ler_texto(AGENTS)
    for trecho in (
        "ruff-check",
        "ruff-format-check",
        "mypy",
        "js-syntax-check",
        "biome-lint",
        "ruff format --check app tests",
    ):
        assert trecho in conteudo, f"AGENTS.md deve documentar '{trecho}'"
