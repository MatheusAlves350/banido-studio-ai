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
CI_WORKFLOW = RAIZ / ".github" / "workflows" / "ci.yml"
RELEASE_WORKFLOW = RAIZ / ".github" / "workflows" / "release.yml"
WORKFLOWS_DIR = RAIZ / ".github" / "workflows"
CI_WORKFLOW = WORKFLOWS_DIR / "ci.yml"
DEPENDABOT_CONFIG = RAIZ / ".github" / "dependabot.yml"

_USES_LINE_RE = re.compile(r"^\s*(?:-\s*)?uses:\s*(.+?)\s*$")
_PINNED_ACTION_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+@[0-9a-f]{40}\s+#\s*v\d+(?:\.\d+)*\b")


def _ler_ci() -> str:
    return CI_WORKFLOW.read_text(encoding="utf-8")


def _ler_release() -> str:
    return RELEASE_WORKFLOW.read_text(encoding="utf-8")


def _extrair_bloco_job(conteudo: str, job_name: str, caminho: str = ".github/workflows/ci.yml") -> str:
    padrao = rf"(?ms)^  {re.escape(job_name)}:\n(.*?)(?=^  [A-Za-z0-9_-]+:\n|\Z)"
    match = re.search(padrao, conteudo)
    assert match is not None, f"Job '{job_name}' não encontrado em {caminho}"
    return match.group(1)


def _listar_jobs(conteudo: str, caminho: str = ".github/workflows/ci.yml") -> list[str]:
    match_jobs = re.search(r"(?ms)^jobs:\n(.*)\Z", conteudo)
    assert match_jobs is not None, f"Seção 'jobs:' não encontrada em {caminho}"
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


def test_windows_test_valida_iniciar_ps1_e_nao_forca_pythonutf8_global():
    bloco = _extrair_bloco_job(_ler_ci(), "windows-test")
    assert "Iniciar.ps1" in bloco
    assert 'PYTHONUTF8: "1"' not in bloco
    assert "Remove-Item Env:PYTHONUTF8" in bloco
    assert "utf8_bom or launcher_windows" in bloco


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


def test_ci_expoe_workflow_call_mantendo_gatilhos_da_main():
    conteudo = _ler_ci()
    match_on = re.search(r"(?ms)^on:\n(.*?)(?=^[A-Za-z0-9_-]+:|\Z)", conteudo)
    assert match_on is not None, "Seção 'on:' não encontrada em .github/workflows/ci.yml"
    bloco_on = match_on.group(1)

    assert re.search(r'(?m)^  push:\s*\n    branches:\s*\[main(?:, "teste/\*\*")?\]\s*$', bloco_on)
    assert re.search(r"(?m)^  pull_request:\s*\n    branches:\s*\[main\]\s*$", bloco_on)
    assert re.search(r"(?m)^  workflow_call:\s*$", bloco_on)


def test_release_exige_ci_reutilizavel_e_restringe_permissao_de_escrita():
    conteudo = _ler_release()
    assert re.search(r"(?m)^permissions:\n  contents: read\s*$", conteudo)

    jobs = _listar_jobs(conteudo, ".github/workflows/release.yml")
    assert jobs == ["ci", "build-installer", "publish-release"]

    bloco_ci = _extrair_bloco_job(conteudo, "ci", ".github/workflows/release.yml")
    assert re.search(r"(?m)^\s+uses:\s*\./\.github/workflows/ci\.yml\s*$", bloco_ci)
    assert "contents: read" in bloco_ci
    assert "contents: write" not in bloco_ci
    assert "runs-on:" not in bloco_ci
    assert "steps:" not in bloco_ci

    bloco_build = _extrair_bloco_job(conteudo, "build-installer", ".github/workflows/release.yml")
    assert re.search(r"(?m)^\s+needs:\s*ci\s*$", bloco_build)
    assert "contents: read" in bloco_build
    assert "contents: write" not in bloco_build
    assert "BanidoStudio-Setup.exe.sha256" in bloco_build

    bloco_publish = _extrair_bloco_job(conteudo, "publish-release", ".github/workflows/release.yml")
    assert re.search(r"(?m)^\s+needs:\s*build-installer\s*$", bloco_publish)
    assert "startsWith(github.ref, 'refs/tags/v')" in bloco_publish
    assert "contents: write" in bloco_publish
    assert "softprops/action-gh-release@" in bloco_publish


def test_ci_usa_lockfile_com_hashes_em_todos_os_jobs_python():
    conteudo = _ler_ci()
    for job_name in ("lint-and-test", "windows-test"):
        bloco = _extrair_bloco_job(conteudo, job_name)
        assert "cache-dependency-path: requirements-dev.lock" in bloco, (
            f"Job '{job_name}' deve fazer cache do pip usando requirements-dev.lock"
        )
        assert "pip install --require-hashes -r requirements-dev.lock" in bloco, (
            f"Job '{job_name}' deve instalar dependências com --require-hashes -r requirements-dev.lock"
        )
        assert "pip install --upgrade pip" not in bloco, f"Job '{job_name}' não deve executar upgrade flutuante do pip"
        assert "pip install -r requirements-dev.txt" not in bloco, (
            f"Job '{job_name}' não deve instalar diretamente de requirements-dev.txt sem lockfile"
        )


def test_requirements_dev_lock_tem_cabecalho_hashes_e_sem_dependencias_pesadas():
    lockfile = RAIZ / "requirements-dev.lock"
    assert lockfile.is_file(), "requirements-dev.lock deve existir na raiz do repositório"

    conteudo = lockfile.read_text(encoding="utf-8")
    assert (
        "uv pip compile --universal --python-version 3.11 --generate-hashes requirements-dev.txt -o requirements-dev.lock"
        in conteudo
    ), "requirements-dev.lock deve documentar o comando exato de regeneração no cabeçalho"

    pacotes_fixados = re.findall(r"(?m)^([A-Za-z0-9_.-]+)==[^\s\\]+", conteudo)
    assert len(pacotes_fixados) >= 15, "requirements-dev.lock deve fixar todas as dependências diretas e transitivas"
    assert "--hash=sha256:" in conteudo, "requirements-dev.lock deve conter hashes SHA-256"

    for pesada in ("torch", "faster-whisper", "speechbrain"):
        assert not any(nome.lower() == pesada for nome in pacotes_fixados), (
            f"requirements-dev.lock não deve incluir dependência pesada '{pesada}'"
        )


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
            # Workflow reutilizável do próprio repositório (./...) não tem SHA: é o mesmo commit.
            if not valor.startswith("./") and not _PINNED_ACTION_RE.match(valor):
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
