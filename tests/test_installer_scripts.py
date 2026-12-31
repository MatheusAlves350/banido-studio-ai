"""Verificações simples dos scripts de instalação (não rodam o instalador, que é só para Windows)."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
ARQUIVO_ULTIMA = "banido_ultima_instalacao.txt"


def test_scripts_powershell_sao_ascii():
    # O PowerShell 5.1 lê arquivos sem BOM como ANSI: acentos viram lixo e podem quebrar o script.
    for ps1 in (RAIZ / "installer").glob("*.ps1"):
        ps1.read_bytes().decode("ascii")


def test_instalador_e_bats_usam_o_mesmo_arquivo_do_ultimo_local_instalado():
    ps1 = (RAIZ / "installer" / "Instalar.ps1").read_text(encoding="ascii")
    assert ARQUIVO_ULTIMA in ps1
    assert ARQUIVO_ULTIMA in (RAIZ / "Instalar_Banido_Studio.bat").read_text(encoding="utf-8")
    assert ARQUIVO_ULTIMA in (RAIZ / "installer" / "Iniciar.ps1").read_text(encoding="ascii")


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

    idx_kill = (
        ps1.index("EncerrarPythonDaInstalacao\r\n") if "\r\n" in ps1 else ps1.index("EncerrarPythonDaInstalacao\n")
    )
    idx_robo = ps1.index("& robocopy $FonteDir $CodigoDir")
    assert idx_kill < idx_robo
    assert re.search(r"& robocopy \$FonteDir \$CodigoDir .*?/R:3\s+/W:2", ps1)


def test_instalador_propaga_serverpid_aguarda_saida_e_encerra_arvore_de_processos():
    iss = (RAIZ / "installer" / "banido_studio.iss").read_text(encoding="utf-8")
    sem_perguntas = (RAIZ / "installer" / "InstalarSemPerguntas.ps1").read_text(encoding="ascii")
    ps1 = (RAIZ / "installer" / "Instalar.ps1").read_text(encoding="ascii")

    assert "{param:SERVERPID|0}" in iss
    assert "-ServidorPid" in iss
    assert "[int]$ServidorPid = 0" in sem_perguntas
    assert "$args2['ServidorPid'] = $ServidorPid" in sem_perguntas
    assert "[int]$ServidorPid = 0" in ps1

    m_fn = re.search(r"function EncerrarPythonDaInstalacao\b.*?\n\}", ps1, re.DOTALL)
    assert m_fn, "function EncerrarPythonDaInstalacao nao encontrada"
    corpo = m_fn.group(0)
    assert "$ServidorPid -gt 0" in corpo
    assert "Elapsed.TotalSeconds -lt 15" in corpo
    assert "ExecutarQuieto 'taskkill' @('/F', '/T', '/PID'" in corpo
    assert "Stop-Process -Id $p.ProcessId -Force" in corpo
    assert corpo.index("$ServidorPid -gt 0") < corpo.index("Win32_Process")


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
    ps1 = (RAIZ / "installer" / "Iniciar.ps1").read_text(encoding="ascii")
    m_update = re.search(r"if \(\$exitCode -eq 4\) \{(.*?)\}", ps1, re.DOTALL)
    assert m_update, "Bloco de tratamento do codigo 4 nao encontrado em installer/Iniciar.ps1"
    bloco = m_update.group(1)
    assert "AguardarSeInterativo" not in bloco
    assert "Read-Host" not in bloco
    assert "return 0" in bloco


def test_iniciar_bat_usa_get_nettcpconnection_sem_depender_de_listening():
    ps1 = (RAIZ / "installer" / "Iniciar.ps1").read_text(encoding="ascii")
    assert 'findstr "LISTENING"' not in ps1
    assert "netstat" not in ps1
    assert "Get-NetTCPConnection" in ps1
    assert "-LocalPort $Port" in ps1
    assert "-State Listen" in ps1
    assert "Get-Process" in ps1
    for nome_proc in ("'python'", "'pythonw'", "'uvicorn'"):
        assert nome_proc in ps1
    assert "BANIDO_PORT" in ps1
    assert "BANIDO_HOST" in ps1
    assert "while ($true)" in ps1
    assert "if ($exitCode -ne 3)" in ps1


def test_iniciar_bat_e_banido_studio_bat_sao_wrappers_minimos_com_pythonutf8_sem_delayed_expansion():
    iniciar_bat = (RAIZ / "Iniciar_Banido_Studio.bat").read_text(encoding="utf-8")
    assert "enabledelayedexpansion" not in iniciar_bat.lower()
    assert 'set "PYTHONUTF8=1"' in iniciar_bat
    assert r'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\Iniciar.ps1"' in iniciar_bat
    assert "exit /b %errorlevel%" in iniciar_bat

    instalar_ps1 = (RAIZ / "installer" / "Instalar.ps1").read_text(encoding="ascii")
    m_bat = re.search(r"\$bat\s*=\s*@\((.*?)\)", instalar_ps1, re.DOTALL)
    assert m_bat, "Bloco $bat nao encontrado em installer/Instalar.ps1"
    bloco_bat = m_bat.group(1)
    assert "enabledelayedexpansion" not in bloco_bat.lower()
    assert "'set \"PYTHONUTF8=1\"'" in bloco_bat
    assert r'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%ROOT%codigo\installer\Iniciar.ps1"' in bloco_bat
    assert "'exit /b %errorlevel%'" in bloco_bat

    iniciar_ps1 = (RAIZ / "installer" / "Iniciar.ps1").read_text(encoding="ascii")
    assert "0xFEFF" in iniciar_ps1
    assert "WindowsApps" in iniciar_ps1
    assert "import uvicorn, fastapi" in iniciar_ps1
    assert "$env:PYTHONUTF8 = '1'" in iniciar_ps1


def test_desinstalar_bat_detecta_install_dir_em_codigo_com_marcadores():
    bat = (RAIZ / "Desinstalar_Banido_Studio.bat").read_text(encoding="utf-8")
    assert 'if /i "%LEAF_NAME%"=="codigo"' in bat
    assert "Banido_Studio.bat" in bat
    assert "runtime\\" in bat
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


def test_desinstalar_ps1_normaliza_caminhos_e_protege_raiz_de_unidade():
    ps1 = (RAIZ / "installer" / "Desinstalar.ps1").read_text(encoding="ascii")
    assert "$InstallDir.TrimEnd('\\')" not in ps1
    assert "$InstallDir + '\\'" not in ps1

    for fn in (
        "function NormalizarCaminho",
        "function PrefixoDiretorio",
        "function EhRaizDeUnidade",
        "function CaminhosIguais",
        "function CaminhoDentroDe",
    ):
        assert fn in ps1

    m_norm = re.search(r"function NormalizarCaminho\b.*?\n\}", ps1, re.DOTALL)
    assert m_norm, "function NormalizarCaminho nao encontrada"
    corpo_norm = m_norm.group(0)
    assert "[IO.Path]::GetFullPath" in corpo_norm
    assert "[IO.Path]::GetPathRoot" in corpo_norm
    assert "^[A-Za-z]:$" in corpo_norm
    assert "Replace('/', '\\')" in corpo_norm
    assert "OrdinalIgnoreCase" in corpo_norm

    assert "$InstallDir = NormalizarCaminho $InstallDir" in ps1
    assert "$prefixoInstall = PrefixoDiretorio $InstallDir" in ps1
    assert "$p.StartsWith($prefixoInstall, [StringComparison]::OrdinalIgnoreCase)" in ps1

    # Raizes de unidade nao podem gerar atalho invalido nem sofrer Remove-Item.
    assert ps1.count("if (-not (EhRaizDeUnidade $InstallDir))") >= 2
    assert "if ((EhRaizDeUnidade $dados) -or $dados.Length -lt 8)" in ps1


def test_desinstalar_ps1_resolve_banido_base_dir_relativo_em_relacao_a_codigo():
    ps1 = (RAIZ / "installer" / "Desinstalar.ps1").read_text(encoding="ascii")
    m_res = re.search(r"function ResolverCaminhoDados\b.*?\n\}", ps1, re.DOTALL)
    assert m_res, "function ResolverCaminhoDados nao encontrada"
    corpo = m_res.group(0)
    assert "IsNullOrWhiteSpace($valorEnv)" in corpo
    assert "Join-Path $dirCodigo 'data'" in corpo
    assert "Replace('/', '\\')" in corpo
    assert "NormalizarCaminho (Join-Path $dirCodigo $bruto)" in corpo
    assert "$dados = ResolverCaminhoDados $dadosBruto $codigo" in ps1


def test_desinstalar_ps1_limpa_codigo_recursivamente_preservando_ancestrais_e_raiz_codigo():
    ps1 = (RAIZ / "installer" / "Desinstalar.ps1").read_text(encoding="ascii")

    m_rem = re.search(r"function RemoverPreservandoCaminhos\b.*?\n\}", ps1, re.DOTALL)
    assert m_rem, "function RemoverPreservandoCaminhos nao encontrada"
    corpo_rem = m_rem.group(0)
    assert "[string[]]$caminhosProtegidos" in corpo_rem
    assert "(CaminhosIguais $alvoNorm $pNorm) -or (CaminhoDentroDe $alvoNorm $pNorm)" in corpo_rem
    assert "CaminhoDentroDe $pNorm $alvoNorm" in corpo_rem
    assert "RemoverPreservandoCaminhos $item.FullName $protegidosNorm" in corpo_rem
    assert "Remover $caminhoAlvo" in corpo_rem

    m_limp = re.search(r"function LimparCodigoPreservandoDados\b.*?\n\}", ps1, re.DOTALL)
    assert m_limp, "function LimparCodigoPreservandoDados nao encontrada"
    corpo = m_limp.group(0)
    assert "[string[]]$dirsProtegidos" in corpo
    assert "Join-Path $dirCodigo '.env'" in corpo
    assert "(CaminhosIguais $atualNorm $pNorm) -or (CaminhoDentroDe $atualNorm $pNorm)" in corpo
    assert "RemoverPreservandoCaminhos $item.FullName $protegidos" in corpo

    assert "LimparCodigoPreservandoDados $codigo $codigo $pastasProtegidas" in ps1


def test_desinstalar_e_inno_setup_protegem_todas_as_pastas_do_env():
    ps1 = (RAIZ / "installer" / "Desinstalar.ps1").read_text(encoding="ascii")
    iss = (RAIZ / "installer" / "banido_studio.iss").read_text(encoding="utf-8")

    m_ler = re.search(r"function LerEnv\b.*?\n\}", ps1, re.DOTALL)
    assert m_ler, "function LerEnv nao encontrada"
    corpo_ler = m_ler.group(0)
    assert "[regex]::Escape($chave)" in corpo_ler
    assert "export\\s+" in corpo_ler

    m_obt = re.search(r"function ObterPastasDadosProtegidas\b.*?\n\}", ps1, re.DOTALL)
    assert m_obt, "function ObterPastasDadosProtegidas nao encontrada"
    corpo_obt = m_obt.group(0)
    for chave in (
        "BANIDO_BASE_DIR",
        "BANIDO_OBS_DIR",
        "BANIDO_CLIPS_DIR",
        "BANIDO_VOICE_BANK_DIR",
        "BANIDO_MODELS_DIR",
    ):
        assert chave in corpo_obt, f"Chave ausente em ObterPastasDadosProtegidas: {chave}"
    assert "ResolverCaminhoDados $valor $dirCodigo" in corpo_obt
    assert "CaminhosIguais $existente $resolvido" in corpo_obt

    assert "$pastasProtegidas = @(ObterPastasDadosProtegidas $envFile $codigo)" in ps1
    assert "foreach ($sub in 'runtime', 'tools', 'cache', 'fonte', 'codigo.bak')" in ps1
    assert "RemoverPreservandoCaminhos (Join-Path $InstallDir $sub) $pastasProtegidas" in ps1
    assert "Remover (Join-Path $InstallDir $sub)" not in ps1
    assert "LimparCodigoPreservandoDados $codigo $codigo $protegidosNoCodigo" in ps1

    secao_del = re.search(r"\[UninstallDelete\](.*?)\[Code\]", iss, re.DOTALL)
    assert secao_del, "Secao [UninstallDelete] nao encontrada em banido_studio.iss"
    del_txt = secao_del.group(1)
    for pasta in ("runtime", "tools", "cache", "fonte", "codigo.bak"):
        assert f'Type: dirifempty; Name: "{{app}}\\{pasta}"' in del_txt
        assert f'Type: filesandordirs; Name: "{{app}}\\{pasta}"' not in del_txt


def test_desinstalar_bat_preserva_raiz_de_unidade_e_escapa_barra_final():
    bat = (RAIZ / "Desinstalar_Banido_Studio.bat").read_text(encoding="utf-8")
    assert 'if "%CANDIDATE_DIR:~-1%"=="\\" if not "%CANDIDATE_DIR:~-2%"==":\\"' in bat
    assert 'set "CHECK_PREFIX=%CANDIDATE_DIR%"' in bat
    assert 'if "%INSTALL_DIR:~-1%"=="\\" (' in bat
    assert '-InstallDir "%INSTALL_DIR%\\"' in bat
    assert '-InstallDir "%INSTALL_DIR%"' in bat


@pytest.mark.skipif(
    sys.platform != "win32" or shutil.which("pwsh") is None,
    reason="Execucao real dos helpers PowerShell requer Windows com pwsh",
)
def test_desinstalar_ps1_helpers_comportamento_windows(tmp_path):
    ps1 = (RAIZ / "installer" / "Desinstalar.ps1").read_text(encoding="ascii")
    blocos = []
    for nome in (
        "NormalizarCaminho",
        "PrefixoDiretorio",
        "EhRaizDeUnidade",
        "CaminhosIguais",
        "CaminhoDentroDe",
        "ResolverCaminhoDados",
        "Remover",
        "LerEnv",
        "ObterPastasDadosProtegidas",
        "RemoverPreservandoCaminhos",
        "LimparCodigoPreservandoDados",
    ):
        m = re.search(rf"function {nome}\b.*?\n\}}", ps1, re.DOTALL)
        assert m, f"function {nome} nao encontrada"
        blocos.append(m.group(0))

    helpers_ps1 = tmp_path / "helpers.ps1"
    helpers_ps1.write_text("\n\n".join(blocos), encoding="ascii")

    # Cenario 1: BANIDO_BASE_DIR aninhado (codigo\data\perfil1)
    inst1 = tmp_path / "inst_aninhado"
    cod1 = inst1 / "codigo"
    (cod1 / "data" / "perfil1").mkdir(parents=True)
    (cod1 / "data" / "outra_pasta").mkdir(parents=True)
    (cod1 / "app").mkdir(parents=True)
    (cod1 / ".env").write_text("BANIDO_BASE_DIR=data/perfil1\n", encoding="utf-8")
    (cod1 / "data" / "perfil1" / "db.sqlite").write_text("ok", encoding="utf-8")
    (cod1 / "data" / "lixo.txt").write_text("x", encoding="utf-8")
    (cod1 / "data" / "outra_pasta" / "x.txt").write_text("x", encoding="utf-8")
    (cod1 / "app" / "main.py").write_text("print(1)", encoding="utf-8")

    # Cenario 2: BANIDO_BASE_DIR = . (coincide com codigo)
    inst2 = tmp_path / "inst_ponto"
    cod2 = inst2 / "codigo"
    (cod2 / "app").mkdir(parents=True)
    (cod2 / ".env").write_text("BANIDO_BASE_DIR=.\n", encoding="utf-8")
    (cod2 / "db.sqlite").write_text("ok", encoding="utf-8")
    (cod2 / "app" / "main.py").write_text("print(1)", encoding="utf-8")

    # Cenario 3: BANIDO_BASE_DIR = ../dados (irmao de codigo)
    inst3 = tmp_path / "inst_irmao"
    cod3 = inst3 / "codigo"
    dados3 = inst3 / "dados"
    (cod3 / "app").mkdir(parents=True)
    dados3.mkdir(parents=True)
    (cod3 / ".env").write_text("BANIDO_BASE_DIR=../dados\n", encoding="utf-8")
    (cod3 / "app" / "main.py").write_text("print(1)", encoding="utf-8")
    (dados3 / "db.sqlite").write_text("ok", encoding="utf-8")

    # Cenario 4: pastas customizadas dentro de codigo\ e dentro de cache\
    inst4 = tmp_path / "inst_custom"
    cod4 = inst4 / "codigo"
    cache4 = inst4 / "cache"
    (cod4 / "app").mkdir(parents=True)
    (cod4 / "gravacoes_obs").mkdir(parents=True)
    (cod4 / "sub" / "cortes_custom").mkdir(parents=True)
    (cod4 / "sub" / "lixo_sub").mkdir(parents=True)
    (cache4 / "vozes_custom").mkdir(parents=True)
    (cache4 / "temporario").mkdir(parents=True)
    (cod4 / ".env").write_text(
        "\n".join(
            [
                'export BANIDO_BASE_DIR="../dados_ext"',
                'BANIDO_OBS_DIR="gravacoes_obs"',
                "BANIDO_CLIPS_DIR=sub/cortes_custom",
                "BANIDO_VOICE_BANK_DIR=../cache/vozes_custom",
                "BANIDO_MODELS_DIR=gravacoes_obs",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (cod4 / "app" / "main.py").write_text("print(1)", encoding="utf-8")
    (cod4 / "gravacoes_obs" / "video.mkv").write_text("mkv", encoding="utf-8")
    (cod4 / "sub" / "cortes_custom" / "corte.mkv").write_text("cut", encoding="utf-8")
    (cod4 / "sub" / "lixo_sub" / "tmp.txt").write_text("x", encoding="utf-8")
    (cache4 / "vozes_custom" / "voz.wav").write_text("wav", encoding="utf-8")
    (cache4 / "temporario" / "cache.bin").write_text("bin", encoding="utf-8")
    (cache4 / "lixo.tmp").write_text("x", encoding="utf-8")

    # Cenario 5: BANIDO_OBS_DIR = .. (aponta para $InstallDir -> preserva codigo e cache inteiros)
    inst5 = tmp_path / "inst_pai"
    cod5 = inst5 / "codigo"
    cache5 = inst5 / "cache"
    (cod5 / "app").mkdir(parents=True)
    cache5.mkdir(parents=True)
    (cod5 / ".env").write_text("BANIDO_BASE_DIR=data\nBANIDO_OBS_DIR=..\n", encoding="utf-8")
    (cod5 / "app" / "main.py").write_text("print(1)", encoding="utf-8")
    (cache5 / "arquivo.bin").write_text("keep", encoding="utf-8")

    def _ps_quote(p: Path) -> str:
        return "'" + str(p).replace("'", "''") + "'"

    driver = tmp_path / "run_checks.ps1"
    driver.write_text(
        f""". {_ps_quote(helpers_ps1)}
$prot4 = @(ObterPastasDadosProtegidas {_ps_quote(cod4 / ".env")} {_ps_quote(cod4)})
$prot5 = @(ObterPastasDadosProtegidas {_ps_quote(cod5 / ".env")} {_ps_quote(cod5)})
$res = @{{
    norm_e = NormalizarCaminho 'E:'
    norm_e_slash = NormalizarCaminho 'E:/'
    pref_e = PrefixoDiretorio 'E:'
    pref_sub = PrefixoDiretorio 'C:\\Banido\\'
    raiz_e = EhRaizDeUnidade 'E:'
    raiz_sub = EhRaizDeUnidade 'C:\\Banido'
    dentro_e = CaminhoDentroDe 'E:\\runtime\\python.exe' 'E:\\'
    res_vazio = ResolverCaminhoDados '' {_ps_quote(cod1)}
    res_rel = ResolverCaminhoDados 'data/perfil1' {_ps_quote(cod1)}
    res_ponto = ResolverCaminhoDados '.' {_ps_quote(cod2)}
    res_irmao = ResolverCaminhoDados '../dados' {_ps_quote(cod3)}
    res_abs_barra = ResolverCaminhoDados 'E:/BanidoStudio/data' {_ps_quote(cod1)}
    ler_export4 = LerEnv {_ps_quote(cod4 / ".env")} 'BANIDO_BASE_DIR'
    prot4 = $prot4
}}
LimparCodigoPreservandoDados {_ps_quote(cod1)} {_ps_quote(cod1)} @($res.res_rel)
LimparCodigoPreservandoDados {_ps_quote(cod2)} {_ps_quote(cod2)} @($res.res_ponto)
LimparCodigoPreservandoDados {_ps_quote(cod3)} {_ps_quote(cod3)} @($res.res_irmao)
LimparCodigoPreservandoDados {_ps_quote(cod4)} {_ps_quote(cod4)} $prot4
RemoverPreservandoCaminhos {_ps_quote(cache4)} $prot4
LimparCodigoPreservandoDados {_ps_quote(cod5)} {_ps_quote(cod5)} $prot5
RemoverPreservandoCaminhos {_ps_quote(cache5)} $prot5
$res | ConvertTo-Json -Compress
""",
        encoding="utf-8",
    )

    proc = subprocess.run(
        ["pwsh", "-NoProfile", "-File", str(driver)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    out = json.loads(proc.stdout.strip())
    assert out["norm_e"] == "E:\\"
    assert out["norm_e_slash"] == "E:\\"
    assert out["pref_e"] == "E:\\"
    assert out["pref_sub"] == "C:\\Banido\\"
    assert out["raiz_e"] is True
    assert out["raiz_sub"] is False
    assert out["dentro_e"] is True
    assert out["res_vazio"] == str(cod1 / "data")
    assert out["res_rel"] == str(cod1 / "data" / "perfil1")
    assert out["res_ponto"] == str(cod2)
    assert out["res_irmao"] == str(dados3)
    assert out["res_abs_barra"] == "E:\\BanidoStudio\\data"
    assert out["ler_export4"] == "../dados_ext"
    assert out["prot4"] == [
        str(inst4 / "dados_ext"),
        str(cod4 / "gravacoes_obs"),
        str(cod4 / "sub" / "cortes_custom"),
        str(cache4 / "vozes_custom"),
    ]

    # Cenario 1: .env e data\perfil1 preservados; irmaos removidos
    assert (cod1 / ".env").exists()
    assert (cod1 / "data" / "perfil1" / "db.sqlite").exists()
    assert not (cod1 / "app").exists()
    assert not (cod1 / "data" / "lixo.txt").exists()
    assert not (cod1 / "data" / "outra_pasta").exists()

    # Cenario 2: dados == codigo preserva tudo dentro de codigo
    assert (cod2 / ".env").exists()
    assert (cod2 / "db.sqlite").exists()
    assert (cod2 / "app" / "main.py").exists()

    # Cenario 3: ../dados preserva .env e ../dados, limpa codigo\app
    assert (cod3 / ".env").exists()
    assert (dados3 / "db.sqlite").exists()
    assert not (cod3 / "app").exists()

    # Cenario 4: pastas customizadas dentro de codigo\ e cache\ preservadas; resto removido
    assert (cod4 / ".env").exists()
    assert (cod4 / "gravacoes_obs" / "video.mkv").exists()
    assert (cod4 / "sub" / "cortes_custom" / "corte.mkv").exists()
    assert not (cod4 / "app").exists()
    assert not (cod4 / "sub" / "lixo_sub").exists()
    assert (cache4 / "vozes_custom" / "voz.wav").exists()
    assert not (cache4 / "temporario").exists()
    assert not (cache4 / "lixo.tmp").exists()

    # Cenario 5: BANIDO_OBS_DIR apontando para $InstallDir preserva codigo e cache inteiros
    assert (cod5 / ".env").exists()
    assert (cod5 / "app" / "main.py").exists()
    assert (cache5 / "arquivo.bin").exists()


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


def test_inno_setup_limpa_pasta_fonte_com_install_delete():
    iss = (RAIZ / "installer" / "banido_studio.iss").read_text(encoding="utf-8")
    secao = re.search(r"\[InstallDelete\](.*?)\[Files\]", iss, re.DOTALL)
    assert secao, "Secao [InstallDelete] deve existir antes de [Files]"
    assert 'Type: filesandordirs; Name: "{app}\\fonte"' in secao.group(1)


def test_robocopy_usa_mir_com_guarda_de_destino_e_protecao_de_dados():
    ps1 = (RAIZ / "installer" / "Instalar.ps1").read_text(encoding="ascii")

    m_norm = re.search(r"function NormalizarCaminho\b.*?\r?\n\}", ps1, re.DOTALL)
    assert m_norm, "function NormalizarCaminho nao encontrada"
    assert "[IO.Path]::GetFullPath" in m_norm.group(0)
    assert "[IO.Path]::GetPathRoot" in m_norm.group(0)

    m_res = re.search(r"function ResolverCaminhoEnv\b.*?\r?\n\}", ps1, re.DOTALL)
    assert m_res, "function ResolverCaminhoEnv nao encontrada"
    corpo_res = m_res.group(0)
    assert "UserProfile" in corpo_res
    assert "Replace('/', '\\')" in corpo_res
    assert "NormalizarCaminho (Join-Path $dirBase $bruto)" in corpo_res

    m_ler = re.search(r"function LerEnv\b.*?\r?\n\}", ps1, re.DOTALL)
    assert m_ler, "function LerEnv nao encontrada"
    assert "export\\s+" in m_ler.group(0)

    m_guarda = re.search(r"function ValidarDestinoEspelho\b.*?\r?\n\}", ps1, re.DOTALL)
    assert m_guarda, "function ValidarDestinoEspelho nao encontrada"
    corpo = m_guarda.group(0)
    assert "GetPathRoot" in corpo
    assert "$InstallDir" in corpo
    assert "$DadosDir" in corpo
    for chave in (
        "BANIDO_BASE_DIR",
        "BANIDO_OBS_DIR",
        "BANIDO_CLIPS_DIR",
        "BANIDO_VOICE_BANK_DIR",
        "BANIDO_MODELS_DIR",
    ):
        assert chave in corpo, f"Chave ausente em ValidarDestinoEspelho: {chave}"
    assert "ResolverCaminhoEnv $cand $destNorm" in corpo
    assert "-not [IO.Path]::IsPathRooted($cand)" not in corpo
    assert "$extrasXd -notcontains $dadosNorm" in corpo
    assert "throw " in corpo

    idx_guarda = ps1.index("ValidarDestinoEspelho $CodigoDir")
    idx_robo = ps1.index("& robocopy $FonteDir $CodigoDir")
    assert idx_guarda < idx_robo

    # Etapa 1b: registra $envJaExistia antes de copiar .env.example e resolve caminhos relativos contra $CodigoDir.
    idx_env_existia = ps1.index("$envJaExistia = Test-Path -LiteralPath $envFile")
    idx_copy_example = ps1.index("Copy-Item -LiteralPath (Join-Path $CodigoDir '.env.example') -Destination $envFile")
    assert idx_env_existia < idx_copy_example
    assert "$jaEscolhida = ($envJaExistia -and -not [string]::IsNullOrWhiteSpace($baseAtual))" in ps1
    assert "[IO.Path]::IsPathRooted($baseAtual)" not in ps1
    assert "ResolverCaminhoEnv $baseAtual $CodigoDir" in ps1
    assert "ResolverCaminhoEnv $modelosAtual $CodigoDir" in ps1
    assert "[IO.Path]::IsPathRooted($modelosAtual)" not in ps1

    m_robo = re.search(r"& robocopy \$FonteDir \$CodigoDir[^\r\n]+", ps1)
    assert m_robo
    cmd = m_robo.group(0)
    assert " /MIR " in cmd
    assert " /E " not in cmd
    for pasta in (
        ".git",
        ".github",
        ".venv",
        "venv",
        "data",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".hypothesis",
    ):
        assert pasta in cmd, f"Pasta protegida ausente em /XD: {pasta}"
    assert "/XF .env" in cmd


@pytest.mark.skipif(
    sys.platform != "win32" or shutil.which("pwsh") is None,
    reason="Execucao real dos helpers PowerShell requer Windows com pwsh",
)
def test_instalar_ps1_helpers_comportamento_windows(tmp_path):
    ps1 = (RAIZ / "installer" / "Instalar.ps1").read_text(encoding="ascii")
    blocos = []
    for nome in (
        "NormalizarCaminho",
        "ResolverCaminhoEnv",
        "LerEnv",
        "ValidarDestinoEspelho",
    ):
        m = re.search(rf"function {nome}\b.*?\r?\n\}}", ps1, re.DOTALL)
        assert m, f"function {nome} nao encontrada"
        blocos.append(m.group(0))

    helpers_ps1 = tmp_path / "helpers_instalar.ps1"
    helpers_ps1.write_text("\n\n".join(blocos), encoding="ascii")

    # Cenario 1: caminhos relativos, export, duplicata, data/models e pasta externa
    inst1 = tmp_path / "inst_rel"
    cod1 = inst1 / "codigo"
    cod1.mkdir(parents=True)
    (cod1 / ".env").write_text(
        "\n".join(
            [
                'export BANIDO_BASE_DIR="./meus_dados"',
                "BANIDO_OBS_DIR=gravacoes_obs",
                "BANIDO_CLIPS_DIR=meus_dados",
                "BANIDO_VOICE_BANK_DIR=../dados",
                "BANIDO_MODELS_DIR=data/models",
                "# BANIDO_TEMP_DIR=ignorado",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    # Cenario 2: BANIDO_BASE_DIR = . (coincide com codigo -> deve lancar erro)
    inst2 = tmp_path / "inst_ponto"
    cod2 = inst2 / "codigo"
    cod2.mkdir(parents=True)
    (cod2 / ".env").write_text("BANIDO_BASE_DIR=.\n", encoding="utf-8")

    # Cenario 3: BANIDO_OBS_DIR = ./ (coincide com codigo -> deve lancar erro)
    inst3 = tmp_path / "inst_obs_ponto"
    cod3 = inst3 / "codigo"
    cod3.mkdir(parents=True)
    (cod3 / ".env").write_text("BANIDO_BASE_DIR=./meus_dados\nBANIDO_OBS_DIR=./\n", encoding="utf-8")

    def _ps_quote(p: Path) -> str:
        return "'" + str(p).replace("'", "''") + "'"

    driver = tmp_path / "run_instalar_checks.ps1"
    driver.write_text(
        f""". {_ps_quote(helpers_ps1)}
$InstallDir = {_ps_quote(inst1)}
$DadosDir = ''
$extras1 = @(ValidarDestinoEspelho {_ps_quote(cod1)})

$InstallDir = {_ps_quote(inst2)}
$DadosDir = ''
$falhouPonto = $false
try {{
    $null = ValidarDestinoEspelho {_ps_quote(cod2)}
}} catch {{
    $falhouPonto = $true
}}

$InstallDir = {_ps_quote(inst3)}
$DadosDir = ''
$falhouObsPonto = $false
try {{
    $null = ValidarDestinoEspelho {_ps_quote(cod3)}
}} catch {{
    $falhouObsPonto = $true
}}

$userProfile = NormalizarCaminho ([Environment]::GetFolderPath('UserProfile'))
$res = @{{
    ler_export = LerEnv {_ps_quote(cod1 / ".env")} 'BANIDO_BASE_DIR'
    ler_obs = LerEnv {_ps_quote(cod1 / ".env")} 'BANIDO_OBS_DIR'
    ler_comentado = LerEnv {_ps_quote(cod1 / ".env")} 'BANIDO_TEMP_DIR'
    res_vazio = ResolverCaminhoEnv '' {_ps_quote(cod1)}
    res_rel = ResolverCaminhoEnv 'meus_dados' {_ps_quote(cod1)}
    res_dot_rel = ResolverCaminhoEnv './meus_dados' {_ps_quote(cod1)}
    res_ponto = ResolverCaminhoEnv '.' {_ps_quote(cod1)}
    res_irmao = ResolverCaminhoEnv '../dados' {_ps_quote(cod1)}
    res_tilde = ResolverCaminhoEnv '~' {_ps_quote(cod1)}
    res_tilde_sub = ResolverCaminhoEnv '~/banido_dados' {_ps_quote(cod1)}
    res_abs = ResolverCaminhoEnv 'E:/BanidoStudio/data' {_ps_quote(cod1)}
    user_profile = $userProfile
    extras1 = $extras1
    falhou_ponto = $falhouPonto
    falhou_obs_ponto = $falhouObsPonto
}}
$res | ConvertTo-Json -Compress
""",
        encoding="utf-8",
    )

    proc = subprocess.run(
        ["pwsh", "-NoProfile", "-File", str(driver)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    out = json.loads(proc.stdout.strip())
    assert out["ler_export"] == "./meus_dados"
    assert out["ler_obs"] == "gravacoes_obs"
    assert out["ler_comentado"] is None
    assert out["res_vazio"] is None
    assert out["res_rel"] == str(cod1 / "meus_dados")
    assert out["res_dot_rel"] == str(cod1 / "meus_dados")
    assert out["res_ponto"] == str(cod1)
    assert out["res_irmao"] == str(inst1 / "dados")
    assert out["res_tilde"] == out["user_profile"]
    assert out["res_tilde_sub"] == str(Path(out["user_profile"]) / "banido_dados")
    assert out["res_abs"] == "E:\\BanidoStudio\\data"
    assert out["extras1"] == [str(cod1 / "meus_dados"), str(cod1 / "gravacoes_obs")]
    assert out["falhou_ponto"] is True
    assert out["falhou_obs_ponto"] is True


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


def test_psscriptanalyzer_settings_habilita_error_e_warning_com_exclusoes_minimas():
    settings_path = RAIZ / "installer" / "PSScriptAnalyzerSettings.psd1"
    raw = settings_path.read_bytes().decode("ascii")
    assert "'Error'" in raw and "'Warning'" in raw
    assert "'PSAvoidUsingWriteHost'" in raw
    assert "'PSUseApprovedVerbs'" in raw
    for regra_critica in (
        "PSAvoidUsingEmptyCatchBlock",
        "PSPossibleIncorrectComparisonWithNull",
        "PSAvoidUsingInvokeExpression",
        "PSAvoidUsingPlainTextForPassword",
    ):
        assert regra_critica not in raw


def test_build_installer_script_compartilhado_valida_version_iscc_e_exe():
    script_path = RAIZ / "installer" / "build_installer.ps1"
    raw = script_path.read_bytes().decode("ascii")
    assert "InnoSetupVersion = '6.7.1'" in raw
    assert "Set-Content -Path $versionFile -Value $Version -Encoding ASCII -NoNewline" in raw
    assert '"/DAppVersion=$Version"' in raw
    assert "banido_studio.iss" in raw
    assert "BanidoStudio-Setup.exe" in raw
    assert "$exeInfo.Length -le 0" in raw


def test_ci_e_release_compartilham_build_installer_e_ci_executa_psscriptanalyzer():
    ci = (RAIZ / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    release = (RAIZ / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")

    assert "windows-test:" in ci
    assert "contents: read" in ci
    assert "Parser]::ParseFile" in ci
    assert "Invoke-ScriptAnalyzer" in ci
    assert "installer/PSScriptAnalyzerSettings.psd1" in ci
    assert "./installer/build_installer.ps1 -Version 0.0.0-ci -InstallInnoSetup" in ci

    assert "build-installer:" in release
    assert "contents: read" in release
    assert "./installer/build_installer.ps1 -Version $v -InstallInnoSetup" in release
    assert "BanidoStudio-Setup.exe" in release
    assert "BanidoStudio-Setup.exe.sha256" in release


@pytest.mark.skipif(sys.platform != "win32", reason="roda o desinstalador de verdade; só no Windows")
def test_desinstalar_apagando_dados_mantem_arquivos_que_nao_sao_do_programa(tmp_path):
    instalacao = tmp_path / "instalacao"
    codigo = instalacao / "codigo"
    dados = tmp_path / "Videos"  # pasta que o usuário já usava para outras coisas
    codigo.mkdir(parents=True)
    for sub in ("database", "vozes_amigos", "Cortes"):
        (dados / sub).mkdir(parents=True)
        (dados / sub / "x.bin").write_bytes(b"x")
    (dados / "ferias.mp4").write_bytes(b"video pessoal")
    (codigo / ".env").write_text(f'BANIDO_BASE_DIR="{dados.as_posix()}"\n', encoding="utf-8")

    res = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(RAIZ / "installer" / "Desinstalar.ps1"),
            "-InstallDir",
            str(instalacao),
            "-DaTemp",
        ],
        input="S\nAPAGAR\n",
        capture_output=True,
        text=True,
        errors="replace",
        timeout=120,
    )

    assert res.returncode == 0, res.stdout + res.stderr
    assert (dados / "ferias.mp4").read_bytes() == b"video pessoal"
    assert not (dados / "database").exists(), res.stdout
    assert not (dados / "Cortes").exists()
    assert not codigo.exists()


def test_inno_setup_sanitiza_install_dir_valida_escrita_e_escapa_argumentos_powershell():
    iss = (RAIZ / "installer" / "banido_studio.iss").read_text(encoding="utf-8")

    m_san = re.search(r"function SanitizarInstallDir\b.*?end;", iss, re.DOTALL)
    assert m_san, "function SanitizarInstallDir nao encontrada"
    corpo_san = m_san.group(0)
    assert "(Length(Limpo) = 2) and (Limpo[2] = ':')" in corpo_san
    assert "ExpandConstant('{localappdata}\\BanidoStudio')" in corpo_san
    assert "':\\BanidoStudio'" in corpo_san

    m_next = re.search(r"if CurPageID = wpSelectDir then(.*?)if CurPageID = DadosPage\.ID then", iss, re.DOTALL)
    assert m_next, "Bloco wpSelectDir em NextButtonClick nao encontrado"
    bloco_select = m_next.group(1)
    assert "SanitizarInstallDir(WizardDirValue)" in bloco_select
    assert "WizardForm.DirEdit.Text := Pasta;" in bloco_select
    assert "if not TestarEscritaPasta(Pasta) then" in bloco_select

    m_esc = re.search(r"function EscaparDirParaPowerShell\b.*?end;", iss, re.DOTALL)
    assert m_esc, "function EscaparDirParaPowerShell nao encontrada"
    corpo_esc = m_esc.group(0)
    assert "Result := Limpo + '\\'" in corpo_esc
    assert "Result := Limpo + '\\\\'" in corpo_esc

    m_uninst = re.search(r"\[UninstallRun\](.*?)\[UninstallDelete\]", iss, re.DOTALL)
    assert m_uninst, "Secao [UninstallRun] nao encontrada"
    uninst_txt = m_uninst.group(1)
    assert '-InstallDir ""{code:InstallDirPowerShell}""' in uninst_txt
    assert '-InstallDir ""{app}""' not in uninst_txt

    m_step = re.search(r"procedure CurStepChanged\(CurStep: TSetupStep\);.*$", iss, re.DOTALL)
    assert m_step
    step_txt = m_step.group(0)
    assert "' -InstallDir \"' + InstallDirPowerShell('') + '\"'" in step_txt
    assert "' -InstallDir \"' + ExpandConstant('{app}') + '\"'" not in step_txt
    assert "EscaparDirParaPowerShell(ExpandConstant('{app}\\fonte'))" in step_txt
    assert "EscaparDirParaPowerShell(DadosDir(''))" in step_txt


def test_instalador_rejeita_raiz_de_unidade_em_problema_pasta_programa():
    ps1 = (RAIZ / "installer" / "Instalar.ps1").read_text(encoding="ascii")
    m_fn = re.search(r"function ProblemaPastaPrograma\b.*?\r?\n\}", ps1, re.DOTALL)
    assert m_fn, "function ProblemaPastaPrograma nao encontrada"
    corpo = m_fn.group(0)
    assert "IsNullOrWhiteSpace($dir)" in corpo
    assert "^[A-Za-z]:$" in corpo
    assert "[IO.Path]::GetPathRoot" in corpo
    assert "($a -ieq $raiz)" in corpo


def test_instalador_faz_backup_codigo_copia_version_tardio_e_restaura_no_catch():
    ps1 = (RAIZ / "installer" / "Instalar.ps1").read_text(encoding="ascii")

    assert "$script:BackupCodigoDir = Join-Path $dir 'codigo.bak'" in ps1

    m_robo = re.search(r"& robocopy \$FonteDir \$CodigoDir[^\r\n]+", ps1)
    assert m_robo, "Comando robocopy de $FonteDir para $CodigoDir nao encontrado"
    assert "/XF .env VERSION" in m_robo.group(0)

    idx_backup_check = ps1.index("Test-Path -LiteralPath (Join-Path $CodigoDir 'app\\main.py')")
    idx_backup_copy = ps1.index("& robocopy $CodigoDir $script:BackupCodigoDir /MIR")
    idx_main_copy = ps1.index("& robocopy $FonteDir $CodigoDir /MIR")
    assert idx_backup_check < idx_backup_copy < idx_main_copy

    m_bak_cmd = re.search(r"& robocopy \$CodigoDir \$script:BackupCodigoDir[^\r\n]+", ps1)
    assert m_bak_cmd
    bak_cmd = m_bak_cmd.group(0)
    assert "/XF .env" in bak_cmd
    for pasta in (".venv", "data", "__pycache__"):
        assert pasta in bak_cmd

    idx_torch = ps1.index('ExecutarImportTorch "import torch; print(torch.__version__')
    idx_bat = ps1.index("Set-Content -Path $launcher -Value $bat -Encoding ASCII")
    idx_shortcut = ps1.index("$shell.CreateShortcut(")
    idx_ultima = ps1.index("banido_ultima_instalacao.txt")
    idx_version = ps1.index("Copy-Item -LiteralPath $versionFonte -Destination $versionDestino -Force")
    idx_rm_bak = ps1.index("if ($script:BackupCodigoCriado -and (Test-Path -LiteralPath $script:BackupCodigoDir))")
    idx_concluida = ps1.index("INSTALACAO CONCLUIDA!")
    assert idx_torch < idx_bat < idx_shortcut < idx_ultima < idx_version < idx_rm_bak < idx_concluida

    m_rest = re.search(r"function RestaurarBackupCodigo\b.*?\r?\n\}", ps1, re.DOTALL)
    assert m_rest, "function RestaurarBackupCodigo nao encontrada"
    corpo_rest = m_rest.group(0)
    assert "& robocopy $script:BackupCodigoDir $CodigoDir /MIR" in corpo_rest
    assert "/XF .env" in corpo_rest
    assert " data " in corpo_rest

    m_catch = re.search(r"\r?\ncatch\s*\{.*\r?\n\}", ps1, re.DOTALL)
    assert m_catch, "Bloco catch nao encontrado em Instalar.ps1"
    bloco_catch = m_catch.group(0)
    assert "RestaurarBackupCodigo" in bloco_catch
    assert bloco_catch.index("RestaurarBackupCodigo") < bloco_catch.index("exit 1")


def test_inno_setup_atalhos_condicionais_e_tela_final_de_falha():
    iss = (RAIZ / "installer" / "banido_studio.iss").read_text(encoding="utf-8")

    assert "[Icons]" not in iss
    assert "procedure CriarAtalhosInstalacao;" in iss
    m_atalhos = re.search(r"procedure CriarAtalhosInstalacao;.*?procedure CurPageChanged", iss, re.DOTALL)
    assert m_atalhos, "Corpo de CriarAtalhosInstalacao nao encontrado"
    corpo_atalhos = m_atalhos.group(0)
    assert "CreateShellLink(" in corpo_atalhos
    assert "{autoprograms}\\Banido Studio AI.lnk" in corpo_atalhos
    assert "{autodesktop}\\Banido Studio AI.lnk" in corpo_atalhos
    assert "WizardIsTaskSelected('desktopicon')" in corpo_atalhos

    m_step = re.search(r"procedure CurStepChanged\(CurStep: TSetupStep\);.*$", iss, re.DOTALL)
    assert m_step
    corpo_step = m_step.group(0)
    ramo_sucesso, ramo_falha = corpo_step.split("else\n  begin", 1)
    assert "CriarAtalhosInstalacao;" in ramo_sucesso
    assert "CriarAtalhosInstalacao" not in ramo_falha
    assert "RegDeleteKeyIncludingSubkeys(" in ramo_falha

    m_page = re.search(r"procedure CurPageChanged\(CurPageID: Integer\);.*?procedure CurStepChanged", iss, re.DOTALL)
    assert m_page, "procedure CurPageChanged nao encontrada"
    corpo_page = m_page.group(0)
    assert "(CurPageID = wpFinished) and (not InstalacaoPsOk)" in corpo_page
    assert "WizardForm.FinishedHeadingLabel.Caption :=" in corpo_page
    assert "WizardForm.FinishedLabel.Caption :=" in corpo_page
    assert "instalacao.log" in corpo_page


def test_inno_setup_registra_launcher_previo_e_limpa_orfaos_na_falha():
    iss = (RAIZ / "installer" / "banido_studio.iss").read_text(encoding="utf-8")
    m_step = re.search(r"procedure CurStepChanged\(CurStep: TSetupStep\);.*$", iss, re.DOTALL)
    assert m_step, "procedure CurStepChanged nao encontrada"
    corpo_step = m_step.group(0)

    idx_exec = corpo_step.index("Exec('powershell.exe',")
    idx_launcher_path = corpo_step.index("LauncherPath := ExpandConstant('{app}\\Banido_Studio.bat');")
    idx_existia = corpo_step.index("LauncherExistiaAntes := FileExists(LauncherPath);")
    assert idx_launcher_path < idx_existia < idx_exec

    _, ramo_falha = corpo_step.split("else\n  begin", 1)
    assert "(not IsAtualizacao) and (not LauncherExistiaAntes)" in ramo_falha
    assert "(not IsAtualizacao) and (not FileExists(LauncherPath))" not in ramo_falha
    idx_del_launcher = ramo_falha.index("DeleteFile(LauncherPath);")
    idx_del_uninstall = ramo_falha.index(
        "RegDeleteKeyIncludingSubkeys(HKA, 'Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\"
    )
    assert idx_del_launcher < idx_del_uninstall
    assert "if IsAtualizacao and FileExists(LauncherPath) then" in ramo_falha


@pytest.mark.skipif(
    sys.platform != "win32" or shutil.which("pwsh") is None,
    reason="Execucao real dos helpers PowerShell requer Windows com pwsh",
)
def test_problema_pasta_programa_comportamento_windows(tmp_path):
    ps1 = (RAIZ / "installer" / "Instalar.ps1").read_text(encoding="ascii")
    m_fn = re.search(r"function ProblemaPastaPrograma\b.*?\r?\n\}", ps1, re.DOTALL)
    assert m_fn, "function ProblemaPastaPrograma nao encontrada"

    helper = tmp_path / "helper_prog.ps1"
    helper.write_text(m_fn.group(0), encoding="ascii")

    fonte = tmp_path / "fonte"
    fonte.mkdir()

    def _ps_quote(p: Path) -> str:
        return "'" + str(p).replace("'", "''") + "'"

    driver = tmp_path / "run_prog.ps1"
    driver.write_text(
        f""". {_ps_quote(helper)}
$FonteDir = {_ps_quote(fonte)}
$res = @{{
    vazio = [bool](ProblemaPastaPrograma '')
    raiz_e = [bool](ProblemaPastaPrograma 'E:\\')
    raiz_e_sem_barra = [bool](ProblemaPastaPrograma 'E:')
    raiz_e_slash = [bool](ProblemaPastaPrograma 'E:/')
    raiz_c = [bool](ProblemaPastaPrograma 'C:\\')
    dentro_fonte = [bool](ProblemaPastaPrograma {_ps_quote(fonte / "sub")})
    valida = [bool](ProblemaPastaPrograma 'E:\\BanidoStudio')
}}
$res | ConvertTo-Json -Compress
""",
        encoding="utf-8",
    )

    proc = subprocess.run(
        ["pwsh", "-NoProfile", "-File", str(driver)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    out = json.loads(proc.stdout.strip())
    assert out["vazio"] is True
    assert out["raiz_e"] is True
    assert out["raiz_e_sem_barra"] is True
    assert out["raiz_e_slash"] is True
    assert out["raiz_c"] is True
    assert out["dentro_fonte"] is True
    assert out["valida"] is False


@pytest.mark.skipif(
    sys.platform != "win32" or shutil.which("pwsh") is None,
    reason="Execucao real dos helpers PowerShell requer Windows com pwsh",
)
def test_iniciar_ps1_helpers_comportamento_launcher_windows(tmp_path):
    iniciar_ps1 = RAIZ / "installer" / "Iniciar.ps1"

    env_bom = tmp_path / ".env"
    env_bom.write_bytes(
        b"\xef\xbb\xbf"
        + (
            "BANIDO_HOST=192.168.1.50 # rede local\n"
            "BANIDO_PORT=8765 # porta local\n"
            'BANIDO_OBS_DIR="C:\\Videos\\Som & Voz!" # comentario\n'
        ).encode("utf-8")
    )

    def _ps_quote(p: Path) -> str:
        return "'" + str(p).replace("'", "''") + "'"

    driver = tmp_path / "run_iniciar_helpers.ps1"
    driver.write_text(
        f""". {_ps_quote(iniciar_ps1)}
$cfg = LerConfigEnv {_ps_quote(env_bom)}
$urlsLan = ObterUrlsServidor $cfg.Host $cfg.Port
$urlsWild4 = ObterUrlsServidor '0.0.0.0' 8765
$urlsWild6 = ObterUrlsServidor '::' 8765
$urlsLocal = ObterUrlsServidor '127.0.0.1' 8765
$res = @{{
    host = $cfg.Host
    port = $cfg.Port
    obs_dir = $cfg.Values['BANIDO_OBS_DIR']
    lan_probe = $urlsLan.ProbeUrl
    lan_open = $urlsLan.OpenUrl
    wild4_probe = $urlsWild4.ProbeUrl
    wild4_open = $urlsWild4.OpenUrl
    wild6_probe = $urlsWild6.ProbeUrl
    local_probe = $urlsLocal.ProbeUrl
    local_open = $urlsLocal.OpenUrl
    store_alias = EhAliasWindowsApps 'C:\\Users\\User\\AppData\\Local\\Microsoft\\WindowsApps\\python.exe'
    real_python = EhAliasWindowsApps 'C:\\Python311\\python.exe'
}}
$res | ConvertTo-Json -Compress
""",
        encoding="utf-8",
    )

    proc = subprocess.run(
        ["pwsh", "-NoProfile", "-File", str(driver)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    out = json.loads(proc.stdout.strip())
    assert out["host"] == "192.168.1.50"
    assert out["port"] == 8765
    assert out["obs_dir"] == r"C:\Videos\Som & Voz!"
    assert out["lan_probe"] == "http://192.168.1.50:8765/api/status"
    assert out["lan_open"] == "http://192.168.1.50:8765"
    assert out["wild4_probe"] == "http://127.0.0.1:8765/api/status"
    assert out["wild4_open"] == "http://localhost:8765"
    assert out["wild6_probe"] == "http://127.0.0.1:8765/api/status"
    assert out["local_probe"] == "http://127.0.0.1:8765/api/status"
    assert out["local_open"] == "http://localhost:8765"
    assert out["store_alias"] is True
    assert out["real_python"] is False


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="Smoke test real de cmd.exe e PowerShell 5.1 requer Windows",
)
def test_launcher_windows_smoke_pasta_com_caracteres_especiais_e_utf8_bom(tmp_path):
    import os

    def _montar_app(app_dir: Path, resultado_json: Path) -> None:
        (app_dir / "installer").mkdir(parents=True, exist_ok=True)
        shutil.copy2(RAIZ / "Iniciar_Banido_Studio.bat", app_dir / "Iniciar_Banido_Studio.bat")
        shutil.copy2(RAIZ / "installer" / "Iniciar.ps1", app_dir / "installer" / "Iniciar.ps1")
        (app_dir / ".env").write_bytes(
            b"\xef\xbb\xbf"
            + ("BANIDO_PORT=8765 # porta local\nBANIDO_HOST=192.168.1.50 # rede local\n").encode("utf-8")
        )
        # Stubs leves de fastapi/uvicorn no PYTHONPATH para validar argv e PYTHONUTF8 sem subir servidor real.
        (app_dir / "fastapi.py").write_text("# stub\n", encoding="utf-8")
        (app_dir / "uvicorn.py").write_text(
            "import json, os, sys\n"
            "from pathlib import Path\n"
            "if __name__ == '__main__':\n"
            f"    Path({str(resultado_json)!r}).write_text(\n"
            "        json.dumps({'argv': sys.argv[1:], 'pythonutf8': os.environ.get('PYTHONUTF8'), 'cwd': os.getcwd()}),\n"
            "        encoding='utf-8',\n"
            "    )\n"
            "    sys.exit(4)\n",
            encoding="utf-8",
        )

    base_env = os.environ.copy()
    base_env.pop("PYTHONUTF8", None)
    base_env.pop("BANIDO_HOST", None)
    base_env.pop("BANIDO_PORT", None)
    base_env["BANIDO_NO_AUTOINSTALL"] = "1"

    # 1. Iniciar_Banido_Studio.bat em pasta com espacos, & e !
    pasta_especial = tmp_path / "Som & Voz!"
    out_iniciar = tmp_path / "out_iniciar.json"
    _montar_app(pasta_especial, out_iniciar)
    env_iniciar = base_env.copy()
    env_iniciar["BANIDO_PYTHON"] = sys.executable

    proc1 = subprocess.run(
        ["cmd.exe", "/d", "/c", "Iniciar_Banido_Studio.bat"],
        cwd=str(pasta_especial),
        env=env_iniciar,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert proc1.returncode == 0, proc1.stdout + proc1.stderr
    assert str(pasta_especial) in proc1.stdout
    assert "http://192.168.1.50:8765" in proc1.stdout
    dados1 = json.loads(out_iniciar.read_text(encoding="utf-8"))
    assert dados1["pythonutf8"] == "1"
    assert dados1["argv"] == ["app.main:app", "--host", "192.168.1.50", "--port", "8765"]
    assert Path(dados1["cwd"]).resolve() == pasta_especial.resolve()

    # 2. Banido_Studio.bat gerado por installer/Instalar.ps1 em pasta com espacos, & e !
    inst_especial = tmp_path / "Instalar & Rodar!"
    codigo_dir = inst_especial / "codigo"
    out_banido = tmp_path / "out_banido.json"
    _montar_app(codigo_dir, out_banido)
    subprocess.run(
        ["cmd.exe", "/d", "/c", "mklink", "/J", str(inst_especial / "runtime"), str(Path(sys.executable).parent)],
        check=True,
        capture_output=True,
    )
    instalar_ps1 = (RAIZ / "installer" / "Instalar.ps1").read_text(encoding="ascii")
    m_bat = re.search(r"\$bat\s*=\s*@\((.*?)\)", instalar_ps1, re.DOTALL)
    assert m_bat
    linhas_bat = re.findall(r"'([^']*)'", m_bat.group(1))
    banido_bat = inst_especial / "Banido_Studio.bat"
    banido_bat.write_text("\r\n".join(linhas_bat) + "\r\n", encoding="ascii")

    env_banido = base_env.copy()
    env_banido.pop("BANIDO_PYTHON", None)
    proc2 = subprocess.run(
        ["cmd.exe", "/d", "/c", "Banido_Studio.bat"],
        cwd=str(inst_especial),
        env=env_banido,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert proc2.returncode == 0, proc2.stdout + proc2.stderr
    assert str(codigo_dir) in proc2.stdout
    dados2 = json.loads(out_banido.read_text(encoding="utf-8"))
    assert dados2["pythonutf8"] == "1"
    assert dados2["argv"] == ["app.main:app", "--host", "192.168.1.50", "--port", "8765"]

    # 3. Apenas stub WindowsApps\python.exe no PATH -> launcher ignora o alias e retorna erro esperado
    fake_store_dir = tmp_path / "Microsoft" / "WindowsApps"
    fake_store_dir.mkdir(parents=True)
    (fake_store_dir / "python.exe").write_bytes(b"stub")

    env_store = base_env.copy()
    env_store.pop("BANIDO_PYTHON", None)
    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    env_store["PATH"] = ";".join(
        [
            str(fake_store_dir),
            rf"{system_root}\System32",
            rf"{system_root}\System32\WindowsPowerShell\v1.0",
        ]
    )
    proc3 = subprocess.run(
        ["cmd.exe", "/d", "/c", "Iniciar_Banido_Studio.bat"],
        cwd=str(pasta_especial),
        env=env_store,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert proc3.returncode == 1
    assert "Python nao encontrado" in proc3.stdout
