<#
  Usado pelo instalador grafico (Inno Setup): roda Instalar.ps1 sem fazer perguntas no console.
  Toda pergunta recebe a resposta padrao (ex.: reaproveitar modelos ja baixados = Sim).
  Arquivo ASCII de proposito (PowerShell 5.1 le arquivos sem BOM como ANSI).
#>
param(
    [Parameter(Mandatory = $true)][string]$InstallDir,
    [Parameter(Mandatory = $true)][string]$FonteDir,
    [string]$DadosDir = '',
    [switch]$SemAtalho,
    [switch]$Atualizacao,
    [switch]$IgnorarEspacoPrograma,
    [switch]$IgnorarEspacoDados,
    [int]$ServidorPid = 0
)

# Uma funcao com este nome tem precedencia sobre o cmdlet; devolve vazio => Instalar.ps1 usa o padrao.
function Read-Host {
    [Diagnostics.CodeAnalysis.SuppressMessageAttribute(
        'PSAvoidOverwritingBuiltInCmdlets',
        '',
        Justification = 'Sobrescrita intencional para responder vazio nas perguntas do Instalar.ps1 em modo nao interativo.'
    )]
    param([string]$Prompt)
    $null = $Prompt
    return ''
}

$args2 = @{ InstallDir = $InstallDir; FonteDir = $FonteDir }
if ($DadosDir) { $args2['DadosDir'] = $DadosDir }
if ($SemAtalho) { $args2['SemAtalho'] = $true }
if ($Atualizacao) { $args2['Atualizacao'] = $true }
if ($IgnorarEspacoPrograma) { $args2['IgnorarEspacoPrograma'] = $true }
if ($IgnorarEspacoDados) { $args2['IgnorarEspacoDados'] = $true }
if ($ServidorPid -gt 0) { $args2['ServidorPid'] = $ServidorPid }

& (Join-Path $PSScriptRoot 'Instalar.ps1') @args2
exit $LASTEXITCODE
