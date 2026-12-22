@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul
title Banido Studio AI - 4K 60fps AV1 Pipeline

set "APP_DIR=%~dp0"
if "%APP_DIR:~-1%"=="\" set "APP_DIR=%APP_DIR:~0,-1%"
cd /d "%APP_DIR%"
set "PYTHONPATH=%APP_DIR%"

set "HOST=127.0.0.1"
set "PORT=8765"
if exist ".env" (
    for /f "usebackq eol=# tokens=1,* delims==" %%A in (".env") do (
        set "K=%%~A"
        set "V=%%~B"
        for /f "tokens=* delims= " %%K in ("!K!") do set "K=%%K"
        if defined V (
            set "V=!V:"=!"
            set "V=!V:'=!"
            for /f "tokens=1 delims=#" %%V in ("!V!") do set "V=%%V"
            for /f "tokens=* delims= " %%V in ("!V!") do set "V=%%V"
        )
        if /i "!K!"=="BANIDO_PORT" if not "!V!"=="" set "PORT=!V!"
        if /i "!K!"=="BANIDO_HOST" if not "!V!"=="" set "HOST=!V!"
    )
)

set "PYTHON_EXE="
if defined BANIDO_PYTHON if exist "%BANIDO_PYTHON%" set "PYTHON_EXE=%BANIDO_PYTHON%"
if not defined PYTHON_EXE if exist "%APP_DIR%\.venv\Scripts\python.exe" set "PYTHON_EXE=%APP_DIR%\.venv\Scripts\python.exe"
if not defined PYTHON_EXE if exist "%APP_DIR%\venv\Scripts\python.exe" set "PYTHON_EXE=%APP_DIR%\venv\Scripts\python.exe"
if not defined PYTHON_EXE (
    where python >nul 2>&1
    if !errorlevel! equ 0 set "PYTHON_EXE=python"
)

rem --- Se as dependencias nao estao instaladas, chama o instalador (Windows) e abre o programa instalado ---
set "NEEDS_INSTALL="
if not defined PYTHON_EXE set "NEEDS_INSTALL=1"
if defined PYTHON_EXE (
    "%PYTHON_EXE%" -c "import uvicorn, fastapi" >nul 2>&1
    if !errorlevel! neq 0 set "NEEDS_INSTALL=1"
)
if defined NEEDS_INSTALL if not defined BANIDO_NO_AUTOINSTALL if exist "%APP_DIR%\Instalar_Banido_Studio.bat" (
    echo.
    echo Este programa ainda nao foi instalado neste computador.
    echo Vou abrir o instalador agora. Ele faz tudo sozinho.
    echo.
    set "BANIDO_CHAMADO_PELO_INICIAR=1"
    call "%APP_DIR%\Instalar_Banido_Studio.bat"
    if !errorlevel! neq 0 exit /b 1
    rem O instalador grava onde instalou (pode ser outro disco).
    set "LANCADOR=%LOCALAPPDATA%\BanidoStudio\Banido_Studio.bat"
    if exist "%TEMP%\banido_ultima_instalacao.txt" set /p LANCADOR=<"%TEMP%\banido_ultima_instalacao.txt"
    if exist "!LANCADOR!" (
        set "BANIDO_NO_AUTOINSTALL=1"
        call "!LANCADOR!"
    )
    exit /b 0
)

if not defined PYTHON_EXE (
    echo [ERRO] Python nao encontrado. Crie uma venv e instale as dependencias:
    echo   python -m venv .venv
    echo   .venv\Scripts\activate
    echo   pip install -r requirements.txt
    pause
    exit /b 1
)

echo =======================================================
echo           INICIANDO BANIDO STUDIO AI
echo =======================================================
echo Diretorio: %APP_DIR%
echo Python:    %PYTHON_EXE%
echo Endereco:  http://%HOST%:%PORT%
echo.
echo [1/2] Verificando porta %PORT% e agendando abertura do navegador...
powershell -NoProfile -Command "$pids = @(Get-NetTCPConnection -LocalPort %PORT% -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique); foreach ($p in $pids) { if (-not $p -or $p -le 0) { continue }; $proc = Get-Process -Id $p -ErrorAction SilentlyContinue; if ($proc -and $proc.ProcessName -in @('python','pythonw','uvicorn')) { Write-Host ('Encerrando instancia anterior do servidor Python na porta {0} (PID {1})...' -f '%PORT%', $p); try { & taskkill /F /T /PID $p 2>&1 | Out-Null } catch {}; if (Get-Process -Id $p -ErrorAction SilentlyContinue) { Stop-Process -Id $p -Force -ErrorAction SilentlyContinue } } else { Write-Host ('[AVISO] A porta {0} esta em uso por outro processo (PID {1}). Altere BANIDO_PORT no .env se necessario.' -f '%PORT%', $p) } }"

set "OPEN_HOST=%HOST%"
if "%OPEN_HOST%"=="0.0.0.0" set "OPEN_HOST=localhost"
if "%OPEN_HOST%"=="127.0.0.1" set "OPEN_HOST=localhost"

start /b powershell -NoProfile -Command "for($i=0;$i -lt 25;$i++){ Start-Sleep -Milliseconds 500; $ok=$false; try { $r = Invoke-WebRequest -Uri 'http://127.0.0.1:%PORT%/api/status' -UseBasicParsing -TimeoutSec 1; if($r.StatusCode -eq 200){ $ok=$true } } catch { if($_.Exception.Response -and $_.Exception.Response.StatusCode.value__ -in 401,403){ $ok=$true } }; if($ok){ Start-Process 'http://%OPEN_HOST%:%PORT%'; break } }"

echo [2/2] Servidor ativo em: http://%OPEN_HOST%:%PORT%
echo.
echo (Mantenha esta janela minimizada enquanto usa o sistema)
echo =======================================================
echo.

rem Codigo de saida 3 = o painel pediu reinicio (ex.: apos atualizar pelo GitHub).
rem Codigo de saida 4 = o instalador silencioso vai atualizar e reabrir o programa; fechar sem pause.
rem O laco inteiro fica num bloco ( ... ): o cmd le o bloco todo antes de executar,
rem entao uma atualizacao que reescreva este .bat nao quebra a execucao em andamento.
set "BANIDO_LAUNCHER=1"
for /l %%N in (0,0,1) do (
    "%PYTHON_EXE%" -m uvicorn app.main:app --host %HOST% --port %PORT%
    set "EXIT_CODE=!errorlevel!"
    if !EXIT_CODE! equ 4 (
        echo.
        echo [ATUALIZACAO] Encerrando servidor para concluir a atualizacao...
        exit /b 0
    )
    if !EXIT_CODE! neq 3 (
        echo.
        echo Servidor encerrado.
        pause
        exit
    )
    echo.
    echo [ATUALIZACAO] Reiniciando o Banido Studio com a nova versao...
    echo.
)
