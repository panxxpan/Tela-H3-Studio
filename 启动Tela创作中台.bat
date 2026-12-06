@echo off
cd /d "%~dp0"
title Tela Studio
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0studio\bootstrap.ps1"
if errorlevel 1 (
    echo.
    pause
)
