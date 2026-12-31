@echo off
setlocal
chcp 65001 >nul
title Banido Studio AI - 4K 60fps AV1 Pipeline
set "PYTHONUTF8=1"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\Iniciar.ps1"
exit /b %errorlevel%
