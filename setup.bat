@echo off
setlocal EnableExtensions

set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"

set "PS_SCRIPT=%ROOT%\setup.ps1"
if not exist "%PS_SCRIPT%" (
    echo [ERROR] setup.ps1 not found at "%PS_SCRIPT%".
    exit /b 1
)

set "PS_EXE="
where powershell.exe >nul 2>&1
if %ERRORLEVEL%==0 (
    set "PS_EXE=powershell.exe"
) else (
    where pwsh.exe >nul 2>&1
    if %ERRORLEVEL%==0 (
        set "PS_EXE=pwsh.exe"
    )
)

if "%PS_EXE%"=="" (
    echo [ERROR] Windows PowerShell or PowerShell 7 ^(pwsh^) is required to run ZEZEdit setup.
    pause
    exit /b 1
)

set "FIRST_ARG=%~1"
set "PS_ARGS="
if /I "%FIRST_ARG%"=="Help" set "PS_ARGS=-Help"
if /I "%FIRST_ARG%"=="Check" set "PS_ARGS=-Check"
if /I "%FIRST_ARG%"=="Install" set "PS_ARGS=-Install"
if /I "%FIRST_ARG%"=="Repair" set "PS_ARGS=-Repair"
if /I "%FIRST_ARG%"=="Diagnostics" set "PS_ARGS=-Diagnostics"
if /I "%FIRST_ARG%"=="Update" set "PS_ARGS=-Update"

if defined PS_ARGS (
    "%PS_EXE%" -NoProfile -ExecutionPolicy Bypass -File "%PS_SCRIPT%" %PS_ARGS% %2 %3 %4 %5 %6 %7 %8 %9
) else if "%FIRST_ARG%"=="" (
    "%PS_EXE%" -NoProfile -ExecutionPolicy Bypass -File "%PS_SCRIPT%" -Install
) else (
    "%PS_EXE%" -NoProfile -ExecutionPolicy Bypass -File "%PS_SCRIPT%" %*
)

set "EXIT_CODE=%ERRORLEVEL%"
if "%FIRST_ARG%"=="" (
    echo.
    if %EXIT_CODE%==0 (
        echo ZEZEdit setup finished cleanly. Run Start-ZEZEdit.bat to launch production mode ^(or start.bat for dev mode^).
    ) else (
        echo ZEZEdit setup exited with code %EXIT_CODE%. Check storage\logs\setup\ for details.
    )
    pause
)
exit /b %EXIT_CODE%
