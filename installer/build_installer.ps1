<#
  Script compartilhado de compilacao do instalador Windows (Inno Setup).
  Usado localmente por desenvolvedores, no CI (.github/workflows/ci.yml)
  e na publicacao de releases (.github/workflows/release.yml).

  Obs.: este arquivo usa apenas caracteres ASCII de proposito
  (o PowerShell 5.1 le arquivos sem BOM como ANSI).
#>
param(
    [ValidateNotNullOrEmpty()]
    [string]$Version = '0.0.0-dev',
    [switch]$InstallInnoSetup,
    [ValidateNotNullOrEmpty()]
    [string]$InnoSetupVersion = '6.7.1',
    [string]$IsccPath = ''
)

$ErrorActionPreference = 'Stop'

if ([string]::IsNullOrWhiteSpace($Version)) {
    throw 'O parametro -Version nao pode ser vazio.'
}

$repoRoot = Split-Path -Parent $PSScriptRoot
$versionFile = Join-Path $repoRoot 'VERSION'
$issFile = Join-Path $repoRoot 'installer\banido_studio.iss'
$outputExe = Join-Path $repoRoot 'installer\build\BanidoStudio-Setup.exe'

if (-not (Test-Path -LiteralPath $issFile)) {
    throw "Script Inno Setup nao encontrado: $issFile"
}

if ($InstallInnoSetup) {
    Write-Host "Instalando Inno Setup $InnoSetupVersion via Chocolatey..."
    & choco install innosetup --version $InnoSetupVersion -y --no-progress
    if ($LASTEXITCODE -ne 0) {
        throw "Falha ao instalar Inno Setup $InnoSetupVersion (codigo $LASTEXITCODE)."
    }
}

function ResolverIscc([string]$caminhoExplicito) {
    if (-not [string]::IsNullOrWhiteSpace($caminhoExplicito)) {
        if (-not (Test-Path -LiteralPath $caminhoExplicito)) {
            throw "ISCC.exe nao encontrado no caminho informado: $caminhoExplicito"
        }
        return (Resolve-Path -LiteralPath $caminhoExplicito).Path
    }

    $candidatos = @()
    if (-not [string]::IsNullOrWhiteSpace(${env:ProgramFiles(x86)})) {
        $candidatos += (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe')
    }
    if (-not [string]::IsNullOrWhiteSpace($env:ProgramFiles)) {
        $candidatos += (Join-Path $env:ProgramFiles 'Inno Setup 6\ISCC.exe')
    }

    foreach ($cand in $candidatos) {
        if (Test-Path -LiteralPath $cand) {
            return $cand
        }
    }

    $cmd = Get-Command 'ISCC.exe' -ErrorAction SilentlyContinue
    if ($null -ne $cmd) {
        return $cmd.Source
    }

    throw "ISCC.exe nao encontrado. Instale o Inno Setup $InnoSetupVersion ou execute com -InstallInnoSetup."
}

$resolvedIscc = ResolverIscc $IsccPath

# O arquivo VERSION entra no instalador; o painel usa para saber se ha versao nova (releases).
Set-Content -Path $versionFile -Value $Version -Encoding ASCII -NoNewline
Write-Host "VERSION gravado em ASCII: $Version"

if (Test-Path -LiteralPath $outputExe) {
    Remove-Item -LiteralPath $outputExe -Force
}

Write-Host "Compilando $issFile com $resolvedIscc (AppVersion=$Version)..."
& $resolvedIscc "/DAppVersion=$Version" $issFile
if ($LASTEXITCODE -ne 0) {
    throw "ISCC.exe falhou ao compilar $issFile (codigo $LASTEXITCODE)."
}

if (-not (Test-Path -LiteralPath $outputExe)) {
    throw "Instalador esperado nao foi gerado: $outputExe"
}

$exeInfo = Get-Item -LiteralPath $outputExe
if ($exeInfo.Length -le 0) {
    throw "Instalador gerado esta vazio (0 bytes): $outputExe"
}

Write-Host "OK: $outputExe ($($exeInfo.Length) bytes)"
exit 0
