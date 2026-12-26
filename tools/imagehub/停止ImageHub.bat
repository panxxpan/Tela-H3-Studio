@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "IMAGEHUB_ROOT=%~dp0"
echo Stopping ImageHub and processes started by this console...
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:17960/api/shutdown' -TimeoutSec 5 | Out-Null } catch {}; Start-Sleep -Seconds 2; $ErrorActionPreference='SilentlyContinue'; $c=Get-NetTCPConnection -LocalPort 17960 -State Listen; if($c){ $c | Select-Object -ExpandProperty OwningProcess -Unique | ForEach-Object { Stop-Process -Id $_ -Force } }; $root=$env:IMAGEHUB_ROOT.TrimEnd('\'); $launcher=Join-Path $root 'app\comfy_hidden_launcher.py'; $h3dir=Join-Path $root 'data\outputs\h3image'; Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and ($_.CommandLine.Contains($launcher) -or $_.CommandLine.Contains($h3dir)) } | ForEach-Object { taskkill /PID $_.ProcessId /T /F | Out-Null }"
echo Done.
