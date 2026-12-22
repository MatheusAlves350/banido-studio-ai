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


def test_chaves_de_espaco_e_atualizacao_sao_aceitas_e_repassadas():
    ps1 = (RAIZ / "installer" / "Instalar.ps1").read_text(encoding="ascii")
    sem_perguntas = (RAIZ / "installer" / "InstalarSemPerguntas.ps1").read_text(encoding="ascii")
    iss = (RAIZ / "installer" / "banido_studio.iss").read_text(encoding="utf-8")

    for chave in ("Atualizacao", "IgnorarEspacoPrograma", "IgnorarEspacoDados"):
        assert f"[switch]${chave}" in ps1
        assert f"[switch]${chave}" in sem_perguntas
        assert f"$args2['{chave}'] = $true" in sem_perguntas
        assert f"-{chave}" in iss

    assert "if ($Atualizacao -or $IgnorarEspacoPrograma)" in ps1
    assert "if ($Atualizacao -or $IgnorarEspacoDados)" in ps1


def test_robocopy_encerra_python_do_runtime_e_limita_retentativas():
    ps1 = (RAIZ / "installer" / "Instalar.ps1").read_text(encoding="ascii")
    m_fn = re.search(r"function EncerrarPythonDaInstalacao\b.*?\n\}", ps1, re.DOTALL)
    assert m_fn, "function EncerrarPythonDaInstalacao nao encontrada"
    corpo = m_fn.group(0)
    assert "Win32_Process" in corpo
    assert "Name='python.exe'" in corpo
    assert "$RuntimeDir" in corpo
    assert "StartsWith($runtimeNorm" in corpo
    assert "Stop-Process" in corpo

    idx_kill = ps1.index("EncerrarPythonDaInstalacao\r\n") if "\r\n" in ps1 else ps1.index("EncerrarPythonDaInstalacao\n")
    idx_robo = ps1.index("& robocopy $FonteDir $CodigoDir")
    assert idx_kill < idx_robo
    assert re.search(r"& robocopy \$FonteDir \$CodigoDir .*?/R:3\s+/W:2", ps1)


def test_inno_setup_verifica_codigo_de_saida_do_powershell_antes_de_reabrir():
    iss = (RAIZ / "installer" / "banido_studio.iss").read_text(encoding="utf-8")
    secao_run = re.search(r"\[Run\](.*?)\[UninstallRun\]", iss, re.DOTALL)
    assert secao_run, "Secao [Run] nao encontrada"
    run_txt = secao_run.group(1)
    assert "powershell.exe" not in run_txt
    assert "Check: InstalacaoConcluidaComSucesso" in run_txt
    assert "Check: IsAtualizacao" not in run_txt

    assert "procedure CurStepChanged(CurStep: TSetupStep);" in iss
    assert "Exec('powershell.exe'" in iss
    assert "ExecOk and (ResultCode = 0)" in iss
    assert "instalacao.log" in iss
    assert "ShellExec('', ExpandConstant('{app}\\Banido_Studio.bat')" in iss


def test_instalacao_pytorch_nvidia_respeita_teto_menor_que_2_8_0():
    ps1 = (RAIZ / "installer" / "Instalar.ps1").read_text(encoding="ascii")
    reqs = (RAIZ / "requirements.txt").read_text(encoding="utf-8")
    assert "torch>=2.1.0,<2.8.0" in reqs
    assert "torchaudio>=2.1.0,<2.8.0" in reqs

    chamadas_nvidia = re.findall(r"ExecutarPython\s+@\([^\n]*--index-url[^\n]*\)", ps1)
    assert len(chamadas_nvidia) == 2
    for chamada in chamadas_nvidia:
        assert "'torch>=2.1.0,<2.8.0'" in chamada
        assert "'torchaudio>=2.1.0,<2.8.0'" in chamada
        assert "'torch'," not in chamada
        assert "'torchaudio'," not in chamada


def test_launcher_bat_encerra_sem_pause_no_codigo_de_atualizacao():
    bat = (RAIZ / "Iniciar_Banido_Studio.bat").read_text(encoding="utf-8")
    m_update = re.search(r"if !EXIT_CODE! equ 4 \((.*?)\)", bat, re.DOTALL)
    assert m_update, "Bloco de tratamento do codigo 4 nao encontrado em Iniciar_Banido_Studio.bat"
    bloco = m_update.group(1)
    assert "pause" not in bloco.lower()
    assert "exit /b 0" in bloco.lower()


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
    assert "if !EXIT_CODE! neq 3 (" in bat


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


def test_inno_setup_limpa_pasta_fonte_com_install_delete():
    iss = (RAIZ / "installer" / "banido_studio.iss").read_text(encoding="utf-8")
    secao = re.search(r"\[InstallDelete\](.*?)\[Files\]", iss, re.DOTALL)
    assert secao, "Secao [InstallDelete] deve existir antes de [Files]"
    assert 'Type: filesandordirs; Name: "{app}\\fonte"' in secao.group(1)


def test_robocopy_usa_mir_com_guarda_de_destino_e_protecao_de_dados():
    ps1 = (RAIZ / "installer" / "Instalar.ps1").read_text(encoding="ascii")
    m_guarda = re.search(r"function ValidarDestinoEspelho\b.*?\n\}", ps1, re.DOTALL)
    assert m_guarda, "function ValidarDestinoEspelho nao encontrada"
    corpo = m_guarda.group(0)
    assert "GetPathRoot" in corpo
    assert "$InstallDir" in corpo
    assert "$DadosDir" in corpo
    assert "BANIDO_BASE_DIR" in corpo
    assert "throw " in corpo

    idx_guarda = ps1.index("ValidarDestinoEspelho $CodigoDir")
    idx_robo = ps1.index("& robocopy $FonteDir $CodigoDir")
    assert idx_guarda < idx_robo

    m_robo = re.search(r"& robocopy \$FonteDir \$CodigoDir[^\r\n]+", ps1)
    assert m_robo
    cmd = m_robo.group(0)
    assert " /MIR " in cmd
    assert " /E " not in cmd
    for pasta in (".git", ".github", ".venv", "venv", "data", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".hypothesis"):
        assert pasta in cmd, f"Pasta protegida ausente em /XD: {pasta}"
    assert "/XF .env" in cmd


def test_sugestao_pasta_dados_usa_localappdata_para_disco_do_sistema_e_testa_escrita():
    iss = (RAIZ / "installer" / "banido_studio.iss").read_text(encoding="utf-8")
    assert "function PastaDadosPadrao(): String;" in iss
    assert "ExpandConstant('{localappdata}\\BanidoStudio\\data')" in iss
    assert "DadosPage.Values[0] := PastaDadosPadrao();" in iss
    assert "function TestarEscritaPasta(Pasta: String): Boolean;" in iss
    assert "if not TestarEscritaPasta(Pasta) then" in iss

    ps1 = (RAIZ / "installer" / "Instalar.ps1").read_text(encoding="ascii")
    m_fn = re.search(r"function PastaDadosParaDisco\b.*?\n\}", ps1, re.DOTALL)
    assert m_fn, "function PastaDadosParaDisco nao encontrada"
    corpo = m_fn.group(0)
    assert "$env:SystemDrive" in corpo
    assert "Join-Path $InstalacaoPadrao 'data'" in corpo
    assert "PastaDadosParaDisco" in ps1.split("function EscolherPastaDados", 1)[1]


def test_inno_setup_sanitiza_caminho_raiz_em_dados_dir():
    iss = (RAIZ / "installer" / "banido_studio.iss").read_text(encoding="utf-8")
    m_san = re.search(r"function SanitizarDadosDir\b.*?end;", iss, re.DOTALL)
    assert m_san, "function SanitizarDadosDir nao encontrada"
    corpo = m_san.group(0)
    assert "Limpo[Length(Limpo)] = '\\'" in corpo
    assert "(Length(Limpo) = 2) and (Limpo[2] = ':')" in corpo
    assert "':\\BanidoStudio\\data'" in corpo

    m_dados = re.search(r"function DadosDir\(Param: String\): String;.*?end;", iss, re.DOTALL)
    assert m_dados
    assert "SanitizarDadosDir(DadosPage.Values[0])" in m_dados.group(0)
    assert "RemoveBackslash(DadosPage.Values[0])" not in m_dados.group(0)


def test_inno_setup_verifica_shellexec_e_tenta_reabrir_na_falha_de_atualizacao():
    iss = (RAIZ / "installer" / "banido_studio.iss").read_text(encoding="utf-8")
    m_step = re.search(r"procedure CurStepChanged\(CurStep: TSetupStep\);.*$", iss, re.DOTALL)
    assert m_step, "procedure CurStepChanged nao encontrada"
    corpo = m_step.group(0)
    assert corpo.count("LaunchOk := ShellExec('', ExpandConstant('{app}\\Banido_Studio.bat'") == 2
    assert corpo.count("if not LaunchOk then") == 2
    assert "IntToStr(LaunchErr)" in corpo
    assert "if IsAtualizacao and FileExists(LauncherPath) then" in corpo
    # O ramo else (falha) nao pode marcar InstalacaoPsOk := True.
    ramo_falha = corpo.split("else\n  begin", 1)[1]
    assert "InstalacaoPsOk := True" not in ramo_falha
    assert "instalacao.log" in ramo_falha


