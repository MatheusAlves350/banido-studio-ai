"""Verificações simples dos scripts de instalação (não rodam o instalador, que é só para Windows)."""
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
ARQUIVO_ULTIMA = "banido_ultima_instalacao.txt"


def test_scripts_powershell_sao_ascii():
    # O PowerShell 5.1 lê arquivos sem BOM como ANSI: acentos viram lixo e podem quebrar o script.
    for ps1 in (RAIZ / "installer").glob("*.ps1"):
        ps1.read_bytes().decode("ascii")


def test_instalador_e_bats_usam_o_mesmo_arquivo_do_ultimo_local_instalado():
    ps1 = (RAIZ / "installer" / "Instalar.ps1").read_text(encoding="ascii")
    assert ARQUIVO_ULTIMA in ps1
    for nome in ("Instalar_Banido_Studio.bat", "Iniciar_Banido_Studio.bat"):
        assert ARQUIVO_ULTIMA in (RAIZ / nome).read_text(encoding="utf-8"), nome


def test_instalador_so_pergunta_o_local_quando_nao_recebe_install_dir():
    # O instalador .exe (InstalarSemPerguntas.ps1) sempre passa -InstallDir; nesse caso nao pode perguntar nada.
    ps1 = (RAIZ / "installer" / "Instalar.ps1").read_text(encoding="ascii")
    assert "ContainsKey('InstallDir')" in ps1
    assert "if (-not $InstallDirExplicito)" in ps1
    assert "function ProblemaPastaPrograma" in ps1 and "ProblemaPastaPrograma $cand" in ps1
    sem_perguntas = (RAIZ / "installer" / "InstalarSemPerguntas.ps1").read_text(encoding="ascii")
    assert "InstallDir = $InstallDir" in sem_perguntas


def test_verificar_sha256_e_manifesto_falham_fechado():
    ps1 = (RAIZ / "installer" / "Instalar.ps1").read_text(encoding="ascii")
    m_ver = re.search(r"function VerificarSha256\b.*?\n\}", ps1, re.DOTALL)
    assert m_ver, "function VerificarSha256 nao encontrada"
    corpo_ver = m_ver.group(0)
    assert "IsNullOrWhiteSpace($esperado)" in corpo_ver
    assert re.search(r"IsNullOrWhiteSpace\(\$esperado\)\)\s*\{\s*return\s*\}", corpo_ver) is None
    assert "throw " in corpo_ver

    m_man = re.search(r"function ObterHashDeManifesto\b.*?\n\}", ps1, re.DOTALL)
    assert m_man, "function ObterHashDeManifesto nao encontrada"
    corpo_man = m_man.group(0)
    assert "return $null" not in corpo_man
    assert corpo_man.count("throw ") >= 2


def test_get_pip_e_7zr_tem_sha256_fixado_e_verificado_antes_da_execucao():
    ps1 = (RAIZ / "installer" / "Instalar.ps1").read_text(encoding="ascii")
    assert re.search(r"\$GetPipSha256\s*=\s*'[0-9a-f]{64}'", ps1)
    assert re.search(r"\$SevenZipSha256\s*=\s*'[0-9a-f]{64}'", ps1)

    idx_verify_pip = ps1.index("VerificarSha256 $getpip $GetPipSha256")
    idx_exec_pip = ps1.index("ExecutarPython @($getpip")
    assert idx_verify_pip < idx_exec_pip

    idx_verify_7z = ps1.index("VerificarSha256 $sevenZip $SevenZipSha256")
    idx_exec_7z = ps1.index("ExecutarQuieto $sevenZip")
    assert idx_verify_7z < idx_exec_7z
