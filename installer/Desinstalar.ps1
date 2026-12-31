<#
  Banido Studio AI - desinstalador.

  Remove o programa instalado por Instalar.ps1 (Python portatil, bibliotecas, FFmpeg, MKVToolNix, atalho).
  Por padrao MANTEM os seus dados (gravacoes, cortes, vozes, banco de dados, modelos e o arquivo .env).
  Os dados so sao apagados se voce digitar APAGAR quando for perguntado.
  Nunca mexe em pastas de modelos que ficam FORA da pasta de dados (ex.: de uma instalacao antiga).

  -Quieto: sem perguntas; mantem os dados (usado pelo desinstalador do Windows / Inno Setup).

  Obs.: arquivo ASCII de proposito (PowerShell 5.1 le arquivos sem BOM como ANSI).
#>
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'BanidoStudio'),
    [switch]$Quieto,
    [switch]$DaTemp
)

$ErrorActionPreference = 'Stop'

function NormalizarCaminho([string]$caminho) {
    if ([string]::IsNullOrWhiteSpace($caminho)) { return '' }
    $c = $caminho.Trim().Replace('/', '\')
    if ($c -match '^[A-Za-z]:$') { $c += '\' }
    $full = [IO.Path]::GetFullPath($c)
    $raiz = [IO.Path]::GetPathRoot($full)
    if ($raiz -and $full.Equals($raiz, [StringComparison]::OrdinalIgnoreCase)) {
        if ($full -match '^[A-Za-z]:$') { return $full + '\' }
        return $full
    }
    return $full.TrimEnd('\')
}

function PrefixoDiretorio([string]$dir) {
    $norm = NormalizarCaminho $dir
    if (-not $norm) { return '' }
    if ($norm.EndsWith('\')) { return $norm }
    return $norm + '\'
}

function EhRaizDeUnidade([string]$caminho) {
    if ([string]::IsNullOrWhiteSpace($caminho)) { return $false }
    $norm = NormalizarCaminho $caminho
    $raiz = [IO.Path]::GetPathRoot($norm)
    if ([string]::IsNullOrWhiteSpace($raiz)) { return $false }
    return $norm.Equals($raiz, [StringComparison]::OrdinalIgnoreCase)
}

function CaminhosIguais([string]$a, [string]$b) {
    if ([string]::IsNullOrWhiteSpace($a) -or [string]::IsNullOrWhiteSpace($b)) { return $false }
    return (NormalizarCaminho $a).Equals((NormalizarCaminho $b), [StringComparison]::OrdinalIgnoreCase)
}

function CaminhoDentroDe([string]$caminho, [string]$dirBase) {
    if ([string]::IsNullOrWhiteSpace($caminho) -or [string]::IsNullOrWhiteSpace($dirBase)) { return $false }
    $cNorm = NormalizarCaminho $caminho
    $prefixo = PrefixoDiretorio $dirBase
    if (-not $prefixo) { return $false }
    return $cNorm.StartsWith($prefixo, [StringComparison]::OrdinalIgnoreCase)
}

function ResolverCaminhoDados([string]$valorEnv, [string]$dirCodigo) {
    if ([string]::IsNullOrWhiteSpace($valorEnv)) {
        return NormalizarCaminho (Join-Path $dirCodigo 'data')
    }
    $bruto = $valorEnv.Trim().Replace('/', '\')
    if ($bruto -match '^~($|\\)') {
        $homeDir = [Environment]::GetFolderPath('UserProfile')
        if ($bruto.Length -eq 1) { $bruto = $homeDir }
        else { $bruto = Join-Path $homeDir $bruto.Substring(2) }
    }
    if ($bruto -match '^[A-Za-z]:$') { $bruto += '\' }
    if ([IO.Path]::IsPathRooted($bruto) -and ($bruto -match '^[A-Za-z]:\\' -or $bruto.StartsWith('\\'))) {
        return NormalizarCaminho $bruto
    }
    return NormalizarCaminho (Join-Path $dirCodigo $bruto)
}

$InstallDir = NormalizarCaminho $InstallDir

# Roda a partir de uma copia em %TEMP% para poder apagar a propria pasta de instalacao.
if (-not $DaTemp) {
    $tmp = Join-Path $env:TEMP 'Desinstalar_Banido_Studio.ps1'
    Copy-Item -LiteralPath $PSCommandPath -Destination $tmp -Force
    $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $tmp, '-InstallDir', $InstallDir, '-DaTemp')
    if ($Quieto) { $a += '-Quieto' }
    & powershell.exe @a
    exit $LASTEXITCODE
}

function Perguntar([string]$texto, [string]$padrao) {
    try {
        $r = Read-Host $texto
        if ([string]::IsNullOrWhiteSpace($r)) { return $padrao }
        return $r.Trim()
    } catch { return $padrao }
}

function Remover([string]$caminho) {
    if (-not (Test-Path -LiteralPath $caminho)) { return }
    try { Remove-Item -LiteralPath $caminho -Recurse -Force -ErrorAction Stop }
    catch { Write-Host "    nao consegui remover $caminho ($($_.Exception.Message))" -ForegroundColor Yellow }
}

function LerEnv([string]$arq, [string]$chave) {
    if (-not (Test-Path -LiteralPath $arq)) { return $null }
    $chaveEsc = [regex]::Escape($chave)
    foreach ($l in (Get-Content -LiteralPath $arq -Encoding UTF8)) {
        if ($l -match "^\s*(?:export\s+)?$chaveEsc\s*=\s*(.*)$") { return $Matches[1].Trim().Trim('"').Trim("'") }
    }
    return $null
}

function ObterPastasDadosProtegidas([string]$envFile, [string]$dirCodigo) {
    $lista = New-Object System.Collections.Generic.List[string]
    $base = ResolverCaminhoDados (LerEnv $envFile 'BANIDO_BASE_DIR') $dirCodigo
    if (-not [string]::IsNullOrWhiteSpace($base)) { $lista.Add($base) }
    foreach ($chave in @('BANIDO_BASE_DIR', 'BANIDO_OBS_DIR', 'BANIDO_CLIPS_DIR', 'BANIDO_VOICE_BANK_DIR', 'BANIDO_MODELS_DIR')) {
        $valor = LerEnv $envFile $chave
        if ([string]::IsNullOrWhiteSpace($valor)) { continue }
        try {
            $resolvido = ResolverCaminhoDados $valor $dirCodigo
        } catch {
            Write-Verbose "Caminho invalido em ${chave}: $($_.Exception.Message)"
            continue
        }
        if ([string]::IsNullOrWhiteSpace($resolvido)) { continue }
        $jaExiste = $false
        foreach ($existente in $lista) {
            if (CaminhosIguais $existente $resolvido) {
                $jaExiste = $true
                break
            }
        }
        if (-not $jaExiste) { $lista.Add($resolvido) }
    }
    return @($lista.ToArray())
}

function RemoverPreservandoCaminhos([string]$caminhoAlvo, [string[]]$caminhosProtegidos) {
    if (-not (Test-Path -LiteralPath $caminhoAlvo)) { return }
    $alvoNorm = NormalizarCaminho $caminhoAlvo
    $protegidosNorm = @()
    foreach ($p in @($caminhosProtegidos)) {
        if ([string]::IsNullOrWhiteSpace($p)) { continue }
        $pNorm = NormalizarCaminho $p
        if ((CaminhosIguais $alvoNorm $pNorm) -or (CaminhoDentroDe $alvoNorm $pNorm)) { return }
        $protegidosNorm += $pNorm
    }
    $ehAncestral = $false
    foreach ($pNorm in $protegidosNorm) {
        if (CaminhoDentroDe $pNorm $alvoNorm) {
            $ehAncestral = $true
            break
        }
    }
    if (-not $ehAncestral) {
        Remover $caminhoAlvo
        return
    }
    if (Test-Path -LiteralPath $caminhoAlvo -PathType Container) {
        foreach ($item in @(Get-ChildItem -LiteralPath $caminhoAlvo -Force)) {
            RemoverPreservandoCaminhos $item.FullName $protegidosNorm
        }
    }
}

function LimparCodigoPreservandoDados([string]$dirAtual, [string]$dirCodigo, [string[]]$dirsProtegidos) {
    if (-not (Test-Path -LiteralPath $dirAtual)) { return }
    $atualNorm = NormalizarCaminho $dirAtual
    $envProtegido = NormalizarCaminho (Join-Path $dirCodigo '.env')
    $protegidos = @($envProtegido)
    foreach ($p in @($dirsProtegidos)) {
        if ([string]::IsNullOrWhiteSpace($p)) { continue }
        $pNorm = NormalizarCaminho $p
        if ((CaminhosIguais $atualNorm $pNorm) -or (CaminhoDentroDe $atualNorm $pNorm)) { return }
        $protegidos += $pNorm
    }
    foreach ($item in @(Get-ChildItem -LiteralPath $dirAtual -Force)) {
        RemoverPreservandoCaminhos $item.FullName $protegidos
    }
}

try {
    if (-not (Test-Path -LiteralPath $InstallDir)) {
        Write-Host "Nada para remover: $InstallDir nao existe."
        exit 0
    }

    $codigo = NormalizarCaminho (Join-Path $InstallDir 'codigo')
    $envFile = Join-Path $codigo '.env'
    $dadosBruto = LerEnv $envFile 'BANIDO_BASE_DIR'
    $dados = ResolverCaminhoDados $dadosBruto $codigo
    $pastasProtegidas = @(ObterPastasDadosProtegidas $envFile $codigo)
    $pastasExtras = @($pastasProtegidas | Where-Object {
        (-not (CaminhosIguais $_ $dados)) -and (-not (CaminhoDentroDe $_ $dados))
    })
    $prefixoInstall = PrefixoDiretorio $InstallDir

    $apagarDados = $false
    if (-not $Quieto) {
        Write-Host ''
        Write-Host 'DESINSTALAR O BANIDO STUDIO AI' -ForegroundColor Cyan
        Write-Host "Programa: $InstallDir"
        Write-Host "Seus dados (gravacoes, cortes, banco): $dados"
        if ($pastasExtras.Count -gt 0) {
            Write-Host "Outras pastas de dados no .env: $($pastasExtras -join ', ')"
        }
        $r = Perguntar 'Remover o programa? Seus dados serao MANTIDOS. (S/N) [N]' 'N'
        if ($r -notmatch '^[sSyY]') { Write-Host 'Cancelado. Nada foi alterado.'; exit 0 }
        Write-Host ''
        Write-Host 'Deseja apagar TAMBEM os dados? Isso NAO pode ser desfeito.' -ForegroundColor Yellow
        $r = Perguntar 'Digite APAGAR para apagar os dados, ou apenas Enter para mante-los' ''
        $apagarDados = ($r -ceq 'APAGAR')
    }

    # Fecha o que estiver rodando a partir da pasta de instalacao (servidor, workers).
    Write-Host 'Encerrando processos do Banido Studio...'
    Get-Process -ErrorAction SilentlyContinue | Where-Object {
        $p = $null; try { $p = $_.Path } catch { Write-Verbose "Processo sem caminho acessivel: $($_.Exception.Message)" }
        $p -and $prefixoInstall -and $p.StartsWith($prefixoInstall, [StringComparison]::OrdinalIgnoreCase)
    } | ForEach-Object { try { Stop-Process -Id $_.Id -Force -ErrorAction Stop } catch { Write-Verbose "Nao foi possivel encerrar processo $($_.Id): $($_.Exception.Message)" } }
    Start-Sleep -Seconds 2

    Write-Host 'Removendo atalho...'
    $desktop = [Environment]::GetFolderPath('Desktop')
    $instalacaoPadrao = NormalizarCaminho (Join-Path $env:LOCALAPPDATA 'BanidoStudio')
    if (CaminhosIguais $InstallDir $instalacaoPadrao) {
        Remover (Join-Path $desktop 'Banido Studio AI.lnk')
    } else {
        if (-not (EhRaizDeUnidade $InstallDir)) {
            $folha = Split-Path $InstallDir -Leaf
            if ($folha -and $folha -notmatch '[\\/:*?<>|"]') {
                Remover (Join-Path $desktop ('Banido Studio AI (' + $folha + ').lnk'))
            }
        }
        $lnkPadrao = Join-Path $desktop 'Banido Studio AI.lnk'
        if (Test-Path -LiteralPath $lnkPadrao) {
            try {
                $shell = New-Object -ComObject WScript.Shell
                $alvo = $shell.CreateShortcut($lnkPadrao).TargetPath
                if ($alvo -and (CaminhosIguais $alvo (Join-Path $InstallDir 'Banido_Studio.bat'))) { Remover $lnkPadrao }
            } catch { Write-Verbose "Nao foi possivel inspecionar atalho: $($_.Exception.Message)" }
        }
    }

    Write-Host 'Removendo programa...'
    foreach ($sub in 'runtime', 'tools', 'cache', 'fonte', 'codigo.bak') {
        RemoverPreservandoCaminhos (Join-Path $InstallDir $sub) $pastasProtegidas
    }
    foreach ($f in 'Banido_Studio.bat', 'instalacao.log') {
        RemoverPreservandoCaminhos (Join-Path $InstallDir $f) $pastasProtegidas
    }

    if ($apagarDados) {
        if ((EhRaizDeUnidade $dados) -or $dados.Length -lt 8) {
            Write-Host "Por seguranca, nao apago $dados (parece uma pasta raiz). Apague manualmente se quiser." -ForegroundColor Yellow
        } else {
            # A pasta de dados e escolhida pelo usuario e pode ter outras coisas (ex.: E:\Videos):
            # apaga so o que o programa cria e remove a pasta apenas se ficar vazia.
            Write-Host "Apagando dados do Banido Studio em $dados ..."
            foreach ($sub in 'database', 'obs_recordings', 'models', 'vozes_amigos', 'Cortes', 'temp', 'backups', 'obs_backups') {
                Remover (Join-Path $dados $sub)
            }
            if (Test-Path -LiteralPath $dados) {
                if (-not (Get-ChildItem -LiteralPath $dados -Force)) { Remover $dados }
                else { Write-Host "    $dados foi mantida porque tem arquivos que nao sao do programa." -ForegroundColor Yellow }
            }
        }
        $codigoCoincideOuContido = $false
        $protegidosNoCodigo = @()
        foreach ($p in $pastasProtegidas) {
            if ((CaminhosIguais $p $codigo) -or (CaminhoDentroDe $codigo $p)) {
                $codigoCoincideOuContido = $true
            } elseif ((CaminhoDentroDe $p $codigo) -and (Test-Path -LiteralPath $p)) {
                $protegidosNoCodigo += $p
            }
        }
        if ($codigoCoincideOuContido) {
            Remover (Join-Path $codigo '.env')
        } elseif ($protegidosNoCodigo.Count -gt 0) {
            LimparCodigoPreservandoDados $codigo $codigo $protegidosNoCodigo
        } else {
            Remover $codigo
        }
    } else {
        # Mantem o .env (aponta para as pastas de dados) e todas as pastas de dados se estiverem dentro da instalacao.
        if (Test-Path -LiteralPath $codigo) {
            $codigoCoincideComDados = $false
            foreach ($p in $pastasProtegidas) {
                if ((CaminhosIguais $p $codigo) -or (CaminhoDentroDe $codigo $p)) {
                    $codigoCoincideComDados = $true
                    break
                }
            }
            if ($codigoCoincideComDados) {
                Write-Host "Pasta de dados coincide com ou contem $codigo; arquivos em codigo foram preservados." -ForegroundColor Yellow
            } else {
                LimparCodigoPreservandoDados $codigo $codigo $pastasProtegidas
            }
        }
        Write-Host "Dados mantidos em: $dados" -ForegroundColor Green
        if ($pastasExtras.Count -gt 0) {
            Write-Host "Outras pastas mantidas: $($pastasExtras -join ', ')" -ForegroundColor Green
        }
    }

    # Remove a pasta de instalacao se ficou vazia (nunca tenta remover raiz de unidade).
    if (-not (EhRaizDeUnidade $InstallDir)) {
        try { if (-not (Get-ChildItem -LiteralPath $InstallDir -Force)) { Remove-Item -LiteralPath $InstallDir -Force } } catch { Write-Verbose "Nao foi possivel remover pasta de instalacao vazia: $($_.Exception.Message)" }
    }

    Write-Host ''
    Write-Host 'DESINSTALACAO CONCLUIDA.' -ForegroundColor Green
    exit 0
}
catch {
    Write-Host "ERRO: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
