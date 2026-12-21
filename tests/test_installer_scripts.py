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


def test_iniciar_bat_usa_get_nettcpconnection_sem_depender_de_listening():
    bat = (RAIZ / "Iniciar_Banido_Studio.bat").read_text(encoding="utf-8")
    assert 'findstr "LISTENING"' not in bat
    assert "netstat" not in bat
    assert "Get-NetTCPConnection" in bat
    assert "-LocalPort %PORT%" in bat
    assert "-State Listen" in bat
    assert "Get-Process" in bat
    for nome_proc in ("'python'", "'pythonw'", "'uvicorn'"):
        assert nome_proc in bat
    assert "BANIDO_PORT" in bat
    # Preserva o laco for /l que protege o reinicio com codigo de saida 3 apos auto-atualizacao.
    assert "for /l %%N in (0,0,1) do (" in bat
    assert "if !errorlevel! neq 3 (" in bat


def test_desinstalar_bat_detecta_install_dir_em_codigo_com_marcadores():
    bat = (RAIZ / "Desinstalar_Banido_Studio.bat").read_text(encoding="utf-8")
    assert 'if /i "%LEAF_NAME%"=="codigo"' in bat
    assert 'Banido_Studio.bat' in bat
    assert 'runtime\\' in bat
    assert '-InstallDir "%INSTALL_DIR%"' in bat
    # Fallback sem -InstallDir quando executado fora de uma instalacao (clone/ZIP).
    assert re.search(
        r'-File "%~dp0installer\\Desinstalar\.ps1"\r?\n',
        bat,
    )


def test_inno_setup_melhor_disco_filtra_drive_fixed():
    iss = (RAIZ / "installer" / "banido_studio.iss").read_text(encoding="utf-8")
    assert "DRIVE_FIXED = 3;" in iss
    assert "GetDriveTypeW@kernel32.dll stdcall" in iss
    m_fn = re.search(r"function MelhorDisco\(\): String;.*?end;", iss, re.DOTALL)
    assert m_fn, "function MelhorDisco nao encontrada"
    corpo = m_fn.group(0)
    assert "Result := 'C';" in corpo
    assert "GetDriveTypeW(Raiz) = DRIVE_FIXED" in corpo
    assert corpo.index("GetDriveTypeW(Raiz) = DRIVE_FIXED") < corpo.index("GetSpaceOnDisk(")

