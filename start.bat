@echo off
setlocal EnableExtensions

set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"

set "VENV_PY=%ROOT%\backend\.venv\Scripts\python.exe"
if not exist "%VENV_PY%" (
    echo [ERROR] Backend virtual environment not found at "%VENV_PY%".
    echo Please run setup.bat first to prepare ZEZEdit.
    if not "%~1"=="--check" pause
    exit /b 1
)

if not exist "%ROOT%\frontend\node_modules" (
    echo [ERROR] Frontend dependencies not found in "%ROOT%\frontend\node_modules".
    echo Please run setup.bat first to install dependencies.
    if not "%~1"=="--check" pause
    exit /b 1
)

if "%~1"=="--check" (
    echo [OK] Startup readiness checks passed.
    exit /b 0
)

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference='Stop';" ^
  "$root='%ROOT%'; $venvPy='%VENV_PY%'; $backendDir=(Join-Path $root 'backend');" ^
  "function Get-FreePort([int]$start) { for ($p=$start; $p -lt ($start+100); $p++) { $used = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1; if (-not $used) { return $p } }; throw ('No free port found starting at ' + $start) };" ^
  "$bePort = if ($env:ZEZEDIT_API_PORT) { [int]$env:ZEZEDIT_API_PORT } else { Get-FreePort 8000 };" ^
  "$fePort = if ($env:ZEZEDIT_VITE_PORT) { [int]$env:ZEZEDIT_VITE_PORT } else { Get-FreePort 5173 };" ^
  "$env:PYTHONPATH = $backendDir;" ^
  "$env:ZEZEDIT_API_HOST = '127.0.0.1';" ^
  "$env:ZEZEDIT_API_PORT = \"$bePort\";" ^
  "$env:ZEZEDIT_VITE_PORT = \"$fePort\";" ^
  "$env:ZEZEDIT_CORS_ORIGINS = ('http://localhost:' + $fePort + ',http://127.0.0.1:' + $fePort + ',http://localhost:' + $bePort + ',http://127.0.0.1:' + $bePort);" ^
  "$be = Start-Process -FilePath $venvPy -ArgumentList '-m','uvicorn','app.main:app','--host','127.0.0.1','--port',\"$bePort\" -WorkingDirectory $backendDir -PassThru -NoNewWindow;" ^
  "$fe = Start-Process -FilePath 'cmd.exe' -ArgumentList '/c',('npm run dev -- --host 127.0.0.1 --port ' + $fePort) -WorkingDirectory (Join-Path $root 'frontend') -PassThru -NoNewWindow;" ^
  "Write-Host ('[INFO] Root: ' + $root);" ^
  "Write-Host ('[INFO] Started ZEZEdit dev backend (PID ' + $be.Id + ', port ' + $bePort + ') and frontend (PID ' + $fe.Id + ', port ' + $fePort + ').');" ^
  "$ready = $false; for ($i=0; $i -lt 30; $i++) { Start-Sleep -Milliseconds 500; try { $h = Invoke-RestMethod -Uri ('http://127.0.0.1:' + $bePort + '/api/v1/health') -TimeoutSec 2 -ErrorAction Stop; if ($h.status) { $ready = $true; break } } catch {} };" ^
  "if (-not $ready) { Write-Warning ('Backend on port ' + $bePort + ' did not respond to /api/v1/health within 15s.') };" ^
  "if ($env:ZEZEDIT_DEV_NO_BROWSER -ne '1') { Start-Process ('http://127.0.0.1:' + $fePort) };" ^
  "Write-Host ('ZEZEdit 2.0 dev mode running at http://127.0.0.1:' + $fePort);" ^
  "try { Read-Host 'Press ENTER to stop launched dev processes and exit' | Out-Null } finally {" ^
  "  foreach ($pidToStop in @($be.Id, $fe.Id)) {" ^
  "    if ($pidToStop -and (Get-Process -Id $pidToStop -ErrorAction SilentlyContinue)) {" ^
  "      & taskkill /PID $pidToStop /T /F >$null 2>&1" ^
  "    }" ^
  "  }" ^
  "  Write-Host ('[INFO] Stopped launched dev processes (' + $be.Id + ', ' + $fe.Id + ').');" ^
  "}"
exit /b %ERRORLEVEL%
