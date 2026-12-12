@echo off
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
title Tela Studio v0.4.13
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0studio\bootstrap.ps1"
if errorlevel 1 (
    echo.
    pause
)
