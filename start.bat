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
  "$root='%ROOT%'; $venvPy='%VENV_PY%';" ^
  "$c8=Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1;" ^
  "$c5=Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1;" ^
  "if ($c8) { $p=Get-Process -Id $c8.OwningProcess -ErrorAction SilentlyContinue; Write-Host ('[ERROR] Port 8000 is already in use by PID ' + $c8.OwningProcess + ' (' + $p.ProcessName + '). Preserving process.') -ForegroundColor Red; exit 1 };" ^
  "if ($c5) { $p=Get-Process -Id $c5.OwningProcess -ErrorAction SilentlyContinue; Write-Host ('[ERROR] Port 5173 is already in use by PID ' + $c5.OwningProcess + ' (' + $p.ProcessName + '). Preserving process.') -ForegroundColor Red; exit 1 };" ^
  "$be = Start-Process -FilePath $venvPy -ArgumentList '-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8000' -WorkingDirectory (Join-Path $root 'backend') -PassThru -NoNewWindow;" ^
  "$fe = Start-Process -FilePath 'cmd.exe' -ArgumentList '/c','npm run dev -- --host 127.0.0.1 --port 5173' -WorkingDirectory (Join-Path $root 'frontend') -PassThru -NoNewWindow;" ^
  "Write-Host ('[INFO] Started ZEZEdit dev backend (PID ' + $be.Id + ') and frontend (PID ' + $fe.Id + ').');" ^
  "Start-Sleep -Seconds 2;" ^
  "if ($env:ZEZEDIT_DEV_NO_BROWSER -ne '1') { Start-Process 'http://127.0.0.1:5173' };" ^
  "Write-Host 'ZEZEdit 2.0 dev mode running at http://127.0.0.1:5173';" ^
  "try { Read-Host 'Press ENTER to stop launched dev processes and exit' | Out-Null } finally {" ^
  "  foreach ($pidToStop in @($be.Id, $fe.Id)) {" ^
  "    if ($pidToStop -and (Get-Process -Id $pidToStop -ErrorAction SilentlyContinue)) {" ^
  "      & taskkill /PID $pidToStop /T /F >$null 2>&1" ^
  "    }" ^
  "  }" ^
  "  Write-Host '[INFO] Stopped launched dev processes (' $be.Id ',' $fe.Id ').';" ^
  "}"
exit /b %ERRORLEVEL%
