@echo off
setlocal
chcp 65001 >nul
title Desinstalador - Banido Studio AI

set "SCRIPT_DIR=%~dp0"
if "%SCRIPT_DIR:~-1%"=="\" if not "%SCRIPT_DIR:~-2%"==":\" set "SCRIPT_DIR=%SCRIPT_DIR:~0,-1%"

set "LEAF_NAME="
for %%I in ("%SCRIPT_DIR%") do set "LEAF_NAME=%%~nxI"

set "CANDIDATE_DIR="
if /i "%LEAF_NAME%"=="codigo" (
    for %%I in ("%SCRIPT_DIR%\..") do set "CANDIDATE_DIR=%%~fI"
)

set "INSTALL_DIR="
if defined CANDIDATE_DIR if "%CANDIDATE_DIR:~-1%"=="\" if not "%CANDIDATE_DIR:~-2%"==":\" set "CANDIDATE_DIR=%CANDIDATE_DIR:~0,-1%"
set "CHECK_PREFIX=%CANDIDATE_DIR%"
if defined CHECK_PREFIX if not "%CHECK_PREFIX:~-1%"=="\" set "CHECK_PREFIX=%CHECK_PREFIX%\"
if defined CANDIDATE_DIR if exist "%CHECK_PREFIX%Banido_Studio.bat" set "INSTALL_DIR=%CANDIDATE_DIR%"
if defined CANDIDATE_DIR if exist "%CHECK_PREFIX%runtime\" set "INSTALL_DIR=%CANDIDATE_DIR%"

if defined INSTALL_DIR (
    if "%INSTALL_DIR:~-1%"=="\" (
        powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\Desinstalar.ps1" -InstallDir "%INSTALL_DIR%\"
    ) else (
        powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\Desinstalar.ps1" -InstallDir "%INSTALL_DIR%"
    )
) else (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\Desinstalar.ps1"
)
set "RC=%errorlevel%"
echo.
pause
exit /b %RC%
