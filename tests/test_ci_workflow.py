"""Verificações estruturais e comportamentais do workflow .github/workflows/ci.yml."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
WORKFLOWS_DIR = RAIZ / ".github" / "workflows"
CI_WORKFLOW = WORKFLOWS_DIR / "ci.yml"
DEPENDABOT_CONFIG = RAIZ / ".github" / "dependabot.yml"

_USES_LINE_RE = re.compile(r"^\s*(?:-\s*)?uses:\s*(.+?)\s*$")
_PINNED_ACTION_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+@[0-9a-f]{40}\s+#\s*v\d+(?:\.\d+)*\b")


def _ler_ci() -> str:
    return CI_WORKFLOW.read_text(encoding="utf-8")


def _extrair_bloco_job(conteudo: str, job_name: str) -> str:
    padrao = rf"(?ms)^  {re.escape(job_name)}:\n(.*?)(?=^  [A-Za-z0-9_-]+:\n|\Z)"
    match = re.search(padrao, conteudo)
    assert match is not None, f"Job '{job_name}' não encontrado em .github/workflows/ci.yml"
    return match.group(1)


def _listar_jobs(conteudo: str) -> list[str]:
    match_jobs = re.search(r"(?ms)^jobs:\n(.*)\Z", conteudo)
    assert match_jobs is not None, "Seção 'jobs:' não encontrada em .github/workflows/ci.yml"
    return re.findall(r"(?m)^  ([A-Za-z0-9_-]+):\s*$", match_jobs.group(1))


def _extrair_script_ci_gate(conteudo: str) -> str:
    bloco = _extrair_bloco_job(conteudo, "ci-gate")
    match = re.search(r"(?ms)^\s+run:\s*\|\n((?:^\s{10}.*\n|^\s*\n)+)", bloco)
    assert match is not None, "Script 'run: |' do job ci-gate não encontrado"
    return textwrap.dedent(match.group(1))


def test_ci_preserva_permissions_e_concurrency():
    conteudo = _ler_ci()
    assert "permissions:\n  contents: read" in conteudo
    assert (
        "concurrency:\n  group: ${{ github.workflow }}-${{ github.event.pull_request.number || github.ref }}"
        in conteudo
    )
    assert "cancel-in-progress: ${{ github.event_name == 'pull_request' }}" in conteudo


def test_ci_gate_configurado_e_agrega_todos_os_outros_jobs():
    conteudo = _ler_ci()
    jobs = _listar_jobs(conteudo)
    assert "lint-and-test" in jobs
    assert "windows-test" in jobs
    assert "ci-gate" in jobs

    bloco = _extrair_bloco_job(conteudo, "ci-gate")
    assert re.search(r"(?m)^\s+runs-on:\s*ubuntu-latest\s*$", bloco)
    assert re.search(r"(?m)^\s+timeout-minutes:\s*5\s*$", bloco)
    assert re.search(r"(?m)^\s+if:\s*always\(\)\s*$", bloco)

    match_needs = re.search(r"(?m)^\s+needs:\s*\[([^\]]+)\]\s*$", bloco)
    assert match_needs is not None, "Lista 'needs: [...]' não encontrada em ci-gate"
    needs_jobs = [item.strip() for item in match_needs.group(1).split(",") if item.strip()]

    outros_jobs = [job for job in jobs if job != "ci-gate"]
    assert set(needs_jobs) == set(outros_jobs), (
        f"ci-gate.needs ({needs_jobs}) deve conter todos os demais jobs do CI ({outros_jobs})"
    )

    assert "actions/checkout" not in bloco
    assert "actions/setup-python" not in bloco
    assert "actions/setup-node" not in bloco


@pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None,
    reason="O script bash do ci-gate executa em ubuntu-latest.",
)
@pytest.mark.parametrize(
    ("lint_result", "windows_result", "espera_sucesso", "termos_esperados"),
    [
        ("success", "success", True, ["OK: lint-and-test", "OK: windows-test"]),
        ("success", "failure", False, ["windows-test", "failure"]),
        ("failure", "success", False, ["lint-and-test", "failure"]),
        ("success", "cancelled", False, ["windows-test", "cancelled"]),
        ("success", "skipped", False, ["windows-test", "skipped"]),
        ("failure", "cancelled", False, ["lint-and-test", "windows-test"]),
        ("", "success", False, ["lint-and-test", "desconhecido"]),
    ],
)
def test_ci_gate_script_avalia_resultados_corretamente(
    lint_result: str,
    windows_result: str,
    espera_sucesso: bool,
    termos_esperados: list[str],
):
    script = _extrair_script_ci_gate(_ler_ci())
    proc = subprocess.run(
        ["bash", "-c", script],
        env={
            "PATH": "/usr/bin:/bin",
            "LINT_AND_TEST_RESULT": lint_result,
            "WINDOWS_TEST_RESULT": windows_result,
        },
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    saida = f"{proc.stdout}\n{proc.stderr}"
    if espera_sucesso:
        assert proc.returncode == 0, saida
    else:
        assert proc.returncode != 0, saida
    for termo in termos_esperados:
        assert termo in saida, f"Esperava '{termo}' na saída:\n{saida}"


def test_todos_os_workflows_fixam_actions_por_sha_com_comentario_de_versao():
    arquivos = sorted(WORKFLOWS_DIR.glob("*.yml"))
    assert arquivos, "Nenhum arquivo de workflow encontrado em .github/workflows/"

    nao_fixadas: list[str] = []
    for arquivo in arquivos:
        linhas = arquivo.read_text(encoding="utf-8").splitlines()
        referencias: list[tuple[int, str]] = []
        for numero_linha, linha in enumerate(linhas, start=1):
            if linha.lstrip().startswith("#"):
                continue
            match = _USES_LINE_RE.match(linha)
            if match:
                referencias.append((numero_linha, match.group(1)))

        assert referencias, f"Nenhuma diretiva 'uses:' encontrada em {arquivo.name}"
        for numero_linha, valor in referencias:
            if not _PINNED_ACTION_RE.match(valor):
                nao_fixadas.append(f"{arquivo.name}:L{numero_linha}: uses: {valor}")

    assert not nao_fixadas, (
        "Todas as diretivas 'uses:' nos workflows devem fixar SHA de 40 caracteres "
        "com comentário de versão (# v...):\n" + "\n".join(nao_fixadas)
    )


def test_dependabot_configurado_para_github_actions_semanal():
    assert DEPENDABOT_CONFIG.is_file(), "Arquivo .github/dependabot.yml não encontrado"
    conteudo = DEPENDABOT_CONFIG.read_text(encoding="utf-8")

    assert re.search(r"(?m)^version:\s*2\s*$", conteudo), "dependabot.yml deve usar version: 2"
    assert re.search(
        r'(?m)^\s*-\s*package-ecosystem:\s*["\']?github-actions["\']?\s*$',
        conteudo,
    ), "dependabot.yml deve configurar package-ecosystem: github-actions"
    assert re.search(r'(?m)^\s+directory:\s*["\']?/["\']?\s*$', conteudo), (
        'dependabot.yml deve configurar directory: "/"'
    )
    assert re.search(r'(?m)^\s+interval:\s*["\']?weekly["\']?\s*$', conteudo), (
        "dependabot.yml deve agendar atualizações semanais (interval: weekly)"
    )
    assert re.search(r"(?m)^\s+groups:\s*$", conteudo), "dependabot.yml deve agrupar atualizações com groups:"
    assert re.search(r"(?m)^\s+open-pull-requests-limit:\s*[1-9]\d*\s*$", conteudo), (
        "dependabot.yml deve definir open-pull-requests-limit positivo"
    )
    assert not re.search(
        r'(?m)^\s*-\s*package-ecosystem:\s*["\']?pip["\']?\s*$',
        conteudo,
    ), "dependabot.yml não deve incluir o ecossistema pip (decisão em AGENTS.md)"
