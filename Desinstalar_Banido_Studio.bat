@echo off
setlocal
chcp 65001 >nul
title Desinstalador - Banido Studio AI

set "SCRIPT_DIR=%~dp0"
if "%SCRIPT_DIR:~-1%"=="\" set "SCRIPT_DIR=%SCRIPT_DIR:~0,-1%"

set "LEAF_NAME="
for %%I in ("%SCRIPT_DIR%") do set "LEAF_NAME=%%~nxI"

set "CANDIDATE_DIR="
if /i "%LEAF_NAME%"=="codigo" (
    for %%I in ("%SCRIPT_DIR%\..") do set "CANDIDATE_DIR=%%~fI"
)

set "INSTALL_DIR="
if defined CANDIDATE_DIR if "%CANDIDATE_DIR:~-1%"=="\" set "CANDIDATE_DIR=%CANDIDATE_DIR:~0,-1%"
if defined CANDIDATE_DIR if exist "%CANDIDATE_DIR%\Banido_Studio.bat" set "INSTALL_DIR=%CANDIDATE_DIR%"
if defined CANDIDATE_DIR if exist "%CANDIDATE_DIR%\runtime\" set "INSTALL_DIR=%CANDIDATE_DIR%"

if defined INSTALL_DIR (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\Desinstalar.ps1" -InstallDir "%INSTALL_DIR%"
) else (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\Desinstalar.ps1"
)
set "RC=%errorlevel%"
echo.
pause
exit /b %RC%
