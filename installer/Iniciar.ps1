<#
  Helper PowerShell de inicializacao do Banido Studio AI (compativel com PowerShell 5.1).
  Chamado por Iniciar_Banido_Studio.bat e Banido_Studio.bat.
  Arquivo ASCII de proposito (PowerShell 5.1 le arquivos sem BOM como ANSI).
#>
param(
    [string]$AppDir = ''
)

function LerConfigEnv([string]$EnvPath) {
    $resultado = @{
        Host   = '127.0.0.1'
        Port   = 8765
        Values = @{}
    }
    if ([string]::IsNullOrWhiteSpace($EnvPath) -or -not (Test-Path -LiteralPath $EnvPath)) {
        return $resultado
    }

    $utf8 = New-Object System.Text.UTF8Encoding($false)
    $reader = New-Object System.IO.StreamReader($EnvPath, $utf8, $true)
    try {
        $primeiraLinha = $true
        while ($null -ne ($rawLine = $reader.ReadLine())) {
            if ($primeiraLinha) {
                $rawLine = $rawLine.TrimStart([char]0xFEFF)
                $primeiraLinha = $false
            }
            $line = $rawLine.Trim()
            if ([string]::IsNullOrWhiteSpace($line) -or $line.StartsWith('#')) {
                continue
            }
            if ($line -notmatch '^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$') {
                continue
            }

            $key = $Matches[1].Trim()
            $rawVal = $Matches[2].Trim()
            $val = ''
            if ($rawVal.StartsWith('"')) {
                if ($rawVal -match '^"([^"]*)"(?:\s*(?:#.*)?)?$') {
                    $val = $Matches[1].Trim()
                } else {
                    $val = $rawVal.Trim('"').Trim()
                }
            } elseif ($rawVal.StartsWith("'")) {
                if ($rawVal -match "^'([^']*)'(?:\s*(?:#.*)?)?$") {
                    $val = $Matches[1].Trim()
                } else {
                    $val = $rawVal.Trim("'").Trim()
                }
            } else {
                $hashIdx = $rawVal.IndexOf('#')
                if ($hashIdx -ge 0) {
                    $rawVal = $rawVal.Substring(0, $hashIdx)
                }
                $val = $rawVal.Trim()
            }

            $resultado.Values[$key] = $val
            if ($key -ieq 'BANIDO_HOST' -and -not [string]::IsNullOrWhiteSpace($val)) {
                $resultado.Host = $val
            } elseif ($key -ieq 'BANIDO_PORT' -and -not [string]::IsNullOrWhiteSpace($val)) {
                $parsedPort = 0
                if ([int]::TryParse($val, [ref]$parsedPort) -and $parsedPort -ge 1 -and $parsedPort -le 65535) {
                    $resultado.Port = $parsedPort
                }
            }
        }
    } finally {
        $reader.Dispose()
    }
    return $resultado
}

function EhAliasWindowsApps([string]$Caminho) {
    if ([string]::IsNullOrWhiteSpace($Caminho)) { return $false }
    $norm = $Caminho.Trim().Replace('/', '\')
    return ($norm -match '(?i)(?:^|\\)WindowsApps\\')
}

function TestarPythonDependencias([string]$PythonPath) {
    if ([string]::IsNullOrWhiteSpace($PythonPath)) { return $false }
    if (EhAliasWindowsApps $PythonPath) { return $false }
    if (-not (Test-Path -LiteralPath $PythonPath)) { return $false }
    try {
        $null = & $PythonPath -c 'import uvicorn, fastapi' 2>&1
        return ($LASTEXITCODE -eq 0)
    } catch {
        Write-Verbose $_.Exception.Message
        return $false
    }
}

function ResolverPython([string]$DirApp) {
    $candidatos = New-Object System.Collections.Generic.List[string]
    if (-not [string]::IsNullOrWhiteSpace($env:BANIDO_PYTHON)) {
        $candidatos.Add($env:BANIDO_PYTHON.Trim())
    }
    if (-not [string]::IsNullOrWhiteSpace($DirApp)) {
        $candidatos.Add((Join-Path $DirApp '.venv\Scripts\python.exe'))
        $candidatos.Add((Join-Path $DirApp 'venv\Scripts\python.exe'))
    }
    $cmds = @(Get-Command python -CommandType Application -All -ErrorAction SilentlyContinue)
    foreach ($cmd in $cmds) {
        if (-not [string]::IsNullOrWhiteSpace($cmd.Source)) {
            $candidatos.Add($cmd.Source)
        }
    }

    $vistos = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    foreach ($cand in $candidatos) {
        if ([string]::IsNullOrWhiteSpace($cand)) { continue }
        if (-not $vistos.Add($cand)) { continue }
        if (EhAliasWindowsApps $cand) { continue }
        if (Test-Path -LiteralPath $cand) {
            return $cand
        }
    }
    return $null
}

function ObterUrlsServidor([string]$BindHost, [int]$Port) {
    $h = if ([string]::IsNullOrWhiteSpace($BindHost)) { '127.0.0.1' } else { $BindHost.Trim() }
    $isWildcard = ($h -eq '0.0.0.0' -or $h -eq '::' -or $h -eq '[::]')
    $isIpv6Bare = ($h -match ':' -and -not ($h.StartsWith('[') -and $h.EndsWith(']')))

    $probeHost = if ($isWildcard) {
        '127.0.0.1'
    } elseif ($isIpv6Bare) {
        "[$h]"
    } else {
        $h
    }

    $openHost = if ($isWildcard -or $h -eq '127.0.0.1') {
        'localhost'
    } elseif ($isIpv6Bare) {
        "[$h]"
    } else {
        $h
    }

    $bindHostFmt = if ($isIpv6Bare) { "[$h]" } else { $h }

    return @{
        ProbeHost = $probeHost
        OpenHost  = $openHost
        ProbeUrl  = "http://${probeHost}:${Port}/api/status"
        OpenUrl   = "http://${openHost}:${Port}"
        BindUrl   = "http://${bindHostFmt}:${Port}"
    }
}

function EncerrarServidorNaPorta([int]$Port) {
    $pids = @(
        Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
            Select-Object -ExpandProperty OwningProcess -Unique
    )
    foreach ($p in $pids) {
        if (-not $p -or $p -le 0) { continue }
        $proc = Get-Process -Id $p -ErrorAction SilentlyContinue
        if ($null -ne $proc -and $proc.ProcessName -in @('python', 'pythonw', 'uvicorn')) {
            Write-Host ('Encerrando instancia anterior do servidor Python na porta {0} (PID {1})...' -f $Port, $p)
            try {
                & taskkill /F /T /PID $p 2>&1 | Out-Null
            } catch {
                Write-Verbose $_.Exception.Message
            }
            if ($null -ne (Get-Process -Id $p -ErrorAction SilentlyContinue)) {
                Stop-Process -Id $p -Force -ErrorAction SilentlyContinue
            }
        } else {
            Write-Host ('[AVISO] A porta {0} esta em uso por outro processo (PID {1}). Altere BANIDO_PORT no .env se necessario.' -f $Port, $p)
        }
    }
}

function AguardarSeInterativo {
    try {
        if (-not [Console]::IsInputRedirected) {
            Write-Host 'Pressione Enter para sair...'
            $null = Read-Host
        }
    } catch {
        Write-Verbose $_.Exception.Message
    }
}

function ResolverPastaLogs([string]$DirApp, [hashtable]$Values) {
    $base = if (-not [string]::IsNullOrWhiteSpace($env:BANIDO_BASE_DIR)) {
        $env:BANIDO_BASE_DIR.Trim()
    } else {
        [string]$Values['BANIDO_BASE_DIR']
    }
    if ([string]::IsNullOrWhiteSpace($base)) {
        $base = Join-Path $DirApp 'data'
    } elseif (-not [System.IO.Path]::IsPathRooted($base)) {
        $base = Join-Path $DirApp $base
    }
    return (Join-Path $base 'database\logs')
}

# Codigo de saida 5: requirements.txt mudou. O pip roda aqui, com o servidor ja fechado.
function AtualizarDependencias([string]$PythonPath, [string]$PastaLogs) {
    if (-not (Test-Path -LiteralPath $PastaLogs)) {
        New-Item -ItemType Directory -Force -Path $PastaLogs | Out-Null
    }
    $pipLog = Join-Path $PastaLogs 'pip_update.log'
    $travas = Join-Path $PastaLogs 'pending_torch_constraints.txt'
    $argsPip = @('-m', 'pip', 'install')
    if (Test-Path -LiteralPath $travas) {
        $argsPip += @('-c', $travas)
    }
    $argsPip += @('-r', 'requirements.txt')
    & $PythonPath @argsPip 2>&1 | Out-File -FilePath $pipLog -Encoding utf8
    $codigoPip = $LASTEXITCODE
    Remove-Item -LiteralPath $travas -Force -ErrorAction SilentlyContinue
    if ($codigoPip -ne 0) {
        Write-Host ''
        Write-Host "[ERRO] Falha ao atualizar as dependencias do Python (codigo $codigoPip)."
        Write-Host "Veja o log completo em: $pipLog"
        Write-Host ''
        Write-Host 'Para recuperar manualmente, abra o terminal nesta pasta e execute:'
        Write-Host "  `"$PythonPath`" -m pip install -r requirements.txt"
        Write-Host ''
    } else {
        Write-Host "[ATUALIZACAO] Dependencias atualizadas com sucesso. Log salvo em: $pipLog"
    }
    return $codigoPip
}

function ExecutarLauncher([string]$DirApp) {
    $env:PYTHONUTF8 = '1'
    $env:PYTHONPATH = $DirApp
    Set-Location -LiteralPath $DirApp

    $envPath = Join-Path $DirApp '.env'
    $cfg = LerConfigEnv $envPath

    $serverHost = if (-not [string]::IsNullOrWhiteSpace($env:BANIDO_HOST)) { $env:BANIDO_HOST.Trim() } else { [string]$cfg.Host }
    $serverPort = [int]$cfg.Port
    if (-not [string]::IsNullOrWhiteSpace($env:BANIDO_PORT)) {
        $envPortNum = 0
        if ([int]::TryParse($env:BANIDO_PORT.Trim(), [ref]$envPortNum) -and $envPortNum -ge 1 -and $envPortNum -le 65535) {
            $serverPort = $envPortNum
        }
    }

    $pythonExe = ResolverPython $DirApp
    $needsInstall = ($null -eq $pythonExe) -or (-not (TestarPythonDependencias $pythonExe))

    $installerBat = Join-Path $DirApp 'Instalar_Banido_Studio.bat'
    if ($needsInstall -and [string]::IsNullOrWhiteSpace($env:BANIDO_NO_AUTOINSTALL) -and (Test-Path -LiteralPath $installerBat)) {
        Write-Host ''
        Write-Host 'Este programa ainda nao foi instalado neste computador.'
        Write-Host 'Vou abrir o instalador agora. Ele faz tudo sozinho.'
        Write-Host ''
        $env:BANIDO_CHAMADO_PELO_INICIAR = '1'
        & $installerBat
        if ($LASTEXITCODE -ne 0) {
            return 1
        }
        $lancador = Join-Path $env:LOCALAPPDATA 'BanidoStudio\Banido_Studio.bat'
        $ultimoArq = Join-Path $env:TEMP 'banido_ultima_instalacao.txt'
        if (Test-Path -LiteralPath $ultimoArq) {
            $lido = (Get-Content -LiteralPath $ultimoArq -Encoding UTF8 -ErrorAction SilentlyContinue | Select-Object -First 1)
            if (-not [string]::IsNullOrWhiteSpace($lido)) {
                $lancador = $lido.Trim()
            }
        }
        if (Test-Path -LiteralPath $lancador) {
            $env:BANIDO_NO_AUTOINSTALL = '1'
            & $lancador
            return $LASTEXITCODE
        }
        return 0
    }

    if ($null -eq $pythonExe) {
        Write-Host '[ERRO] Python nao encontrado. Crie uma venv e instale as dependencias:'
        Write-Host '  python -m venv .venv'
        Write-Host '  .venv\Scripts\activate'
        Write-Host '  pip install -r requirements.txt'
        AguardarSeInterativo
        return 1
    }

    if ($needsInstall) {
        Write-Host "[ERRO] Dependencias Python (uvicorn/fastapi) nao encontradas em: $pythonExe"
        AguardarSeInterativo
        return 1
    }

    $urls = ObterUrlsServidor $serverHost $serverPort

    Write-Host '======================================================='
    Write-Host '          INICIANDO BANIDO STUDIO AI'
    Write-Host '======================================================='
    Write-Host "Diretorio: $DirApp"
    Write-Host "Python:    $pythonExe"
    Write-Host "Endereco:  $($urls.BindUrl)"
    Write-Host ''
    Write-Host "[1/2] Verificando porta $serverPort e agendando abertura do navegador..."

    EncerrarServidorNaPorta $serverPort

    $probeEsc = $urls.ProbeUrl.Replace("'", "''")
    $openEsc = $urls.OpenUrl.Replace("'", "''")
    $pollCmd = "for(`$i=0;`$i -lt 25;`$i++){ Start-Sleep -Milliseconds 500; `$ok=`$false; try { `$r = Invoke-WebRequest -Uri '$probeEsc' -UseBasicParsing -TimeoutSec 1; if(`$r.StatusCode -eq 200){ `$ok=`$true } } catch { if(`$_.Exception.Response -and `$_.Exception.Response.StatusCode.value__ -in 401,403){ `$ok=`$true } }; if(`$ok){ Start-Process '$openEsc'; break } }"
    try {
        Start-Process -FilePath 'powershell.exe' -WindowStyle Hidden -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', $pollCmd) | Out-Null
    } catch {
        Write-Verbose $_.Exception.Message
    }

    Write-Host "[2/2] Servidor ativo em: $($urls.OpenUrl)"
    Write-Host ''
    Write-Host '(Mantenha esta janela minimizada enquanto usa o sistema)'
    Write-Host '======================================================='
    Write-Host ''

    # Codigo de saida 3 = o painel pediu reinicio (ex.: apos atualizar pelo GitHub).
    # Codigo de saida 4 = o instalador silencioso vai atualizar e reabrir o programa; fechar sem pausa.
    # Codigo de saida 5 = requirements.txt mudou; instalar dependencias com o servidor fechado e reiniciar.
    $env:BANIDO_LAUNCHER = '2'
    while ($true) {
        & $pythonExe -m uvicorn app.main:app --host $serverHost --port $serverPort
        $exitCode = $LASTEXITCODE
        if ($exitCode -eq 4) {
            Write-Host ''
            Write-Host '[ATUALIZACAO] Encerrando servidor para concluir a atualizacao...'
            return 0
        }
        if ($exitCode -eq 5) {
            Write-Host ''
            Write-Host '[ATUALIZACAO] Atualizando dependencias do Python com o servidor encerrado...'
            $codigoPip = AtualizarDependencias $pythonExe (ResolverPastaLogs $DirApp $cfg.Values)
            if ($codigoPip -ne 0) {
                AguardarSeInterativo
                return $codigoPip
            }
            $exitCode = 3
        }
        if ($exitCode -ne 3) {
            Write-Host ''
            Write-Host 'Servidor encerrado.'
            AguardarSeInterativo
            return $exitCode
        }
        Write-Host ''
        Write-Host '[ATUALIZACAO] Reiniciando o Banido Studio com a nova versao...'
        Write-Host ''
    }
}

if ($MyInvocation.InvocationName -ne '.') {
    $dirEfetivo = if (-not [string]::IsNullOrWhiteSpace($AppDir)) {
        $AppDir
    } else {
        Split-Path -Parent $PSScriptRoot
    }
    $codigoFinal = ExecutarLauncher $dirEfetivo
    exit $codigoFinal
}
