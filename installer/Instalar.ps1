<#
  Banido Studio AI - instalador para Windows.

  O que faz (o programa fica em uma unica pasta, sem mexer no resto do computador):
    0. pergunta ONDE instalar o programa (lista de discos com espaco livre; Enter = recomendado)
    1. copia o programa para <InstallDir>\codigo
    2. pergunta onde guardar os DADOS (gravacoes, cortes, modelos), com lista numerada e janela de escolha
    3. baixa um Python portatil (runtime\) e instala as dependencias (PyTorch com CUDA, se houver placa NVIDIA)
    4. baixa FFmpeg e MKVToolNix portateis (tools\)
    5. cria o .env, o arquivo Banido_Studio.bat e um atalho na Area de Trabalho

  Pode ser executado de novo a qualquer momento: ele atualiza o codigo e completa o que faltar,
  sem apagar a pasta de dados (gravacoes, banco de dados, cortes, vozes).

  Obs.: este arquivo usa apenas caracteres ASCII de proposito (o PowerShell 5.1 le arquivos sem BOM como ANSI).
#>
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'BanidoStudio'),
    [string]$FonteDir = (Split-Path -Parent $PSScriptRoot),
    [string]$DadosDir = '',
    [switch]$SemAtalho,
    [switch]$ForcarCpu,
    [switch]$Atualizacao,
    [switch]$IgnorarEspacoPrograma,
    [switch]$IgnorarEspacoDados,
    [int]$ServidorPid = 0
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$PythonVersion   = '3.11.9'
$PythonZipUrl    = "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip"
$PythonZipSha256 = '009d6bf7e3b2ddca3d784fa09f90fe54336d5b60f0e0f305c37f400bf83cfd3b'
$GetPipCommit    = '9edf34e63c97ae4e17aa160eee12e31269daa4b4'
$GetPipUrl       = "https://raw.githubusercontent.com/pypa/get-pip/$GetPipCommit/public/get-pip.py"
$GetPipSha256    = '5e94c07a6edd97b0253953e677990add4f01a9ae5a56ee3ff00fbfa17156985f'
$TorchIndexUrl   = 'https://download.pytorch.org/whl/cu121'
$FfmpegAsset     = 'ffmpeg-master-latest-win64-gpl.zip'
$FfmpegUrl       = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/$FfmpegAsset"
$FfmpegSumsUrl   = 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/checksums.sha256'
$SevenZipVersion = '26.06'
$SevenZipUrl     = "https://github.com/ip7z/7zip/releases/download/$SevenZipVersion/7zr.exe"
$SevenZipSha256  = 'e80db2dad715a6c5adabe292d31ed54e11f4e9b99ca349827b50573b175891bc'
$MkvListUrl      = 'https://mkvtoolnix.download/windows/releases/'
$MkvFallback     = '86.0'

# Espacos minimos recomendados (em GB)
$GbPrograma = 10   # Python + PyTorch/CUDA + FFmpeg + MKVToolNix + downloads temporarios
$GbDados    = 15   # modelos (Whisper ~3 GB, SpeechBrain etc.) + folga para gravacoes e cortes

# Pasta padrao (a mesma do instalador .exe). A pergunta de local so aparece quando nao se passa -InstallDir.
$InstalacaoPadrao    = Join-Path $env:LOCALAPPDATA 'BanidoStudio'
$InstallDirExplicito = $PSBoundParameters.ContainsKey('InstallDir')

function DefinirCaminhos([string]$dir) {
    $script:InstallDir      = $dir
    $script:CodigoDir       = Join-Path $dir 'codigo'
    $script:BackupCodigoDir = Join-Path $dir 'codigo.bak'
    $script:RuntimeDir      = Join-Path $dir 'runtime'
    $script:ToolsDir        = Join-Path $dir 'tools'
    $script:CacheDir        = Join-Path $dir 'cache'
    $script:PythonExe       = Join-Path $script:RuntimeDir 'python.exe'
}
$script:BackupCodigoCriado = $false
DefinirCaminhos $InstallDir

function Etapa([string]$n, [string]$texto) { Write-Host ""; Write-Host "[$n] $texto" -ForegroundColor Cyan }

function Baixar([string]$url, [string]$destino) {
    for ($i = 1; $i -le 3; $i++) {
        try {
            Write-Host "    baixando $url"
            Invoke-WebRequest -Uri $url -OutFile $destino -UseBasicParsing
            return
        } catch {
            Write-Host "    tentativa $i falhou: $($_.Exception.Message)" -ForegroundColor Yellow
            if ($i -eq 3) { throw }
            Start-Sleep -Seconds (3 * $i)
        }
    }
}

function VerificarSha256([string]$arquivo, [string]$esperado, [string]$nome) {
    if ([string]::IsNullOrWhiteSpace($esperado)) {
        Remove-Item -LiteralPath $arquivo -Force -ErrorAction SilentlyContinue
        throw "Hash SHA-256 esperado ausente para $nome. Instalacao cancelada por seguranca."
    }
    $esperadoNorm = $esperado.Trim().ToLowerInvariant()
    if ($esperadoNorm -notmatch '^[0-9a-f]{64}$') {
        Remove-Item -LiteralPath $arquivo -Force -ErrorAction SilentlyContinue
        throw "Hash SHA-256 esperado invalido para $nome. Instalacao cancelada por seguranca."
    }
    $atual = (Get-FileHash -Path $arquivo -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($atual -ne $esperadoNorm) {
        Remove-Item -LiteralPath $arquivo -Force -ErrorAction SilentlyContinue
        throw "Falha de integridade (SHA-256) em $nome. Esperado: $esperadoNorm | Obtido: $atual"
    }
    Write-Host "    integridade SHA-256 verificada ($nome)." -ForegroundColor Green
}

function ObterHashDeManifesto([string]$manifestoUrl, [string]$nomeArquivo) {
    try {
        $conteudo = (Invoke-WebRequest -Uri $manifestoUrl -UseBasicParsing).Content
    } catch {
        throw "Nao foi possivel consultar o manifesto SHA-256 em $manifestoUrl : $($_.Exception.Message)"
    }
    foreach ($linha in ($conteudo -split "`r?`n")) {
        if ($linha -match '^\s*([0-9a-fA-F]{64})\s+\*?(.+?)\s*$') {
            $hash = $Matches[1].ToLowerInvariant()
            $alvo = ($Matches[2].Trim() -split '[\\/]')[-1]
            if ($alvo -ieq $nomeArquivo) { return $hash }
        }
    }
    throw "Hash SHA-256 de '$nomeArquivo' nao encontrado no manifesto $manifestoUrl."
}

function ExecutarPython([string[]]$argumentos) {
    & $PythonExe @argumentos
    if ($LASTEXITCODE -ne 0) { throw "Falha ao executar: python $($argumentos -join ' ')" }
}

# No PowerShell 5.1, redirecionar o erro de um programa externo (2>$null) com
# $ErrorActionPreference='Stop' vira uma excecao fatal. Estas funcoes rodam o programa
# com 'Continue', juntam a saida e devolvem o codigo de saida em $script:CodigoSaida.
$script:CodigoSaida = 0
function ExecutarQuieto([string]$exe, [string[]]$argumentos) {
    $antes = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $saida = & $exe @argumentos 2>&1 | Out-String
        $script:CodigoSaida = $LASTEXITCODE
    } catch {
        $saida = ''
        $script:CodigoSaida = 1
    } finally {
        $ErrorActionPreference = $antes
    }
    return $saida.Trim()
}

# Pergunta ao usuario; sem console interativo devolve o padrao.
function Perguntar([string]$texto, [string]$padrao) {
    try {
        $r = Read-Host $texto
        if ([string]::IsNullOrWhiteSpace($r)) { return $padrao }
        return $r.Trim().Trim('"')
    } catch { return $padrao }
}

function EncontrarNvidiaSmi {
    $cmd = Get-Command nvidia-smi -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) {
        if (-not [string]::IsNullOrWhiteSpace($cmd.Source)) { return $cmd.Source }
        if (-not [string]::IsNullOrWhiteSpace($cmd.Path)) { return $cmd.Path }
        return 'nvidia-smi'
    }

    $candidatos = New-Object System.Collections.Generic.List[string]
    foreach ($varEnv in @('SystemRoot', 'WINDIR')) {
        $sysroot = [Environment]::GetEnvironmentVariable($varEnv)
        if (-not [string]::IsNullOrWhiteSpace($sysroot)) {
            $candidatos.Add((Join-Path $sysroot 'System32\nvidia-smi.exe'))
        }
    }
    foreach ($varEnv in @('ProgramW6432', 'ProgramFiles', 'ProgramFiles(x86)')) {
        $base = [Environment]::GetEnvironmentVariable($varEnv)
        if (-not [string]::IsNullOrWhiteSpace($base)) {
            $candidatos.Add((Join-Path $base 'NVIDIA Corporation\NVSMI\nvidia-smi.exe'))
        }
    }
    $candidatos.Add('C:\Windows\System32\nvidia-smi.exe')
    $candidatos.Add('C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe')

    $vistos = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    foreach ($cand in $candidatos) {
        if ($vistos.Add($cand) -and (Test-Path -LiteralPath $cand)) {
            return $cand
        }
    }
    return $null
}

function ErroCargaRuntimeCpp([string]$saida) {
    if ([string]::IsNullOrWhiteSpace($saida)) { return $false }
    return ($saida -match 'WinError 126|msvcp140\.dll|vcruntime140\.dll')
}

function TentarInstalarVcRedist {
    $winget = Get-Command winget -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $winget) {
        Write-Host '    winget nao encontrado. Instale manualmente o Microsoft Visual C++ Redistributable 2015-2022 (x64):' -ForegroundColor Yellow
        Write-Host '    https://aka.ms/vs/17/release/vc_redist.x64.exe' -ForegroundColor Yellow
        return $false
    }
    $r = Perguntar 'Instalar Microsoft Visual C++ Redistributable x64 automaticamente via winget? (S/N) [S]' 'S'
    if ($r -notmatch '^[sSyY]') { return $false }

    $wingetExe = if (-not [string]::IsNullOrWhiteSpace($winget.Source)) { $winget.Source } else { 'winget' }
    Write-Host '    instalando Microsoft Visual C++ Redistributable x64 via winget...'
    $saidaWinget = ExecutarQuieto $wingetExe @(
        'install',
        '--id', 'Microsoft.VCRedist.2015+.x64',
        '--exact',
        '--accept-package-agreements',
        '--accept-source-agreements',
        '--silent'
    )
    if ($script:CodigoSaida -ne 0 -and -not [string]::IsNullOrWhiteSpace($saidaWinget)) {
        Write-Host "    aviso ao rodar winget (codigo $($script:CodigoSaida)): $saidaWinget" -ForegroundColor Yellow
    }
    return $true
}

function ExecutarImportTorch([string]$codigoPython) {
    $saida = ExecutarQuieto $PythonExe @('-c', $codigoPython)
    if ($script:CodigoSaida -ne 0 -and (ErroCargaRuntimeCpp $saida)) {
        Write-Host '    Falha ao importar PyTorch por falta de DLL do Visual C++ Redistributable x64.' -ForegroundColor Yellow
        if (TentarInstalarVcRedist) {
            $saida = ExecutarQuieto $PythonExe @('-c', $codigoPython)
        }
    }
    return $saida
}

function DiscosFixos {
    @(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' -ErrorAction SilentlyContinue | Where-Object { $null -ne $_.FreeSpace })
}

function GbLivresDe([string]$caminho) {
    try {
        $letra = ([IO.Path]::GetPathRoot((Resolve-Path -LiteralPath $caminho -ErrorAction Stop).Path)).TrimEnd('\')
    } catch {
        $letra = ([IO.Path]::GetPathRoot($caminho)).TrimEnd('\')
    }
    $d = DiscosFixos | Where-Object { $_.DeviceID -ieq $letra } | Select-Object -First 1
    if ($d) { return [math]::Round($d.FreeSpace / 1GB, 1) }
    return $null
}

function PastaDadosParaDisco([string]$deviceId) {
    if ($deviceId -ieq $env:SystemDrive) {
        return (Join-Path $InstalacaoPadrao 'data')
    }
    return (Join-Path ($deviceId + '\') 'BanidoStudio\data')
}

# Escolha da pasta de dados sem precisar digitar caminho:
#   numero da lista (Enter = 1, o disco com mais espaco), letra do disco (ex.: E), P = janela de pastas,
#   ou, se preferir, um caminho completo.
function EscolherPastaDados($discos) {
    for ($tentativa = 1; $tentativa -le 3; $tentativa++) {
        Write-Host ''
        $i = 0
        foreach ($d in $discos) {
            $i++
            $marca = ''
            if ($i -eq 1) { $marca = '   <- recomendado (mais espaco livre)' }
            $pastaSug = PastaDadosParaDisco $d.DeviceID
            Write-Host ('    [{0}] Disco {1} ({2})   {3,7:N1} GB livres{4}' -f $i, $d.DeviceID, $pastaSug, ($d.FreeSpace / 1GB), $marca)
        }
        Write-Host '    [P] Escolher outra pasta (abre uma janela)'
        $r = Perguntar 'Digite o numero e aperte Enter (apenas Enter = opcao 1)' '1'

        if ($r -match '^\d+$' -and [int]$r -ge 1 -and [int]$r -le $discos.Count) {
            return (PastaDadosParaDisco $discos[[int]$r - 1].DeviceID)
        }
        if ($r -match '^[pP]$') {
            try {
                Add-Type -AssemblyName System.Windows.Forms
                $dlg = New-Object System.Windows.Forms.FolderBrowserDialog
                $dlg.Description = 'Escolha a pasta onde ficarao gravacoes, cortes e modelos de IA'
                $dlg.ShowNewFolderButton = $true
                if ($dlg.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {
                    $p = $dlg.SelectedPath
                    if ($p.TrimEnd('\') -match '^[A-Za-z]:$') { $p = PastaDadosParaDisco ($p.TrimEnd('\')) }
                    return $p
                }
            } catch { Write-Host '    Nao consegui abrir a janela de pastas.' -ForegroundColor Yellow }
            continue
        }
        if ($r -match '^[A-Za-z]:?\\?$') {
            $letra = $r.Substring(0, 1).ToUpper()
            return (PastaDadosParaDisco ($letra + ':'))
        }
        if ([IO.Path]::IsPathRooted($r)) { return $r }
        Write-Host "    Nao entendi '$r'. Digite o NUMERO da lista (por exemplo: 1)." -ForegroundColor Yellow
    }
    if ($discos.Count -gt 0) { return (PastaDadosParaDisco $discos[0].DeviceID) }
    return (Join-Path $CodigoDir 'data')
}

# Escolha da pasta do PROGRAMA sem precisar digitar caminho:
#   numero da lista (Enter = recomendado), P = janela de pastas, ou um caminho completo.
# Recomendado: se ja existe uma instalacao numa das opcoes, ela (sera atualizada); senao o disco com mais espaco.
function EscolherPastaPrograma($discos) {
    $opcoes = New-Object System.Collections.Generic.List[object]
    foreach ($d in $discos) {
        $letra = $d.DeviceID
        if ($letra -ieq $env:SystemDrive) { $pasta = $InstalacaoPadrao } else { $pasta = Join-Path ($letra + '\') 'BanidoStudio' }
        $opcoes.Add(@{ Disco = $letra; Pasta = $pasta; Livre = ($d.FreeSpace / 1GB); Existe = (Test-Path (Join-Path $pasta 'codigo\app\main.py')) })
    }
    if ($opcoes.Count -eq 0) { return $InstalacaoPadrao }

    $padrao = 1
    for ($k = 0; $k -lt $opcoes.Count; $k++) { if ($opcoes[$k].Existe) { $padrao = $k + 1; break } }

    for ($tentativa = 1; $tentativa -le 3; $tentativa++) {
        Write-Host ''
        Write-Host "Onde instalar o PROGRAMA (Python, IA, FFmpeg)? Ocupa cerca de $GbPrograma GB." -ForegroundColor Cyan
        $i = 0
        foreach ($o in $opcoes) {
            $i++
            $nota = ''
            if ($o.Existe) { $nota = '   <- ja instalado aqui (sera atualizado)' }
            elseif ($i -eq $padrao) { $nota = '   <- recomendado (mais espaco livre)' }
            if ($o.Livre -lt $GbPrograma) { $nota = $nota + '   (pouco espaco)' }
            Write-Host ('    [{0}] {1}   ({2} - {3:N1} GB livres){4}' -f $i, $o.Pasta, $o.Disco, $o.Livre, $nota)
        }
        Write-Host '    [P] Escolher outra pasta (abre uma janela)'
        $r = Perguntar ("Digite o numero e aperte Enter (apenas Enter = opcao $padrao)") ([string]$padrao)

        if ($r -match '^\d+$' -and [int]$r -ge 1 -and [int]$r -le $opcoes.Count) {
            $escolhida = $opcoes[[int]$r - 1]
            return $escolhida.Pasta
        }
        if ($r -match '^[pP]$') {
            try {
                Add-Type -AssemblyName System.Windows.Forms
                $dlg = New-Object System.Windows.Forms.FolderBrowserDialog
                $dlg.Description = 'Escolha a pasta onde o programa sera instalado'
                $dlg.ShowNewFolderButton = $true
                if ($dlg.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {
                    $p = $dlg.SelectedPath
                    if ($p.TrimEnd('\') -match '^[A-Za-z]:$') { $p = Join-Path $p 'BanidoStudio' }
                    return $p
                }
            } catch { Write-Host '    Nao consegui abrir a janela de pastas.' -ForegroundColor Yellow }
            continue
        }
        if ([IO.Path]::IsPathRooted($r)) { return $r }
        Write-Host "    Nao entendi '$r'. Digite o NUMERO da lista (por exemplo: 1)." -ForegroundColor Yellow
    }
    return $opcoes[$padrao - 1].Pasta
}

# A pasta do programa nao pode ser a pasta do ZIP (fonte) nem ficar dentro dela: a copia seria pulada e nada seria instalado.
# Pasta PAI da fonte e permitida (e o caso do instalador .exe, que descompacta em {app}\fonte).
function ProblemaPastaPrograma([string]$dir) {
    if ([string]::IsNullOrWhiteSpace($dir)) {
        return 'Pasta do programa vazia. Escolha uma subpasta como E:\BanidoStudio.'
    }
    $limpo = $dir.Trim().Replace('/', '\')
    if ($limpo.TrimEnd('\') -match '^[A-Za-z]:$') {
        return "Nao e permitido instalar o programa na raiz do disco ($limpo). Escolha uma subpasta como $($limpo.TrimEnd('\'))\BanidoStudio."
    }
    try {
        $full = [IO.Path]::GetFullPath($limpo)
        $a = $full.TrimEnd('\')
        $raiz = ([IO.Path]::GetPathRoot($full)).TrimEnd('\')
        $f = [IO.Path]::GetFullPath($FonteDir).TrimEnd('\')
    } catch { return "Caminho invalido: $dir" }
    if ([string]::IsNullOrWhiteSpace($a) -or ($a -ieq $raiz) -or ($a -match '^[A-Za-z]:$')) {
        return "Nao e permitido instalar o programa na raiz do disco ($dir). Escolha uma subpasta como E:\BanidoStudio."
    }
    if (($a -ieq $f) -or ($a.StartsWith($f + '\', [StringComparison]::OrdinalIgnoreCase))) {
        return "Esta pasta ($a) e a pasta do ZIP baixado. Escolha outro disco ou pasta para instalar o programa."
    }
    return $null
}

function EncerrarPythonDaInstalacao {
    if ($ServidorPid -gt 0) {
        $srv = Get-Process -Id $ServidorPid -ErrorAction SilentlyContinue
        if ($null -ne $srv) {
            Write-Host "    aguardando o servidor anterior (PID $ServidorPid) encerrar sozinho (ate 15s)..."
            $crono = [Diagnostics.Stopwatch]::StartNew()
            while ($crono.Elapsed.TotalSeconds -lt 15) {
                $srv = Get-Process -Id $ServidorPid -ErrorAction SilentlyContinue
                if ($null -eq $srv) { break }
                Start-Sleep -Milliseconds 300
            }
            $crono.Stop()
        }
    }

    if (-not (Test-Path $RuntimeDir)) { return }
    try {
        $runtimeNorm = [IO.Path]::GetFullPath($RuntimeDir).TrimEnd('\') + '\'
    } catch { return }

    $procs = @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue)
    $pidsEncerrados = New-Object System.Collections.Generic.List[int]
    foreach ($p in $procs) {
        if ([string]::IsNullOrWhiteSpace($p.ExecutablePath)) { continue }
        try {
            $exePath = [IO.Path]::GetFullPath($p.ExecutablePath)
        } catch { continue }
        if ($exePath.StartsWith($runtimeNorm, [StringComparison]::OrdinalIgnoreCase)) {
            Write-Host "    encerrando arvore de processos python.exe ativo em $exePath (PID $($p.ProcessId))..."
            try {
                $null = ExecutarQuieto 'taskkill' @('/F', '/T', '/PID', [string]$p.ProcessId)
                if ($null -ne (Get-Process -Id $p.ProcessId -ErrorAction SilentlyContinue)) {
                    Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
                }
                $pidsEncerrados.Add([int]$p.ProcessId)
            } catch {
                Write-Verbose "Nao foi possivel encerrar PID $($p.ProcessId): $($_.Exception.Message)"
            }
        }
    }

    if ($pidsEncerrados.Count -gt 0) {
        for ($i = 0; $i -lt 10; $i++) {
            $ativos = @(Get-Process -Id $pidsEncerrados -ErrorAction SilentlyContinue)
            if ($ativos.Count -eq 0) { break }
            Start-Sleep -Milliseconds 300
        }
    }
}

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

function ResolverCaminhoEnv([string]$valorEnv, [string]$dirBase) {
    if ([string]::IsNullOrWhiteSpace($valorEnv)) { return $null }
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
    return NormalizarCaminho (Join-Path $dirBase $bruto)
}

# Guarda obrigatoria antes de robocopy /MIR: impede apagar raiz de disco, $InstallDir ou pasta de dados do usuario.
function ValidarDestinoEspelho([string]$destino) {
    if ([string]::IsNullOrWhiteSpace($destino)) {
        throw 'Destino do espelho vazio. Operacao robocopy /MIR cancelada por seguranca.'
    }
    $destNorm = NormalizarCaminho $destino
    $rootNorm = [IO.Path]::GetPathRoot($destNorm)
    $installNorm = NormalizarCaminho $InstallDir
    if ([string]::IsNullOrWhiteSpace($destNorm) -or ($rootNorm -and $destNorm.Equals($rootNorm, [StringComparison]::OrdinalIgnoreCase)) -or ($destNorm -match '^[A-Za-z]:\\?$')) {
        throw "Destino do espelho ($destNorm) aponta para raiz de disco. Operacao robocopy /MIR cancelada por seguranca."
    }
    if ($destNorm.Equals($installNorm, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Destino do espelho ($destNorm) coincide com a pasta de instalacao. Operacao robocopy /MIR cancelada por seguranca."
    }
    $candidatosDados = @()
    if (-not [string]::IsNullOrWhiteSpace($DadosDir)) { $candidatosDados += $DadosDir }
    $envDestino = Join-Path $destino '.env'
    foreach ($chaveDados in @('BANIDO_BASE_DIR', 'BANIDO_OBS_DIR', 'BANIDO_CLIPS_DIR', 'BANIDO_VOICE_BANK_DIR', 'BANIDO_MODELS_DIR')) {
        $valorEnv = LerEnv $envDestino $chaveDados
        if (-not [string]::IsNullOrWhiteSpace($valorEnv)) { $candidatosDados += $valorEnv }
    }
    $dataPadrao = NormalizarCaminho (Join-Path $destNorm 'data')
    $prefixoDest = if ($destNorm.EndsWith('\')) { $destNorm } else { $destNorm + '\' }
    $prefixoDataPadrao = $dataPadrao + '\'
    $extrasXd = @()
    foreach ($cand in $candidatosDados) {
        if ([string]::IsNullOrWhiteSpace($cand)) { continue }
        try {
            $dadosNorm = ResolverCaminhoEnv $cand $destNorm
        } catch { continue }
        if ([string]::IsNullOrWhiteSpace($dadosNorm)) { continue }
        if ($destNorm.Equals($dadosNorm, [StringComparison]::OrdinalIgnoreCase)) {
            throw "Destino do espelho ($destNorm) coincide com a pasta de dados do usuario ($dadosNorm). Operacao robocopy /MIR cancelada por seguranca."
        }
        if ($dadosNorm.StartsWith($prefixoDest, [StringComparison]::OrdinalIgnoreCase) -and
            (-not $dadosNorm.Equals($dataPadrao, [StringComparison]::OrdinalIgnoreCase)) -and
            (-not $dadosNorm.StartsWith($prefixoDataPadrao, [StringComparison]::OrdinalIgnoreCase)) -and
            ($extrasXd -notcontains $dadosNorm)) {
            $extrasXd += $dadosNorm
        }
    }
    return $extrasXd
}

function LerEnv([string]$arq, [string]$chave) {
    if (-not (Test-Path -LiteralPath $arq)) { return $null }
    $chaveEsc = [regex]::Escape($chave)
    foreach ($l in (Get-Content -LiteralPath $arq -Encoding UTF8)) {
        if ($l -match "^\s*(?:export\s+)?$chaveEsc\s*=\s*(.*)$") { return $Matches[1].Trim().Trim('"').Trim("'") }
    }
    return $null
}

# valor $null = comenta a linha (a pasta passa a ser derivada de BANIDO_BASE_DIR).
function GravarEnv([string]$arq, [string]$chave, [string]$valor) {
    $linhas = @()
    if (Test-Path -LiteralPath $arq) { $linhas = @(Get-Content -LiteralPath $arq -Encoding UTF8) }
    $achou = $false
    $chaveEsc = [regex]::Escape($chave)
    $novas = New-Object System.Collections.Generic.List[string]
    foreach ($l in $linhas) {
        if ($l -match "^\s*(?:export\s+)?$chaveEsc\s*=") {
            $achou = $true
            if ($null -ne $valor) { $novas.Add("$chave=`"$valor`"") } else { $novas.Add("# $l") }
        } else { $novas.Add($l) }
    }
    if (-not $achou -and $null -ne $valor) { $novas.Add("$chave=`"$valor`"") }
    [System.IO.File]::WriteAllLines($arq, $novas, (New-Object System.Text.UTF8Encoding($false)))
}

function RestaurarBackupCodigo {
    if (-not $script:BackupCodigoCriado) { return }
    if (-not (Test-Path -LiteralPath $script:BackupCodigoDir)) { return }
    Write-Host "    restaurando versao anterior do codigo a partir de $($script:BackupCodigoDir)..." -ForegroundColor Yellow
    try {
        EncerrarPythonDaInstalacao
        $xdExtrasDados = @(ValidarDestinoEspelho $CodigoDir)
        & robocopy $script:BackupCodigoDir $CodigoDir /MIR /R:3 /W:2 /NFL /NDL /NJH /NJS /NP /XD .git .github .venv venv data __pycache__ .pytest_cache .mypy_cache .ruff_cache .hypothesis $xdExtrasDados /XF .env | Out-Null
        if ($LASTEXITCODE -ge 8) {
            Write-Host "    aviso: falha ao restaurar backup de codigo (robocopy codigo $LASTEXITCODE)." -ForegroundColor Yellow
        } else {
            $global:LASTEXITCODE = 0
            Remove-Item -LiteralPath $script:BackupCodigoDir -Recurse -Force -ErrorAction SilentlyContinue
            $script:BackupCodigoCriado = $false
            Write-Host '    versao anterior do codigo restaurada com sucesso.' -ForegroundColor Green
        }
    } catch {
        Write-Host "    aviso: erro ao restaurar backup de codigo: $($_.Exception.Message)" -ForegroundColor Yellow
    }
}

try {
    if (-not [Environment]::Is64BitOperatingSystem) { throw 'E necessario Windows de 64 bits.' }

    # ------------------------------------------------------------------ 0a. onde instalar o programa
    if (-not $InstallDirExplicito) {
        $discosProg = @(DiscosFixos | Sort-Object FreeSpace -Descending)
        $escolhaProg = $null
        for ($t = 1; $t -le 3; $t++) {
            $cand = EscolherPastaPrograma $discosProg
            if (-not [IO.Path]::IsPathRooted($cand)) { Write-Host "    Informe um caminho completo (ex.: E:\BanidoStudio). Recebi: $cand" -ForegroundColor Yellow; continue }
            $problema = ProblemaPastaPrograma $cand
            if ($problema) { Write-Host "    $problema" -ForegroundColor Yellow; continue }
            $escolhaProg = $cand
            break
        }
        if (-not $escolhaProg) { throw 'Nenhuma pasta valida foi escolhida. Rode o instalador de novo e escolha outro disco ou pasta (nunca a pasta do ZIP).' }
        DefinirCaminhos $escolhaProg
    } else {
        $problema = ProblemaPastaPrograma $InstallDir
        if ($problema) { throw $problema }
    }
    New-Item -ItemType Directory -Force -Path $InstallDir, $CacheDir, $ToolsDir | Out-Null
    try { Start-Transcript -Path (Join-Path $InstallDir 'instalacao.log') -Append | Out-Null } catch { Write-Verbose "Nao foi possivel iniciar o log de instalacao: $($_.Exception.Message)" }
    Write-Host "Programa em: $InstallDir"

    # ------------------------------------------------------------------ 0. espaco em disco do programa
    $livreProg = GbLivresDe $InstallDir
    if ($null -ne $livreProg -and $livreProg -lt $GbPrograma) {
        Write-Host ""
        Write-Host "ATENCAO: o disco da instalacao tem so $livreProg GB livres e o programa precisa de cerca de $GbPrograma GB." -ForegroundColor Yellow
        if ($Atualizacao -or $IgnorarEspacoPrograma) {
            Write-Host "Prosseguindo com espaco reduzido conforme autorizado." -ForegroundColor Yellow
        } else {
            Write-Host "Sugestao: libere espaco ou rode de novo com outro disco, por exemplo:" -ForegroundColor Yellow
            Write-Host "  powershell -ExecutionPolicy Bypass -File installer\Instalar.ps1 -InstallDir E:\BanidoStudio" -ForegroundColor Yellow
            $r = Perguntar 'Continuar mesmo assim? (S/N) [N]' 'N'
            if ($r -notmatch '^[sSyY]') { throw 'Instalacao cancelada por falta de espaco em disco.' }
        }
    }

    # ------------------------------------------------------------------ 1. codigo
    Etapa '1/6' 'Copiando o programa...'
    if (-not (Test-Path (Join-Path $FonteDir 'app\main.py'))) { throw "Nao encontrei app\main.py em $FonteDir" }
    if ((Resolve-Path $FonteDir).Path -ne (Resolve-Path $InstallDir -ErrorAction SilentlyContinue).Path -and
        (Resolve-Path $FonteDir).Path -ne $CodigoDir) {
        EncerrarPythonDaInstalacao
        $xdExtrasDados = @(ValidarDestinoEspelho $CodigoDir)
        if (Test-Path -LiteralPath (Join-Path $CodigoDir 'app\main.py')) {
            Write-Host "    criando backup temporario da versao anterior em $($script:BackupCodigoDir)..."
            if (Test-Path -LiteralPath $script:BackupCodigoDir) {
                Remove-Item -LiteralPath $script:BackupCodigoDir -Recurse -Force
            }
            & robocopy $CodigoDir $script:BackupCodigoDir /MIR /R:3 /W:2 /NFL /NDL /NJH /NJS /NP /XD .git .github .venv venv data __pycache__ .pytest_cache .mypy_cache .ruff_cache .hypothesis $xdExtrasDados /XF .env | Out-Null
            if ($LASTEXITCODE -ge 8) { throw "Falha ao criar backup de codigo em $($script:BackupCodigoDir) (robocopy codigo $LASTEXITCODE)" }
            $global:LASTEXITCODE = 0
            $script:BackupCodigoCriado = $true
        }
        # /MIR sincroniza removendo arquivos obsoletos no destino, preservando dados, .env, VERSION, .venv e caches via /XD e /XF.
        $buildExcluir = Join-Path $FonteDir 'installer\build'
        & robocopy $FonteDir $CodigoDir /MIR /R:3 /W:2 /NFL /NDL /NJH /NJS /NP /XD .git .github .venv venv data __pycache__ .pytest_cache .mypy_cache .ruff_cache .hypothesis $buildExcluir $xdExtrasDados /XF .env VERSION | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "robocopy falhou (codigo $LASTEXITCODE)" }
        $global:LASTEXITCODE = 0
    }

    # ------------------------------------------------------------------ 1b. pasta de dados (antes dos downloads grandes)
    if (-not (Test-Path (Join-Path $CodigoDir 'app\main.py'))) { throw "O programa nao foi copiado para $CodigoDir. Rode de novo e escolha uma pasta diferente da pasta do ZIP." }
    $envFile = Join-Path $CodigoDir '.env'
    $envJaExistia = Test-Path -LiteralPath $envFile
    if (-not $envJaExistia -and (Test-Path -LiteralPath (Join-Path $CodigoDir '.env.example'))) {
        Copy-Item -LiteralPath (Join-Path $CodigoDir '.env.example') -Destination $envFile
    }
    $baseAtual = LerEnv $envFile 'BANIDO_BASE_DIR'
    $modelosAtual = LerEnv $envFile 'BANIDO_MODELS_DIR'
    $jaEscolhida = ($envJaExistia -and -not [string]::IsNullOrWhiteSpace($baseAtual))

    if ($jaEscolhida) {
        $baseResolvida = ResolverCaminhoEnv $baseAtual $CodigoDir
        Write-Host ""
        Write-Host "Pasta de dados ja configurada: $baseResolvida"
    } else {
        Write-Host ""
        Write-Host 'Onde guardar os DADOS (gravacoes, cortes, modelos de IA, banco de dados)?' -ForegroundColor Cyan
        Write-Host "Recomendado: um disco com pelo menos $GbDados GB livres (de preferencia SSD)."
        $discos = @(DiscosFixos | Sort-Object FreeSpace -Descending)

        $escolha = if ($DadosDir) { $DadosDir } else { EscolherPastaDados $discos }
        if ($escolha.TrimEnd('\') -match '^[A-Za-z]:$') { $escolha = PastaDadosParaDisco ($escolha.TrimEnd('\')) }
        if (-not [IO.Path]::IsPathRooted($escolha)) { throw "Informe um caminho completo (ex.: E:\BanidoStudio\data). Recebi: $escolha" }
        New-Item -ItemType Directory -Force -Path $escolha | Out-Null
        $teste = Join-Path $escolha '.teste_escrita'
        try { Set-Content -Path $teste -Value 'ok'; Remove-Item $teste -Force } catch { throw "Nao consigo gravar em $escolha" }

        $livreDados = GbLivresDe $escolha
        if ($null -ne $livreDados -and $livreDados -lt $GbDados) {
            Write-Host "ATENCAO: $escolha tem so $livreDados GB livres (recomendado: $GbDados GB). O modelo Whisper sozinho usa ~3,1 GB." -ForegroundColor Yellow
            if ($Atualizacao -or $IgnorarEspacoDados) {
                Write-Host "Prosseguindo com espaco reduzido na pasta de dados conforme autorizado." -ForegroundColor Yellow
            } else {
                $r = Perguntar 'Usar mesmo assim? (S/N) [N]' 'N'
                if ($r -notmatch '^[sSyY]') { throw 'Escolha outra pasta de dados com mais espaco e rode o instalador de novo.' }
            }
        }

        GravarEnv $envFile 'BANIDO_BASE_DIR' ($escolha.Replace('\', '/'))
        # As demais pastas passam a ser derivadas de BANIDO_BASE_DIR (a menos que o usuario as defina depois).
        foreach ($k in 'BANIDO_OBS_DIR', 'BANIDO_CLIPS_DIR', 'BANIDO_VOICE_BANK_DIR', 'BANIDO_MODELS_DIR') {
            $v = LerEnv $envFile $k
            if ($v -and -not [IO.Path]::IsPathRooted($v)) { GravarEnv $envFile $k $null }
        }
        Write-Host "    dados em: $escolha" -ForegroundColor Green
        $baseAtual = $escolha
        $baseResolvida = ResolverCaminhoEnv $baseAtual $CodigoDir
        $modelosAtual = LerEnv $envFile 'BANIDO_MODELS_DIR'
    }

    # Reaproveitar modelos ja baixados por uma instalacao antiga (evita baixar ~3 GB de novo).
    $modelosResolvido = ResolverCaminhoEnv $modelosAtual $CodigoDir
    if ([string]::IsNullOrWhiteSpace($modelosResolvido)) {
        $candidatos = @()
        foreach ($d in (DiscosFixos)) {
            foreach ($sub in 'Videos\BanidoStudio\models', 'BanidoStudio\models', 'BanidoStudio\data\models', 'data\models') {
                $p = Join-Path ($d.DeviceID + '\') $sub
                if ((Test-Path (Join-Path $p 'whisper')) -and ($candidatos -notcontains $p)) { $candidatos += $p }
            }
        }
        $destinoModelos = NormalizarCaminho (Join-Path $baseResolvida 'models')
        $candidatos = @($candidatos | Where-Object { (NormalizarCaminho $_) -ine $destinoModelos })
        if ($candidatos.Count -gt 0) {
            Write-Host ""
            Write-Host "Encontrei modelos de IA ja baixados em: $($candidatos[0])" -ForegroundColor Cyan
            $r = Perguntar 'Reaproveitar esses modelos (evita baixar de novo)? (S/N) [S]' 'S'
            if ($r -match '^[sSyY]') {
                GravarEnv $envFile 'BANIDO_MODELS_DIR' ($candidatos[0].Replace('\', '/'))
                Write-Host "    modelos em: $($candidatos[0])" -ForegroundColor Green
            }
        }
    }

    # ------------------------------------------------------------------ 2. python
    Etapa '2/6' 'Preparando o Python portatil...'
    if (-not (Test-Path $PythonExe)) {
        $zip = Join-Path $CacheDir "python-$PythonVersion-embed-amd64.zip"
        Baixar $PythonZipUrl $zip
        VerificarSha256 $zip $PythonZipSha256 "Python $PythonVersion"
        Expand-Archive -Path $zip -DestinationPath $RuntimeDir -Force
    }
    $pth = Get-ChildItem -Path $RuntimeDir -Filter 'python*._pth' | Select-Object -First 1
    if ($pth) {
        $linhas = Get-Content $pth.FullName
        $linhas = $linhas | ForEach-Object { if ($_ -match '^\s*#\s*import site') { 'import site' } else { $_ } }
        if ($linhas -notcontains '..\codigo') { $linhas += '..\codigo' }
        Set-Content -Path $pth.FullName -Value $linhas -Encoding ASCII
    }
    $null = ExecutarQuieto $PythonExe @('-m', 'pip', '--version')
    if ($script:CodigoSaida -ne 0) {
        Write-Host '    instalando o pip...'
        $getpip = Join-Path $CacheDir 'get-pip.py'
        Baixar $GetPipUrl $getpip
        VerificarSha256 $getpip $GetPipSha256 'get-pip.py'
        ExecutarPython @($getpip, '--no-warn-script-location')
    } else { Write-Host '    pip ja instalado.' }

    # ------------------------------------------------------------------ 3. dependencias
    Etapa '3/6' 'Instalando bibliotecas de IA (pode levar 10 a 30 minutos; downloads grandes)...'
    $temNvidia = $false
    if (-not $ForcarCpu) {
        $smi = EncontrarNvidiaSmi
        if ($smi) {
            $null = ExecutarQuieto $smi @('-L')
            $temNvidia = ($script:CodigoSaida -eq 0)
        }
    }
    if ($temNvidia) {
        Write-Host '    Placa NVIDIA detectada: instalando PyTorch com CUDA.'
        ExecutarPython @('-m', 'pip', 'install', '--no-warn-script-location', 'torch>=2.1.0,<2.8.0', 'torchaudio>=2.1.0,<2.8.0', '--index-url', $TorchIndexUrl)
    } else {
        Write-Host '    Nenhuma placa NVIDIA detectada: instalando PyTorch para CPU (a transcricao sera bem mais lenta).' -ForegroundColor Yellow
        ExecutarPython @('-m', 'pip', 'install', '--no-warn-script-location', 'torch>=2.1.0,<2.8.0', 'torchaudio>=2.1.0,<2.8.0')
    }

    # Trava as versoes do PyTorch recem instaladas: sem isso, o pip pode trocar o PyTorch com CUDA
    # por outro (sem CUDA) ao instalar as demais bibliotecas.
    $freeze = ExecutarQuieto $PythonExe @('-m', 'pip', 'freeze', '--all')
    $travas = @($freeze -split "`r?`n" | Where-Object { $_ -match '^(torch|torchaudio)==' })
    $depArgs = @('-m', 'pip', 'install', '--no-warn-script-location')
    if ($travas.Count -gt 0) {
        $arqTravas = Join-Path $CacheDir 'constraints.txt'
        Set-Content -Path $arqTravas -Value $travas -Encoding ASCII
        $depArgs += @('-c', $arqTravas)
    }
    $depArgs += @('-r', (Join-Path $CodigoDir 'requirements.txt'))
    ExecutarPython $depArgs

    # Rede de seguranca: se mesmo assim o PyTorch ficou sem CUDA, reinstala so ele (sem mexer nas outras bibliotecas).
    if ($temNvidia) {
        $ver = ExecutarImportTorch 'import torch; print(torch.__version__)'
        if ($script:CodigoSaida -ne 0) {
            Write-Host '    Aviso: nao foi possivel importar o PyTorch. Instale o Microsoft Visual C++ Redistributable 2015-2022 (x64): https://aka.ms/vs/17/release/vc_redist.x64.exe' -ForegroundColor Yellow
            throw "Falha ao importar PyTorch na verificacao de CUDA (codigo $($script:CodigoSaida)): $ver"
        }
        $ver = ($ver -split "`r?`n" | Select-Object -Last 1)
        if ($ver -notmatch '\+cu') {
            Write-Host "    PyTorch sem CUDA detectado ($ver). Reinstalando a versao com CUDA..." -ForegroundColor Yellow
            ExecutarPython @('-m', 'pip', 'install', '--no-warn-script-location', '--force-reinstall', '--no-deps', 'torch>=2.1.0,<2.8.0', 'torchaudio>=2.1.0,<2.8.0', '--index-url', $TorchIndexUrl)
        }
    }

    # ------------------------------------------------------------------ 4. ffmpeg
    Etapa '4/6' 'Baixando o FFmpeg...'
    $ffmpegDir = Join-Path $ToolsDir 'ffmpeg'
    if (-not (Test-Path (Join-Path $ffmpegDir 'ffmpeg.exe'))) {
        $zip = Join-Path $CacheDir 'ffmpeg.zip'
        $tmp = Join-Path $CacheDir 'ffmpeg_tmp'
        Baixar $FfmpegUrl $zip
        $ffHash = ObterHashDeManifesto $FfmpegSumsUrl $FfmpegAsset
        VerificarSha256 $zip $ffHash 'FFmpeg'
        if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
        Expand-Archive -Path $zip -DestinationPath $tmp -Force
        $bin = Get-ChildItem -Path $tmp -Recurse -Filter 'ffmpeg.exe' | Select-Object -First 1
        if (-not $bin) { throw 'ffmpeg.exe nao encontrado no arquivo baixado.' }
        New-Item -ItemType Directory -Force -Path $ffmpegDir | Out-Null
        Copy-Item -Path (Join-Path $bin.DirectoryName '*') -Destination $ffmpegDir -Force
        Remove-Item $tmp -Recurse -Force
    } else { Write-Host '    ja instalado.' }

    # ------------------------------------------------------------------ 5. mkvtoolnix
    Etapa '5/6' 'Baixando o MKVToolNix (capitulos)...'
    $mkvDir = Join-Path $ToolsDir 'mkvtoolnix'
    if (-not (Test-Path (Join-Path $mkvDir 'mkvpropedit.exe'))) {
        $versao = $MkvFallback
        try {
            $html = (Invoke-WebRequest -Uri $MkvListUrl -UseBasicParsing).Content
            $achadas = [regex]::Matches($html, 'href="(\d+\.\d+)/"') | ForEach-Object { [version]$_.Groups[1].Value }
            if ($achadas) { $versao = ($achadas | Sort-Object -Descending | Select-Object -First 1).ToString() }
        } catch { Write-Host "    nao consegui consultar a ultima versao; usando $MkvFallback" -ForegroundColor Yellow }
        $sevenZip = Join-Path $CacheDir '7zr.exe'
        $mkvAsset = "mkvtoolnix-64-bit-$versao.7z"
        $arq = Join-Path $CacheDir "mkvtoolnix-$versao.7z"
        Baixar $SevenZipUrl $sevenZip
        VerificarSha256 $sevenZip $SevenZipSha256 "7zr.exe $SevenZipVersion"
        Baixar "https://mkvtoolnix.download/windows/releases/$versao/$mkvAsset" $arq
        $mkvHash = ObterHashDeManifesto "https://mkvtoolnix.download/windows/releases/$versao/sha256sums.txt" $mkvAsset
        VerificarSha256 $arq $mkvHash "MKVToolNix $versao"
        $tmp = Join-Path $CacheDir 'mkv_tmp'
        if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
        $null = ExecutarQuieto $sevenZip @('x', $arq, "-o$tmp", '-y')
        if ($script:CodigoSaida -ne 0) { throw 'Falha ao extrair o MKVToolNix.' }
        $exe = Get-ChildItem -Path $tmp -Recurse -Filter 'mkvpropedit.exe' | Select-Object -First 1
        if (-not $exe) { throw 'mkvpropedit.exe nao encontrado no arquivo baixado.' }
        New-Item -ItemType Directory -Force -Path $mkvDir | Out-Null
        Copy-Item -Path (Join-Path $exe.DirectoryName '*') -Destination $mkvDir -Recurse -Force
        Remove-Item $tmp -Recurse -Force
    } else { Write-Host '    ja instalado.' }

    # ------------------------------------------------------------------ 6. atalhos
    Etapa '6/6' 'Finalizando (atalhos e verificacao)...'

    $launcher = Join-Path $InstallDir 'Banido_Studio.bat'
    $bat = @(
        '@echo off',
        'set "ROOT=%~dp0"',
        'set "PATH=%ROOT%runtime;%ROOT%runtime\Scripts;%ROOT%runtime\Lib\site-packages\torch\lib;%ROOT%tools\ffmpeg;%ROOT%tools\mkvtoolnix;%PATH%"',
        'set "BANIDO_PYTHON=%ROOT%runtime\python.exe"',
        'call "%ROOT%codigo\Iniciar_Banido_Studio.bat"'
    )
    Set-Content -Path $launcher -Value $bat -Encoding ASCII

    # Instalacao fora da pasta padrao ganha atalho com nome proprio, para nao substituir o de outra instalacao.
    $nomeAtalho = 'Banido Studio AI'
    if ($InstallDir.TrimEnd('\') -ine $InstalacaoPadrao.TrimEnd('\')) { $nomeAtalho = 'Banido Studio AI (' + (Split-Path $InstallDir -Leaf) + ')' }
    if (-not $SemAtalho) {
        try {
            $shell = New-Object -ComObject WScript.Shell
            $lnk = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) ($nomeAtalho + '.lnk')))
            $lnk.TargetPath = $launcher
            $lnk.WorkingDirectory = $InstallDir
            $lnk.Description = 'Banido Studio AI'
            $lnk.Save()
        } catch { Write-Host "    nao consegui criar o atalho: $($_.Exception.Message)" -ForegroundColor Yellow }
    }
    # Informa aos .bat de onde abrir o programa (a instalacao pode estar fora da pasta padrao).
    try { [System.IO.File]::WriteAllText((Join-Path $env:TEMP 'banido_ultima_instalacao.txt'), $launcher, (New-Object System.Text.UTF8Encoding($false))) } catch { Write-Verbose "Nao foi possivel gravar banido_ultima_instalacao.txt: $($_.Exception.Message)" }

    # Verificacao rapida
    $info = ExecutarImportTorch "import torch; print(torch.__version__, 'sim' if torch.cuda.is_available() else 'nao')"
    if ($script:CodigoSaida -ne 0) {
        Write-Host '    Aviso: nao foi possivel importar o PyTorch. Instale o Microsoft Visual C++ Redistributable 2015-2022 (x64): https://aka.ms/vs/17/release/vc_redist.x64.exe' -ForegroundColor Yellow
        throw "Falha ao importar PyTorch na verificacao final (codigo $($script:CodigoSaida)): $info"
    }
    $info = ($info -split "`r?`n" | Select-Object -Last 1)
    Write-Host ""
    Write-Host "PyTorch / CUDA disponivel: $info"
    if ($temNvidia -and $info -notmatch 'sim$') { Write-Host 'Aviso: placa NVIDIA encontrada, mas o PyTorch nao a enxerga. Atualize o driver da NVIDIA.' -ForegroundColor Yellow }

    # Grava VERSION somente apos Banido_Studio.bat e verificacao de import torch passarem.
    $versionFonte = Join-Path $FonteDir 'VERSION'
    $versionDestino = Join-Path $CodigoDir 'VERSION'
    if ((Test-Path -LiteralPath $versionFonte) -and
        ([IO.Path]::GetFullPath($versionFonte) -ine [IO.Path]::GetFullPath($versionDestino))) {
        Copy-Item -LiteralPath $versionFonte -Destination $versionDestino -Force
    }

    # Remove o backup temporario de codigo somente apos confirmacao completa da instalacao/atualizacao.
    if ($script:BackupCodigoCriado -and (Test-Path -LiteralPath $script:BackupCodigoDir)) {
        try {
            Remove-Item -LiteralPath $script:BackupCodigoDir -Recurse -Force -ErrorAction SilentlyContinue
        } catch {
            Write-Verbose "Nao foi possivel remover backup temporario $($script:BackupCodigoDir): $($_.Exception.Message)"
        }
        $script:BackupCodigoCriado = $false
    }

    # Libera o espaco dos downloads temporarios (zips). Uma nova execucao baixa de novo o que precisar.
    try { Get-ChildItem -Path $CacheDir -Force | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue } catch { Write-Verbose "Nao foi possivel limpar o cache temporario: $($_.Exception.Message)" }

    Write-Host ""
    Write-Host 'INSTALACAO CONCLUIDA!' -ForegroundColor Green
    Write-Host "Dados (gravacoes, cortes, modelos): $baseAtual"
    Write-Host "Programa em: $InstallDir"
    Write-Host "Para abrir depois, use o atalho '$nomeAtalho' na Area de Trabalho (ou $launcher)."
    Write-Host 'Na primeira transcricao o modelo Whisper (cerca de 3 GB) sera baixado automaticamente, se ainda nao existir.'
    try { Stop-Transcript | Out-Null } catch { Write-Verbose "Nao foi possivel encerrar o transcript: $($_.Exception.Message)" }
    exit 0
}
catch {
    Write-Host ""
    Write-Host "ERRO: $($_.Exception.Message)" -ForegroundColor Red
    RestaurarBackupCodigo
    Write-Host 'Rode o instalador novamente: ele continua de onde parou.'
    try { Stop-Transcript | Out-Null } catch { Write-Verbose "Nao foi possivel encerrar o transcript: $($_.Exception.Message)" }
    exit 1
}
