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


def test_instalador_busca_nvidia_smi_fora_do_path():
    ps1 = (RAIZ / "installer" / "Instalar.ps1").read_text(encoding="ascii")
    m_fn = re.search(r"function EncontrarNvidiaSmi\b.*?\r?\n\}", ps1, re.DOTALL)
    assert m_fn, "function EncontrarNvidiaSmi nao encontrada"
    corpo = m_fn.group(0)

    assert "Get-Command nvidia-smi" in corpo
    for esperado in (
        "'SystemRoot'",
        "'WINDIR'",
        r"System32\nvidia-smi.exe",
        "'ProgramW6432'",
        "'ProgramFiles'",
        "'ProgramFiles(x86)'",
        r"NVIDIA Corporation\NVSMI\nvidia-smi.exe",
    ):
        assert esperado in corpo, f"Falta '{esperado}' em EncontrarNvidiaSmi"

    assert "$smi = EncontrarNvidiaSmi" in ps1
    assert "ExecutarQuieto $smi @('-L')" in ps1
    assert "ExecutarQuieto 'nvidia-smi' @('-L')" not in ps1
    assert "$temNvidia = ($script:CodigoSaida -eq 0)" in ps1


def test_instalador_valida_codigo_saida_import_torch_e_oferece_vcredist():
    ps1 = (RAIZ / "installer" / "Instalar.ps1").read_text(encoding="ascii")

    m_err = re.search(r"function ErroCargaRuntimeCpp\b.*?\r?\n\}", ps1, re.DOTALL)
    assert m_err, "function ErroCargaRuntimeCpp nao encontrada"
    corpo_err = m_err.group(0)
    assert "WinError 126" in corpo_err
    assert r"msvcp140\.dll" in corpo_err
    assert r"vcruntime140\.dll" in corpo_err

    m_vc = re.search(r"function TentarInstalarVcRedist\b.*?\r?\n\}", ps1, re.DOTALL)
    assert m_vc, "function TentarInstalarVcRedist nao encontrada"
    corpo_vc = m_vc.group(0)
    assert "Get-Command winget" in corpo_vc
    assert "Perguntar " in corpo_vc
    assert "Read-Host" not in corpo_vc
    assert "Microsoft.VCRedist.2015+.x64" in corpo_vc
    assert "--accept-package-agreements" in corpo_vc
    assert "--accept-source-agreements" in corpo_vc
    assert "--silent" in corpo_vc

    m_imp = re.search(r"function ExecutarImportTorch\b.*?\r?\n\}", ps1, re.DOTALL)
    assert m_imp, "function ExecutarImportTorch nao encontrada"
    corpo_imp = m_imp.group(0)
    assert "$script:CodigoSaida -ne 0" in corpo_imp
    assert "ErroCargaRuntimeCpp" in corpo_imp
    assert "TentarInstalarVcRedist" in corpo_imp
    assert corpo_imp.count("ExecutarQuieto $PythonExe") == 2

    # Rede de seguranca na etapa 3 valida $script:CodigoSaida
    idx_seg = ps1.index("ExecutarImportTorch 'import torch; print(torch.__version__)'")
    idx_reinst = ps1.index("if ($ver -notmatch '\\+cu')")
    bloco_seg = ps1[idx_seg:idx_reinst]
    assert "if ($script:CodigoSaida -ne 0)" in bloco_seg
    assert "throw " in bloco_seg

    # Verificacao final na etapa 6 valida $script:CodigoSaida e falha antes de INSTALACAO CONCLUIDA!
    idx_final = ps1.index('ExecutarImportTorch "import torch; print(torch.__version__')
    idx_concluida = ps1.index("INSTALACAO CONCLUIDA!")
    bloco_final = ps1[idx_final:idx_concluida]
    assert "if ($script:CodigoSaida -ne 0)" in bloco_final
    assert "Visual C++ Redistributable" in bloco_final
    assert "throw " in bloco_final


