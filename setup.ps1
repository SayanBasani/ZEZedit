# =====================================================================
# ZEZEdit 2.0 -- Canonical Windows Setup & Dependency Manager
# =====================================================================
[CmdletBinding()]
param(
    [switch]$Check,
    [switch]$Install,
    [switch]$Repair,
    [switch]$Update,
    [switch]$Diagnostics,
    [ValidateSet("Core", "Video", "AIAnalysis", "Stylizer", "VoiceStudio", "Social")]
    [string]$Profile = "Core",
    [switch]$SkipOptional,
    [switch]$SkipDemucs,
    [switch]$Yes,
    [switch]$Help
)

$ErrorActionPreference = "Stop"

$scriptDir = $PSScriptRoot
if (-not $scriptDir -and $MyInvocation.MyCommand.Path) {
    $scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
}
if (-not $scriptDir) {
    $scriptDir = (Get-Location).Path
}
$Root = (Resolve-Path $scriptDir).Path

function Show-SetupHelp {
    Write-Host @"
ZEZEdit 2.0 -- Canonical Setup & Dependency Manager (setup.ps1)

USAGE:
  .\setup.ps1 [options]

OPTIONS:
  -Profile <Name>   Target profile: Core (default), Video, AIAnalysis, Stylizer, VoiceStudio, Social
  -Check            Read-only prerequisite & health inspection (never modifies system or data)
  -Install          Install ALL missing internal Python packages & external system tools via winget
  -Repair           Repair missing/damaged managed dependencies & rebuild frontend safely
  -Update           Safely update managed Python/JS/winget dependencies without overwriting .env/data
  -Diagnostics      Save a full JSON diagnostic report (including tool matrix) in storage\logs\setup\
  -SkipOptional     Skip optional external tools (Ollama, Deno, Bun, Demucs) during -Install/-Repair
  -SkipDemucs       Skip optional Demucs PyTorch extra during -Install/-Repair (uses NumPy HPSS fallback)
  -Yes              Confirm optional profile environment actions without interactive prompt
  -Help             Display this help text

MANAGED TOOLS (Single-Shot Setup):
  Required system : Python 3.11+, Node.js LTS & npm, FFmpeg & FFprobe
  External tools  : Git, Ollama, Deno, Bun, yt-dlp (via winget when missing)
  Core Python     : fastapi, uvicorn, pydantic, pydantic-settings, httpx, python-multipart,
                    numpy, faster-whisper, opencv-python-headless, onnxruntime, soundfile,
                    edge-tts, kokoro-onnx (bundles espeakng-loader), yt-dlp, psutil, cryptography
  Optional Python : demucs (stems extra; pure-NumPy HPSS + center-suppression fallback built in)

SAFETY GUARANTEES:
  - Never overwrites an existing .env file
  - Never deletes or resets storage\db\zezedit.db, media, exports, or backups
  - Never auto-downloads multi-GB AI model weights (managed on-demand from Settings UI)
  - Retries transient network installs and records actionable recovery guidance on any error
"@
}

if ($Help) {
    Show-SetupHelp
    exit 0
}

$IsMutating = [bool](($Install -or $Repair -or $Update) -and -not $Check)

$LogDir = Join-Path $Root "storage\logs\setup"
if (-not (Test-Path $LogDir)) {
    New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
}
$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$LogFile = Join-Path $LogDir "setup_$Timestamp.log"

function Write-SetupLog {
    param([string]$Level, [string]$Message)
    $line = "[$(Get-Date -Format 'o')] [$Level] $Message"
    try {
        Add-Content -Path $LogFile -Value $line -Encoding UTF8
    } catch {
        # Keep running even if log file cannot be written transiently
    }
    switch ($Level) {
        "ERROR" { Write-Host $line -ForegroundColor Red }
        "WARN"  { Write-Host $line -ForegroundColor Yellow }
        "OK"    { Write-Host $line -ForegroundColor Green }
        default { Write-Host $line }
    }
}

$ToolReport = New-Object System.Collections.Generic.List[object]

function Add-ToolStatus {
    param(
        [string]$Name,
        [string]$Category,
        [bool]$Required,
        [string]$Status,
        [string]$Detail
    )
    $ToolReport.Add([PSCustomObject]@{
        name     = $Name
        category = $Category
        required = $Required
        status   = $Status
        detail   = $Detail
    }) | Out-Null
}

function Refresh-SessionPath {
    try {
        $machinePath = [Environment]::GetEnvironmentVariable("Path", "Machine")
        $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
        $parts = @()
        if ($machinePath) { $parts += $machinePath }
        if ($userPath) { $parts += $userPath }
        $extraDirs = @(
            (Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Links"),
            (Join-Path $env:LOCALAPPDATA "Programs\Ollama"),
            (Join-Path $env:USERPROFILE ".bun\bin"),
            (Join-Path $env:USERPROFILE ".deno\bin"),
            (Join-Path $Root "backend\.venv\Scripts")
        )
        # Include user Python Scripts dirs if present (e.g. yt-dlp installed globally)
        $roamingPy = Join-Path $env:APPDATA "Python"
        if (Test-Path $roamingPy) {
            Get-ChildItem -Path $roamingPy -Directory -Filter "Python*" -ErrorAction SilentlyContinue | ForEach-Object {
                $sc = Join-Path $_.FullName "Scripts"
                if (Test-Path $sc) { $extraDirs += $sc }
            }
        }
        foreach ($d in $extraDirs) {
            if ($d -and (Test-Path $d)) {
                $parts += $d
            }
        }
        $env:Path = ($parts -join ";")
    } catch {
        Write-SetupLog "WARN" "Could not refresh PATH from registry: $($_.Exception.Message)"
    }
}

function Find-Executable {
    param(
        [string]$Name,
        [string[]]$FallbackPaths = @()
    )
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd -and $cmd.Source) {
        return $cmd.Source
    }
    foreach ($p in $FallbackPaths) {
        if ($p -and (Test-Path $p)) {
            return $p
        }
    }
    return $null
}

function Invoke-ExternalCommand {
    param(
        [string]$Exe,
        [string[]]$Arguments,
        [int]$MaxAttempts = 1,
        [string]$WorkingDirectory = $Root,
        [string]$Description = "command"
    )
    $lastExit = 1
    $lastOutput = ""
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        for ($attempt = 1; $attempt -le $MaxAttempts; $attempt++) {
            Push-Location $WorkingDirectory
            try {
                if ($attempt -gt 1) {
                    Write-SetupLog "WARN" "Retrying $Description (attempt $attempt/$MaxAttempts)..."
                    Start-Sleep -Seconds ([math]::Min(6, $attempt * 2))
                }
                $outLines = & $Exe @Arguments 2>&1
                $lastExit = $LASTEXITCODE
                $lastOutput = ($outLines | Out-String).Trim()
                if ($lastExit -eq 0) {
                    return [PSCustomObject]@{ ExitCode = 0; Output = $lastOutput; Attempts = $attempt }
                }
            } catch {
                $lastExit = 1
                $lastOutput = $_.Exception.Message
            } finally {
                Pop-Location
            }
        }
    } finally {
        $ErrorActionPreference = $prevEap
    }
    return [PSCustomObject]@{ ExitCode = $lastExit; Output = $lastOutput; Attempts = $MaxAttempts }
}

$wingetExe = Find-Executable -Name "winget"

function Ensure-WingetTool {
    param(
        [string]$DisplayName,
        [string]$CommandName,
        [string]$WingetId,
        [string]$VersionArgs = "--version",
        [bool]$Required = $false,
        [string]$Category = "external",
        [string[]]$FallbackPaths = @(),
        [switch]$SkipIfOptional
    )

    $existing = Find-Executable -Name $CommandName -FallbackPaths $FallbackPaths
    if ($existing) {
        $verTxt = $existing
        try {
            $prevEap = $ErrorActionPreference
            $ErrorActionPreference = "Continue"
            $vLines = @(& $existing $VersionArgs.Split(" ") 2>&1 | ForEach-Object { "$_" })
            $ErrorActionPreference = $prevEap
            $cleanLine = $vLines | Where-Object { $_ -and ($_ -notmatch "^Warning:") -and ($_.Trim() -ne "") } | Select-Object -First 1
            if ($cleanLine) { $verTxt = "$($cleanLine.Trim()) ($existing)" }
        } catch {
            $verTxt = $existing
        }
        if ($Update -and -not $Check -and $wingetExe -and -not ($SkipIfOptional -and -not $Required)) {
            Write-SetupLog "INFO" "Checking update for $DisplayName ($WingetId)..."
            $uRes = Invoke-ExternalCommand -Exe $wingetExe -Arguments @(
                "upgrade", "--id", $WingetId, "--exact", "--silent",
                "--accept-package-agreements", "--accept-source-agreements", "--source", "winget"
            ) -MaxAttempts 1 -Description "winget upgrade $WingetId"
            if ($uRes.ExitCode -eq 0) {
                Refresh-SessionPath
                Write-SetupLog "OK" "$DisplayName updated via winget."
                Add-ToolStatus -Name $DisplayName -Category $Category -Required $Required -Status "updated" -Detail $verTxt
                return $true
            }
            # Exit code -1978335189 (0x8A15002B) = no applicable update found
            Write-SetupLog "OK" "$DisplayName already up to date / ready: $verTxt"
        } else {
            Write-SetupLog "OK" "$DisplayName verified: $verTxt"
        }
        Add-ToolStatus -Name $DisplayName -Category $Category -Required $Required -Status "ok" -Detail $verTxt
        return $true
    }

    if ($SkipIfOptional -and -not $Required) {
        Write-SetupLog "INFO" "$DisplayName skipped (-SkipOptional)."
        Add-ToolStatus -Name $DisplayName -Category $Category -Required $Required -Status "skipped" -Detail "Skipped via -SkipOptional"
        return $false
    }

    if (-not $IsMutating) {
        $lvl = if ($Required) { "ERROR" } else { "WARN" }
        Write-SetupLog $lvl "$DisplayName ($CommandName) not found. Install via: winget install --id $WingetId --exact"
        Add-ToolStatus -Name $DisplayName -Category $Category -Required $Required -Status "missing" -Detail "Missing; run setup.bat Install or winget install --id $WingetId --exact"
        return $false
    }

    if (-not $wingetExe) {
        $lvl = if ($Required) { "ERROR" } else { "WARN" }
        Write-SetupLog $lvl "winget not available to auto-install $DisplayName ($WingetId). Install manually from Microsoft Store / official site."
        Add-ToolStatus -Name $DisplayName -Category $Category -Required $Required -Status "failed" -Detail "winget unavailable"
        return $false
    }

    Write-SetupLog "INFO" "Installing $DisplayName via winget ($WingetId)..."
    $res = Invoke-ExternalCommand -Exe $wingetExe -Arguments @(
        "install", "--id", $WingetId, "--exact", "--silent",
        "--accept-package-agreements", "--accept-source-agreements", "--source", "winget"
    ) -MaxAttempts 2 -Description "winget install $WingetId"

    Refresh-SessionPath
    $after = Find-Executable -Name $CommandName -FallbackPaths $FallbackPaths
    if ($after) {
        Write-SetupLog "OK" "$DisplayName installed successfully: $after"
        Add-ToolStatus -Name $DisplayName -Category $Category -Required $Required -Status "installed" -Detail $after
        return $true
    }

    # Check common non-fatal winget return codes ("already installed, needs shell restart")
    $snippet = if ($res.Output) { ($res.Output -replace "[\r\n]+", " ").Substring(0, [math]::Min(240, ($res.Output -replace "[\r\n]+", " ").Length)) } else { "no output" }
    if ($res.ExitCode -eq 0) {
        Write-SetupLog "WARN" "$DisplayName installer succeeded (exit 0) but '$CommandName' is not yet on this shell PATH; open a new terminal after setup finishes."
        Add-ToolStatus -Name $DisplayName -Category $Category -Required $Required -Status "installed_restart_path" -Detail "Installed; restart shell for PATH"
        return $true
    }

    $lvl = if ($Required) { "ERROR" } else { "WARN" }
    Write-SetupLog $lvl "Failed to auto-install $DisplayName ($WingetId, exit=$($res.ExitCode)): $snippet. Recovery: run 'winget install --id $WingetId --exact' manually."
    Add-ToolStatus -Name $DisplayName -Category $Category -Required $Required -Status "failed" -Detail "exit=$($res.ExitCode): $snippet"
    return $false
}

Write-SetupLog "INFO" "[1/6 Checking] ZEZEdit 2.0 Setup started (Profile=$Profile, Check=$Check, Install=$Install, Repair=$Repair, Update=$Update, Diagnostics=$Diagnostics, SkipOptional=$SkipOptional, SkipDemucs=$SkipDemucs)"
Write-SetupLog "INFO" "Project root: $Root"

# Ensure current session can see user/winget tools even if shell wasn't restarted yet
Refresh-SessionPath

# 1. OS, CPU, RAM, Disk
$osInfo = Get-CimInstance -ClassName Win32_OperatingSystem -ErrorAction SilentlyContinue
$cpuInfo = Get-CimInstance -ClassName Win32_Processor -ErrorAction SilentlyContinue | Select-Object -First 1
$diskDrive = (Split-Path -Qualifier $Root).TrimEnd(":")
$diskInfo = Get-CimInstance -ClassName Win32_LogicalDisk -Filter "DeviceID='${diskDrive}:'" -ErrorAction SilentlyContinue

$osSummary = if ($osInfo) { "$($osInfo.Caption) Build $($osInfo.BuildNumber) ($($osInfo.OSArchitecture))" } else { [System.Runtime.InteropServices.RuntimeInformation]::OSDescription }
$ramGb = if ($osInfo) { [math]::Round($osInfo.TotalVisibleMemorySize / 1MB, 2) } else { 0 }
$freeGb = if ($diskInfo) { [math]::Round($diskInfo.FreeSpace / 1GB, 2) } else { 0 }
Write-SetupLog "INFO" "OS: $osSummary | CPU: $($cpuInfo.Name) | RAM: ${ramGb} GB | Free Disk (${diskDrive}:): ${freeGb} GB"
if ($diskInfo -and $freeGb -lt 2.0 -and $IsMutating) {
    Write-SetupLog "WARN" "Low disk space (${freeGb} GB free). At least 2.0 GB free is recommended for dependencies."
}

# 2. GPU & CUDA Differentiation (Never misclassify Intel UHD as CUDA)
$gpus = @(Get-CimInstance -ClassName Win32_VideoController -ErrorAction SilentlyContinue)
$nvidiaDetected = $false
foreach ($g in $gpus) {
    Write-SetupLog "INFO" "GPU Detected: $($g.Name) (Driver: $($g.DriverVersion))"
    if ($g.Name -match "NVIDIA|GeForce|RTX|GTX|Quadro|Tesla") {
        $nvidiaDetected = $true
    }
}
$nvidiaSmi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
$nvccCmd = Get-Command nvcc -ErrorAction SilentlyContinue
if (-not $nvidiaDetected) {
    Write-SetupLog "INFO" "CUDA Status: Not available (no NVIDIA GPU detected; Intel UHD/integrated GPUs do not support CUDA)."
} else {
    Write-SetupLog "INFO" "NVIDIA GPU detected | nvidia-smi=$($null -ne $nvidiaSmi) | nvcc=$($null -ne $nvccCmd)"
}

# 3. Tooling & External Runtime Checks / Single-Shot Installation
$failures = 0

$venvPy = Join-Path $Root "backend\.venv\Scripts\python.exe"
$sysPy = Get-Command python -ErrorAction SilentlyContinue
$activePy = if (Test-Path $venvPy) { $venvPy } elseif ($sysPy) { $sysPy.Source } else { $null }
if (-not $activePy -and $IsMutating -and $wingetExe) {
    Write-SetupLog "INFO" "Python 3.11+ missing; attempting auto-install via winget (Python.Python.3.12)..."
    $pyRes = Invoke-ExternalCommand -Exe $wingetExe -Arguments @(
        "install", "--id", "Python.Python.3.12", "--exact", "--silent",
        "--accept-package-agreements", "--accept-source-agreements", "--source", "winget"
    ) -MaxAttempts 2 -Description "winget install Python.Python.3.12"
    if ($pyRes.ExitCode -eq 0) {
        Refresh-SessionPath
        $sysPy = Get-Command python -ErrorAction SilentlyContinue
        if ($sysPy) { $activePy = $sysPy.Source }
    }
}

if (-not $activePy) {
    Write-SetupLog "ERROR" "Python 3.11+ not found in backend\.venv or PATH. Install Python 3.12 via: winget install --id Python.Python.3.12 --exact"
    Add-ToolStatus -Name "Python" -Category "core" -Required $true -Status "missing" -Detail "Python 3.11+ not found"
    $failures++
} else {
    $pyVer = (& $activePy -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')" 2>$null).Trim()
    $pyParts = $pyVer.Split(".")
    if ([int]$pyParts[0] -lt 3 -or ([int]$pyParts[0] -eq 3 -and [int]$pyParts[1] -lt 11)) {
        Write-SetupLog "ERROR" "Python $pyVer is unsupported for ZEZEdit core (requires >= 3.11)."
        Add-ToolStatus -Name "Python" -Category "core" -Required $true -Status "incompatible" -Detail "$pyVer ($activePy)"
        $failures++
    } else {
        Write-SetupLog "OK" "Python verified: $pyVer ($activePy)"
        Add-ToolStatus -Name "Python" -Category "core" -Required $true -Status "ok" -Detail "$pyVer ($activePy)"
    }
}

# Core & External system binaries via winget
$nodeOk = Ensure-WingetTool -DisplayName "Node.js" -CommandName "node" -WingetId "OpenJS.NodeJS.LTS" -VersionArgs "-v" -Required $true -Category "core"
$npmCmd = Find-Executable -Name "npm"
if (-not $nodeOk -or -not $npmCmd) {
    if (-not $npmCmd) {
        Write-SetupLog "ERROR" "npm not found on PATH (comes with Node.js LTS)."
        Add-ToolStatus -Name "npm" -Category "core" -Required $true -Status "missing" -Detail "npm missing"
    }
    $failures++
} else {
    $npmVer = (& $npmCmd -v 2>$null | Out-String).Trim()
    Write-SetupLog "OK" "npm verified: $npmVer ($npmCmd)"
    Add-ToolStatus -Name "npm" -Category "core" -Required $true -Status "ok" -Detail "$npmVer ($npmCmd)"
}

$ffmpegReq = ($Profile -eq "Video") -or $IsMutating
$ffmpegOk = Ensure-WingetTool -DisplayName "FFmpeg" -CommandName "ffmpeg" -WingetId "Gyan.FFmpeg" -VersionArgs "-version" -Required $ffmpegReq -Category "media"
$ffprobeOk = Ensure-WingetTool -DisplayName "FFprobe" -CommandName "ffprobe" -WingetId "Gyan.FFmpeg" -VersionArgs "-version" -Required $ffmpegReq -Category "media"
if (($Profile -eq "Video") -and (-not $ffmpegOk -or -not $ffprobeOk)) {
    $failures++
}

$ffmpegFiltersOk = @{}
$ffmpegExe = Find-Executable -Name "ffmpeg"
if ($ffmpegExe) {
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $filterListOut = (& $ffmpegExe -hide_banner -filters 2>$null | Out-String)
    $ErrorActionPreference = $prevEap
    foreach ($flt in @("loudnorm", "rubberband", "bass", "treble")) {
        $hasFlt = $filterListOut -match "\s$flt\s"
        $ffmpegFiltersOk[$flt] = $hasFlt
        if ($hasFlt) {
            Write-SetupLog "OK" "FFmpeg filter '$flt' available."
        } else {
            Write-SetupLog "WARN" "Optional FFmpeg filter '$flt' unavailable; related audio features will be disabled."
        }
    }
}

# Additional external tools (installed automatically during -Install/-Repair/-Update unless -SkipOptional)
$null = Ensure-WingetTool -DisplayName "Git" -CommandName "git" -WingetId "Git.Git" -VersionArgs "--version" -Required $false -Category "external" -SkipIfOptional:$SkipOptional
$null = Ensure-WingetTool -DisplayName "Ollama" -CommandName "ollama" -WingetId "Ollama.Ollama" -VersionArgs "--version" -Required $false -Category "external" -FallbackPaths @(
    (Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe")
) -SkipIfOptional:$SkipOptional
$null = Ensure-WingetTool -DisplayName "Deno" -CommandName "deno" -WingetId "DenoLand.Deno" -VersionArgs "--version" -Required $false -Category "external" -FallbackPaths @(
    (Join-Path $env:USERPROFILE ".deno\bin\deno.exe")
) -SkipIfOptional:$SkipOptional
$null = Ensure-WingetTool -DisplayName "Bun" -CommandName "bun" -WingetId "Oven-sh.Bun" -VersionArgs "--version" -Required $false -Category "external" -FallbackPaths @(
    (Join-Path $env:USERPROFILE ".bun\bin\bun.exe")
) -SkipIfOptional:$SkipOptional
$null = Ensure-WingetTool -DisplayName "yt-dlp (CLI)" -CommandName "yt-dlp" -WingetId "yt-dlp.yt-dlp" -VersionArgs "--version" -Required $false -Category "external" -FallbackPaths @(
    (Join-Path $Root "backend\.venv\Scripts\yt-dlp.exe")
) -SkipIfOptional:$SkipOptional

# Live Ollama reachability note (non-fatal)
try {
    $olResp = Invoke-WebRequest -Uri "http://127.0.0.1:11434/api/tags" -Method Get -TimeoutSec 2 -UseBasicParsing -ErrorAction Stop
    if ($olResp.StatusCode -eq 200) {
        Write-SetupLog "OK" "Ollama local API reachable at http://127.0.0.1:11434 (models are downloaded only on user action)."
    }
} catch {
    Write-SetupLog "INFO" "Ollama local API is not currently running (optional; falls back to CPU heuristics if offline)."
}

# Note on espeak-ng
Write-SetupLog "INFO" "espeak-ng: bundled automatically inside backend\.venv via espeakng-loader (dependency of kokoro-onnx); no system installer needed."
Add-ToolStatus -Name "espeak-ng (bundled)" -Category "tts" -Required $false -Status "bundled" -Detail "Provided via espeakng-loader (kokoro-onnx)"

# 4. Preservation-Safe Data Checks (.env & SQLite)
$envFile = Join-Path $Root ".env"
$envExample = Join-Path $Root ".env.example"
if (Test-Path $envFile) {
    Write-SetupLog "OK" "Existing .env preserved untouched."
} elseif ($IsMutating -and (Test-Path $envExample)) {
    Copy-Item $envExample $envFile
    Write-SetupLog "OK" "Initialized missing .env from .env.example"
} else {
    Write-SetupLog "INFO" ".env not present (Check/Diagnostics mode did not create one)."
}

$dbFile = Join-Path $Root "storage\db\zezedit.db"
if (Test-Path $dbFile) {
    Write-SetupLog "OK" "Existing SQLite database preserved untouched ($dbFile)."
}

# 5. Load Manifest & Validate Selected Profile
$manifestPath = Join-Path $Root "manifests\setup_profiles.json"
if (-not (Test-Path $manifestPath)) {
    Write-SetupLog "ERROR" "Manifest missing: $manifestPath"
    exit 1
}
try {
    $manifest = Get-Content $manifestPath -Raw | ConvertFrom-Json
} catch {
    Write-SetupLog "ERROR" "Failed to parse manifest JSON ($manifestPath): $($_.Exception.Message)"
    exit 1
}
$profileObj = $manifest.profiles.$Profile
if (-not $profileObj) {
    Write-SetupLog "ERROR" "Unknown profile '$Profile'."
    exit 1
}
Write-SetupLog "INFO" "Profile '$Profile': $($profileObj.description) (Target: $($profileObj.target_environment))"

# Check & Install ALL Core + Live Python Packages in backend/.venv
if ($activePy -and ($Profile -in @("Core", "Video", "AIAnalysis", "Social"))) {
    Write-SetupLog "INFO" "[2/6 Installing] Checking isolated backend\.venv and frontend dependencies..."
    if (-not (Test-Path $venvPy) -and ($Install -or $Repair) -and -not $Check) {
        Write-SetupLog "INFO" "Creating isolated backend\.venv with $activePy..."
        $vRes = Invoke-ExternalCommand -Exe $activePy -Arguments @("-m", "venv", (Join-Path $Root "backend\.venv")) -MaxAttempts 1 -Description "create backend/.venv"
        if ($vRes.ExitCode -ne 0) {
            Write-SetupLog "ERROR" "Failed to create backend\.venv: $($vRes.Output)"
            $failures++
        } else {
            $activePy = $venvPy
            # Ensure pip is healthy inside fresh venv
            $null = Invoke-ExternalCommand -Exe $activePy -Arguments @("-m", "pip", "install", "--upgrade", "pip") -MaxAttempts 2 -Description "upgrade pip"
        }
    }

    # Verify every live Python package declared in backend/pyproject.toml
    $requiredImports = "fastapi, uvicorn, pydantic, pydantic_settings, httpx, multipart, cryptography, faster_whisper, cv2, numpy, onnxruntime, soundfile, edge_tts, kokoro_onnx, yt_dlp, psutil"
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $missingPkgsOut = & $activePy -c "
import importlib
mods = [m.strip() for m in '$requiredImports'.split(',')]
missing = []
for m in mods:
    try:
        importlib.import_module(m)
    except Exception:
        missing.append(m)
if missing:
    print(','.join(missing))
    raise SystemExit(1)
" 2>&1
    $importExit = $LASTEXITCODE
    $ErrorActionPreference = $prevEap

    if ($importExit -ne 0 -or $Update) {
        $missingText = ($missingPkgsOut | Out-String).Trim()
        if ($importExit -ne 0) {
            Write-SetupLog "WARN" "Missing backend Python package(s) in ${activePy}: $missingText"
        }
        if ($IsMutating) {
            Write-SetupLog "INFO" "Installing/updating all core backend dependencies in isolated backend\.venv..."
            $pipArgs = @("-m", "pip", "install", "-e", (Join-Path $Root "backend"))
            if ($Update) { $pipArgs = @("-m", "pip", "install", "--upgrade", "-e", (Join-Path $Root "backend")) }
            $pipRes = Invoke-ExternalCommand -Exe $activePy -Arguments $pipArgs -MaxAttempts 2 -Description "pip install -e backend"
            if ($pipRes.ExitCode -ne 0) {
                $snip = if ($pipRes.Output) { ($pipRes.Output -replace "[\r\n]+", " ").Substring(0, [math]::Min(320, ($pipRes.Output -replace "[\r\n]+", " ").Length)) } else { "no output" }
                Write-SetupLog "ERROR" "Failed installing core backend dependencies (exit=$($pipRes.ExitCode)): $snip"
                Add-ToolStatus -Name "Python Core Stack" -Category "python" -Required $true -Status "failed" -Detail $snip
                $failures++
            } else {
                # Re-verify imports cleanly after install
                $prevEapV = $ErrorActionPreference
                $ErrorActionPreference = "Continue"
                & $activePy -c "import importlib; [importlib.import_module(m.strip()) for m in '$requiredImports'.split(',')]" *> $null
                $verifyExit = $LASTEXITCODE
                $ErrorActionPreference = $prevEapV
                if ($verifyExit -ne 0) {
                    Write-SetupLog "ERROR" "Core backend dependencies installed, but one or more imports still fail."
                    Add-ToolStatus -Name "Python Core Stack" -Category "python" -Required $true -Status "failed" -Detail "Post-install import check failed"
                    $failures++
                } else {
                    Write-SetupLog "OK" "Core backend Python dependencies installed and import-verified."
                    Add-ToolStatus -Name "Python Core Stack" -Category "python" -Required $true -Status "installed" -Detail "All 16 core/media/TTS packages ready"
                }
            }
        } else {
            Add-ToolStatus -Name "Python Core Stack" -Category "python" -Required $true -Status "missing" -Detail "Missing: $missingText"
            if (-not $Check) { $failures++ }
        }
    } else {
        Write-SetupLog "OK" "All 16 core/media/TTS Python packages verified in $activePy."
        Add-ToolStatus -Name "Python Core Stack" -Category "python" -Required $true -Status "ok" -Detail "All 16 packages verified"
    }

    # Optional Demucs neural stem separation (pure-NumPy HPSS fallback built in)
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & $activePy -c "import demucs" *> $null
    $demucsExit = $LASTEXITCODE
    $ErrorActionPreference = $prevEap

    if ($demucsExit -eq 0) {
        Write-SetupLog "OK" "Optional Demucs neural stem separator verified in $activePy."
        Add-ToolStatus -Name "Demucs (stems)" -Category "optional_python" -Required $false -Status "ok" -Detail "Installed in backend/.venv"
    } elseif ($SkipOptional -or $SkipDemucs) {
        Write-SetupLog "INFO" "Optional Demucs skipped (built-in NumPy HPSS + center-suppression stem separator remains active)."
        Add-ToolStatus -Name "Demucs (stems)" -Category "optional_python" -Required $false -Status "skipped" -Detail "Using built-in NumPy HPSS fallback"
    } elseif ($IsMutating) {
        if ($diskInfo -and $freeGb -lt 2.5) {
            Write-SetupLog "WARN" "Skipping optional Demucs install because free disk (${freeGb} GB) < 2.5 GB. Built-in NumPy HPSS fallback remains active."
            Add-ToolStatus -Name "Demucs (stems)" -Category "optional_python" -Required $false -Status "skipped" -Detail "Low disk space (<2.5 GB free)"
        } else {
            Write-SetupLog "INFO" "Installing optional Demucs stem separator extra (backend[stems]; includes PyTorch CPU wheel)..."
            $dRes = Invoke-ExternalCommand -Exe $activePy -Arguments @("-m", "pip", "install", "-e", "$(Join-Path $Root 'backend')[stems]") -MaxAttempts 2 -Description "pip install -e backend[stems]"
            if ($dRes.ExitCode -eq 0) {
                Write-SetupLog "OK" "Optional Demucs installed cleanly in backend\.venv."
                Add-ToolStatus -Name "Demucs (stems)" -Category "optional_python" -Required $false -Status "installed" -Detail "Installed via [stems] extra"
            } else {
                $snip = if ($dRes.Output) { ($dRes.Output -replace "[\r\n]+", " ").Substring(0, [math]::Min(240, ($dRes.Output -replace "[\r\n]+", " ").Length)) } else { "no output" }
                Write-SetupLog "WARN" "Optional Demucs install failed (non-fatal; NumPy HPSS fallback stays active): $snip"
                Add-ToolStatus -Name "Demucs (stems)" -Category "optional_python" -Required $false -Status "failed" -Detail "Non-fatal fallback active: $snip"
            }
        }
    } else {
        Write-SetupLog "WARN" "Optional Demucs not installed (built-in NumPy HPSS + center-suppression fallback is active; run setup.bat Install to add it)."
        Add-ToolStatus -Name "Demucs (stems)" -Category "optional_python" -Required $false -Status "missing" -Detail "Optional; NumPy HPSS fallback active"
    }

    # Frontend dependencies & production build
    $frontendDir = Join-Path $Root "frontend"
    $nodeModules = Join-Path $frontendDir "node_modules"
    $npmExe = Find-Executable -Name "npm"
    if (-not (Test-Path $nodeModules) -and $IsMutating -and $npmExe) {
        Write-SetupLog "INFO" "Installing frontend dependencies from package-lock.json via npm ci..."
        $npmRes = Invoke-ExternalCommand -Exe $npmExe -Arguments @("ci") -MaxAttempts 2 -WorkingDirectory $frontendDir -Description "npm ci"
        if ($npmRes.ExitCode -ne 0) {
            Write-SetupLog "WARN" "npm ci failed (exit=$($npmRes.ExitCode)); retrying with 'npm install'..."
            $npmRes = Invoke-ExternalCommand -Exe $npmExe -Arguments @("install") -MaxAttempts 1 -WorkingDirectory $frontendDir -Description "npm install"
        }
        if ($npmRes.ExitCode -ne 0) {
            Write-SetupLog "ERROR" "Frontend dependency installation failed."
            Add-ToolStatus -Name "Frontend node_modules" -Category "frontend" -Required $true -Status "failed" -Detail "npm ci/install failed"
            $failures++
        } else {
            Write-SetupLog "OK" "Frontend node_modules installed."
            Add-ToolStatus -Name "Frontend node_modules" -Category "frontend" -Required $true -Status "installed" -Detail "Installed cleanly"
        }
    }

    Write-SetupLog "INFO" "[3/6 Configuring] & [4/6 Migrating] Preserving .env and verifying frontend bundle..."
    $distIndex = Join-Path $frontendDir "dist\index.html"
    if ((Test-Path $distIndex) -and -not $Update) {
        Write-SetupLog "OK" "Frontend production build verified (frontend\dist\index.html)."
        Add-ToolStatus -Name "Frontend Build (dist)" -Category "frontend" -Required $false -Status "ok" -Detail "frontend\dist\index.html present"
    } elseif ($IsMutating -and $npmExe) {
        Write-SetupLog "INFO" "Building frontend production bundle..."
        $bRes = Invoke-ExternalCommand -Exe $npmExe -Arguments @("run", "build") -MaxAttempts 1 -WorkingDirectory $frontendDir -Description "npm run build"
        if ($bRes.ExitCode -ne 0) {
            $snip = if ($bRes.Output) { ($bRes.Output -replace "[\r\n]+", " ").Substring(0, [math]::Min(240, ($bRes.Output -replace "[\r\n]+", " ").Length)) } else { "no output" }
            Write-SetupLog "ERROR" "Frontend build failed: $snip"
            Add-ToolStatus -Name "Frontend Build (dist)" -Category "frontend" -Required $true -Status "failed" -Detail $snip
            $failures++
        } else {
            Write-SetupLog "OK" "Frontend production build completed cleanly."
            Add-ToolStatus -Name "Frontend Build (dist)" -Category "frontend" -Required $true -Status "installed" -Detail "Built frontend\dist\index.html"
        }
    } else {
        Write-SetupLog "WARN" "frontend\dist\index.html is missing; run 'npm run build' in frontend\ or use -Repair."
        Add-ToolStatus -Name "Frontend Build (dist)" -Category "frontend" -Required $false -Status "missing" -Detail "Run npm run build or setup.bat Repair"
    }
    Write-SetupLog "INFO" "[5/6 Verifying] Runtime & dependency verification complete."
}

# Optional AI Profiles: Explicit Notice, Hardware Check, and Confirmation Gate
if ($Profile -in @("Stylizer", "VoiceStudio")) {
    Write-SetupLog "INFO" "Optional AI Profile '$Profile' targets isolated env '$($profileObj.target_environment)'."
    Write-SetupLog "INFO" "Hardware notes: $($profileObj.hardware_notes)"
    Write-SetupLog "INFO" "Model weights are NOT downloaded automatically. Dependencies:"
    foreach ($dep in $profileObj.dependencies) {
        Write-SetupLog "INFO" "  - $($dep.name) [$($dep.version)] | Python $($dep.supported_python) | License: $($dep.license)"
    }
    if (-not $Check -and -not $Diagnostics) {
        if (-not $Yes) {
            $ans = Read-Host "Proceed with isolated environment check for '$Profile'? (y/N)"
            if ($ans -notin @("y", "Y", "yes", "YES")) {
                Write-SetupLog "WARN" "User declined optional profile action for '$Profile'."
                exit 0
            }
        }
        Write-SetupLog "INFO" "Isolated GPU/legacy AI profile note: heavy CUDA/Python 3.10-3.12 packages remain isolated outside backend\.venv."
    }
}

# Summary Table
Write-SetupLog "INFO" "---- Dependency Summary ----"
foreach ($item in $ToolReport) {
    $tag = $item.status.ToUpper()
    $reqTag = if ($item.required) { "REQ" } else { "OPT" }
    $lvl = if ($item.status -in @("ok", "installed", "updated", "bundled")) { "OK" } elseif ($item.status -eq "failed" -and $item.required) { "ERROR" } else { "WARN" }
    if ($item.status -eq "missing" -and $item.required) { $lvl = "ERROR" }
    Write-SetupLog $lvl ("[{0}] [{1}] {2} -> {3}" -f $reqTag, $tag, $item.name, $item.detail)
}

# 6. Diagnostics Report Generation
if ($Diagnostics) {
    $diagJsonPath = Join-Path $LogDir "diagnostics_$Timestamp.json"
    $diagPayload = @{
        generated_at        = (Get-Date -Format "o")
        project_root        = $Root
        profile             = $Profile
        os                  = $osSummary
        cpu                 = $cpuInfo.Name
        ram_gb              = $ramGb
        free_disk_gb        = $freeGb
        nvidia_gpu_detected = $nvidiaDetected
        python_active       = $activePy
        winget_available    = ($null -ne $wingetExe)
        ffmpeg_filters      = $ffmpegFiltersOk
        tool_status         = $ToolReport
        env_preserved       = (Test-Path $envFile)
        db_preserved        = (Test-Path $dbFile)
        failures            = $failures
    }
    $diagPayload | ConvertTo-Json -Depth 6 | Set-Content -Path $diagJsonPath -Encoding UTF8
    Write-SetupLog "OK" "Diagnostic report saved: $diagJsonPath"
}

if ($failures -gt 0) {
    Write-SetupLog "ERROR" "Setup completed with $failures error(s). See log: $LogFile"
    exit 1
}

Write-SetupLog "OK" "[6/6 Ready] Setup verification completed cleanly (0 errors). Log: $LogFile"
exit 0
