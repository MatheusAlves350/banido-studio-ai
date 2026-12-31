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
