@echo off
chcp 65001 >nul
cd /d "%~dp0"
title ImageHub Debug Console

if exist "runtime\python\python.exe" (
  echo Starting ImageHub with portable Python...
  "runtime\python\python.exe" "app\server.py"
) else (
  echo Portable Python not found, trying system Python...
  python "app\server.py"
)

echo.
echo ImageHub stopped.
pause
