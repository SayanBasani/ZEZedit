# =====================================================================
# ZEZEdit 2.0 - Windows Production PowerShell Stop Script
# =====================================================================
[CmdletBinding()]
param(
    [int]$GracefulTimeoutSeconds = 5,
    [int]$Port = 8000
)

$ErrorActionPreference = "SilentlyContinue"

# 1. Resolve Workspace Root from Script Location
$scriptDir = $PSScriptRoot
if (-not $scriptDir -and $MyInvocation.MyCommand.Path) {
    $scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
}
if (-not $scriptDir) {
    $scriptDir = (Get-Location).Path
}
$root = (Resolve-Path $scriptDir).Path

$pidFile = Join-Path $root "storage\temp\zezedit.pid"
$procMetaFile = Join-Path $root "storage\temp\zezedit_process.json"

function Test-ZezEditInstallOwnership {
    param(
        [int]$ProcessId,
        [string]$ExpectedRoot
    )
    $proc = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
    if (-not $proc) { return @{ Owned = $false; Alive = $false; Reason = "Process not running"; Cmd = ""; Exe = "" } }
    $cim = Get-CimInstance Win32_Process -Filter "ProcessId = $ProcessId" -ErrorAction SilentlyContinue
    $cmd = if ($cim -and $cim.CommandLine) { [string]$cim.CommandLine } else { "" }
    $exe = if ($cim -and $cim.ExecutablePath) { [string]$cim.ExecutablePath } elseif ($proc.Path) { [string]$proc.Path } else { "" }

    $normRoot = $ExpectedRoot.TrimEnd("\").ToLowerInvariant()
    $matchesApp = ($cmd -like "*app.main:app*")
    $matchesRoot = ($exe.ToLowerInvariant().StartsWith($normRoot + "\")) -or ($cmd.ToLowerInvariant().Contains($normRoot))

    if ($matchesApp -and $matchesRoot) {
        return @{ Owned = $true; Alive = $true; Reason = "Verified ZEZEdit process for $ExpectedRoot"; Cmd = $cmd; Exe = $exe }
    }
    if ($matchesApp) {
        return @{ Owned = $false; Alive = $true; Reason = "Belongs to a different ZEZEdit installation, not '$ExpectedRoot'"; Cmd = $cmd; Exe = $exe }
    }
    return @{ Owned = $false; Alive = $true; Reason = "Unrelated process '$($proc.ProcessName)'"; Cmd = $cmd; Exe = $exe }
}

Write-Host "Stopping ZEZEdit 2.0..." -ForegroundColor Yellow

$stopped = $false
$conflict = $false
$targetPid = $null
$metaOwnedByThisInstall = $true

# 2. Inspect Process Ownership Record
if (Test-Path $procMetaFile) {
    try {
        $meta = Get-Content $procMetaFile -Raw | ConvertFrom-Json
        if ($meta.project_root -and ($meta.project_root.TrimEnd("\").ToLowerInvariant() -ne $root.TrimEnd("\").ToLowerInvariant())) {
            Write-Warning "Metadata file '$procMetaFile' references '$($meta.project_root)', not '$root'. Ignoring."
            $metaOwnedByThisInstall = $false
        } else {
            $targetPid = [int]$meta.pid
            if ($meta.port) { $Port = [int]$meta.port }
        }
    } catch {
        $targetPid = $null
    }
} elseif (Test-Path $pidFile) {
    $rawPid = Get-Content $pidFile -Raw
    $pidInt = 0
    if ([int]::TryParse($rawPid.Trim(), [ref]$pidInt)) {
        $targetPid = $pidInt
    }
}

if ($targetPid -and $metaOwnedByThisInstall) {
    $own = Test-ZezEditInstallOwnership -ProcessId $targetPid -ExpectedRoot $root
    if ($own.Alive) {
        if ($own.Owned) {
            Write-Host "Requesting graceful shutdown for ZEZEdit server (PID: $targetPid)..."
            $childPids = @(Get-CimInstance Win32_Process -Filter "ParentProcessId = $targetPid" -ErrorAction SilentlyContinue | Select-Object -ExpandProperty ProcessId)

            # Send graceful termination without /F
            & taskkill /PID $targetPid /T >$null 2>&1

            # Wait for graceful exit
            $cleanExit = $false
            for ($i = 0; $i -lt ($GracefulTimeoutSeconds * 2); $i++) {
                Start-Sleep -Milliseconds 500
                if (-not (Get-Process -Id $targetPid -ErrorAction SilentlyContinue)) {
                    $cleanExit = $true
                    break
                }
            }

            # Escalate to forceful tree kill only if refused
            if (-not $cleanExit) {
                Write-Host "Process did not exit within graceful window. Forcing termination..." -ForegroundColor Yellow
                & taskkill /PID $targetPid /T /F >$null 2>&1
                Stop-Process -Id $targetPid -Force -ErrorAction SilentlyContinue
            }

            # Terminate any snapshotted child processes owned by this installation that survived parent exit
            foreach ($childPid in $childPids) {
                if (Get-Process -Id $childPid -ErrorAction SilentlyContinue) {
                    Stop-Process -Id $childPid -Force -ErrorAction SilentlyContinue
                }
            }

            Write-Host "Successfully stopped ZEZEdit process (PID: $targetPid)" -ForegroundColor Green
            $stopped = $true
        } else {
            Write-Warning "PID $targetPid ($($own.Exe)) failed ownership check: $($own.Reason). Preserving process."
        }
    } else {
        Write-Host "Recorded process (PID: $targetPid) was not running (stale record)." -ForegroundColor Yellow
    }
    Remove-Item -Path $pidFile -Force -ErrorAction SilentlyContinue
    Remove-Item -Path $procMetaFile -Force -ErrorAction SilentlyContinue
}

# 3. Fallback: Check Port Listener (default 8000 or -Port) with strict installation ownership check
$remainingConn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Where-Object { $_.OwningProcess -gt 0 }
if ($remainingConn) {
    $owningPid = [int]$remainingConn[0].OwningProcess
    $ownPort = Test-ZezEditInstallOwnership -ProcessId $owningPid -ExpectedRoot $root
    if ($ownPort.Owned) {
        Write-Host "Stopping ZEZEdit listener on port $Port (PID: $owningPid)..."
        & taskkill /PID $owningPid /T >$null 2>&1
        Start-Sleep -Seconds 1
        if (Get-Process -Id $owningPid -ErrorAction SilentlyContinue) {
            & taskkill /PID $owningPid /T /F >$null 2>&1
            Stop-Process -Id $owningPid -Force -ErrorAction SilentlyContinue
        }
        Write-Host "Stopped ZEZEdit listener on port $Port (PID: $owningPid)" -ForegroundColor Green
        $stopped = $true
    } else {
        Write-Warning "Port $Port is open by PID $owningPid ($($ownPort.Exe)): $($ownPort.Reason). Preserving process."
        Write-Host "        To resolve: stop PID $owningPid manually or from its own installation directory." -ForegroundColor Yellow
        $conflict = $true
    }
}

if ($conflict -and -not $stopped) {
    exit 1
}
if (-not $stopped) {
    Write-Host "No active ZEZEdit instance was found." -ForegroundColor Cyan
} else {
    Write-Host "ZEZEdit has been cleanly stopped." -ForegroundColor Green
}
exit 0
