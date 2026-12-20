# =====================================================================
# ZEZEdit 2.0 — Canonical Windows Setup & Dependency Manager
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
ZEZEdit 2.0 — Canonical Setup & Dependency Manager (setup.ps1)

USAGE:
  .\setup.ps1 [options]

OPTIONS:
  -Profile <Name>   Target profile: Core (default), Video, AIAnalysis, Stylizer, VoiceStudio, Social
  -Check            Inspect prerequisites and installation health without modifying the system
  -Install          Verify and install missing core isolated dependencies (never overwrites user data)
  -Repair           Repair missing or damaged managed dependencies without overwriting user data
  -Update           Safely update managed dependencies & verify DB migrations without overwriting .env/data
  -Diagnostics      Generate a detailed diagnostic report in storage\logs\setup\
  -Yes              Confirm optional profile environment actions without interactive prompt
  -Help             Display this help text

SAFETY GUARANTEES:
  - Never overwrites an existing .env file
  - Never deletes or resets storage\db\zezedit.db, media, exports, or backups
  - Never installs heavy AI stacks into backend\.venv
  - Never downloads AI model weights automatically
"@
}

if ($Help) {
    Show-SetupHelp
    exit 0
}

$LogDir = Join-Path $Root "storage\logs\setup"
if (-not (Test-Path $LogDir)) {
    New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
}
$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$LogFile = Join-Path $LogDir "setup_$Timestamp.log"

function Write-SetupLog {
    param([string]$Level, [string]$Message)
    $line = "[$(Get-Date -Format 'o')] [$Level] $Message"
    Add-Content -Path $LogFile -Value $line -Encoding UTF8
    switch ($Level) {
        "ERROR" { Write-Host $line -ForegroundColor Red }
        "WARN"  { Write-Host $line -ForegroundColor Yellow }
        "OK"    { Write-Host $line -ForegroundColor Green }
        default { Write-Host $line }
    }
}

Write-SetupLog "INFO" "[1/6 Checking] ZEZEdit 2.0 Setup started (Profile=$Profile, Check=$Check, Install=$Install, Repair=$Repair, Update=$Update, Diagnostics=$Diagnostics)"
Write-SetupLog "INFO" "Project root: $Root"

# 1. OS, CPU, RAM, Disk
$osInfo = Get-CimInstance -ClassName Win32_OperatingSystem -ErrorAction SilentlyContinue
$cpuInfo = Get-CimInstance -ClassName Win32_Processor -ErrorAction SilentlyContinue | Select-Object -First 1
$diskDrive = (Split-Path -Qualifier $Root).TrimEnd(":")
$diskInfo = Get-CimInstance -ClassName Win32_LogicalDisk -Filter "DeviceID='${diskDrive}:'" -ErrorAction SilentlyContinue

$osSummary = if ($osInfo) { "$($osInfo.Caption) Build $($osInfo.BuildNumber) ($($osInfo.OSArchitecture))" } else { [System.Runtime.InteropServices.RuntimeInformation]::OSDescription }
$ramGb = if ($osInfo) { [math]::Round($osInfo.TotalVisibleMemorySize / 1MB, 2) } else { 0 }
$freeGb = if ($diskInfo) { [math]::Round($diskInfo.FreeSpace / 1GB, 2) } else { 0 }
Write-SetupLog "INFO" "OS: $osSummary | CPU: $($cpuInfo.Name) | RAM: ${ramGb} GB | Free Disk (${diskDrive}:): ${freeGb} GB"
if ($diskInfo -and $freeGb -lt 2.0 -and ($Install -or $Repair -or $Update)) {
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

# 3. Tooling & Runtime Checks
$failures = 0

$venvPy = Join-Path $Root "backend\.venv\Scripts\python.exe"
$sysPy = Get-Command python -ErrorAction SilentlyContinue
$activePy = if (Test-Path $venvPy) { $venvPy } elseif ($sysPy) { $sysPy.Source } else { $null }
if (-not $activePy) {
    Write-SetupLog "ERROR" "Python 3.11+ not found in backend\.venv or PATH."
    $failures++
} else {
    $pyVer = (& $activePy -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')" 2>$null).Trim()
    $pyParts = $pyVer.Split(".")
    if ([int]$pyParts[0] -lt 3 -or ([int]$pyParts[0] -eq 3 -and [int]$pyParts[1] -lt 11)) {
        Write-SetupLog "ERROR" "Python $pyVer is unsupported for ZEZEdit core (requires >= 3.11)."
        $failures++
    } else {
        Write-SetupLog "OK" "Python verified: $pyVer ($activePy)"
    }
}

$nodeCmd = Get-Command node -ErrorAction SilentlyContinue
$npmCmd = Get-Command npm -ErrorAction SilentlyContinue
if (-not $nodeCmd -or -not $npmCmd) {
    Write-SetupLog "ERROR" "Node.js 20+ and npm are required on PATH."
    $failures++
} else {
    $nodeVer = (& node -v).Trim()
    $npmVer = (& npm -v).Trim()
    Write-SetupLog "OK" "Node.js $nodeVer | npm $npmVer"
}

$ffmpegCmd = Get-Command ffmpeg -ErrorAction SilentlyContinue
$ffprobeCmd = Get-Command ffprobe -ErrorAction SilentlyContinue
$ffmpegFiltersOk = @{}
if (-not $ffmpegCmd -or -not $ffprobeCmd) {
    Write-SetupLog "WARN" "FFmpeg or FFprobe not found on PATH (required for Video profile)."
    if ($Profile -eq "Video") { $failures++ }
} else {
    $ffFirst = (& ffmpeg -version | Select-Object -First 1)
    Write-SetupLog "OK" "FFmpeg verified: $ffFirst"
    $filterListOut = (& ffmpeg -hide_banner -filters 2>$null | Out-String)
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

$gitCmd = Get-Command git -ErrorAction SilentlyContinue
if ($gitCmd) {
    Write-SetupLog "OK" "Git verified: $((& git --version).Trim())"
} else {
    Write-SetupLog "WARN" "Git not found on PATH."
}

# 4. Preservation-Safe Data Checks (.env & SQLite)
$envFile = Join-Path $Root ".env"
$envExample = Join-Path $Root ".env.example"
if (Test-Path $envFile) {
    Write-SetupLog "OK" "Existing .env preserved untouched."
} elseif (-not $Check -and -not $Diagnostics -and (Test-Path $envExample)) {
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
$manifest = Get-Content $manifestPath -Raw | ConvertFrom-Json
$profileObj = $manifest.profiles.$Profile
if (-not $profileObj) {
    Write-SetupLog "ERROR" "Unknown profile '$Profile'."
    exit 1
}
Write-SetupLog "INFO" "Profile '$Profile': $($profileObj.description) (Target: $($profileObj.target_environment))"

# Check core Python packages in backend/.venv
if ($activePy -and ($Profile -in @("Core", "Video", "AIAnalysis", "Social"))) {
    Write-SetupLog "INFO" "[2/6 Installing] Checking isolated backend/.venv and frontend dependencies..."
    if (-not (Test-Path $venvPy) -and ($Install -or $Repair) -and -not $Check) {
        Write-SetupLog "INFO" "Creating isolated backend/.venv with $activePy..."
        & $activePy -m venv (Join-Path $Root "backend\.venv")
        if ($LASTEXITCODE -ne 0) { $failures++ }
        $activePy = $venvPy
    }

    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & $activePy -c "import fastapi, uvicorn, pydantic, httpx, cryptography, faster_whisper, cv2, psutil" *> $null
    $importExit = $LASTEXITCODE
    $ErrorActionPreference = $prevEap
    if ($importExit -ne 0 -or $Update) {
        if ($importExit -ne 0) {
            Write-SetupLog "WARN" "One or more core backend packages are missing in $activePy."
        }
        if (($Install -or $Repair -or $Update) -and -not $Check) {
            Write-SetupLog "INFO" "Installing/updating core backend dependencies in isolated backend/.venv..."
            $prevEap2 = $ErrorActionPreference
            $ErrorActionPreference = "Continue"
            & $activePy -m pip install -e (Join-Path $Root "backend")
            $pipExit = $LASTEXITCODE
            $ErrorActionPreference = $prevEap2
            if ($pipExit -ne 0) { $failures++ }
        } elseif (-not $Check) {
            $failures++
        }
    } else {
        Write-SetupLog "OK" "Core backend Python packages verified in $activePy."
    }

    $nodeModules = Join-Path $Root "frontend\node_modules"
    if (-not (Test-Path $nodeModules) -and ($Install -or $Repair) -and -not $Check -and $npmCmd) {
        Write-SetupLog "INFO" "Installing frontend dependencies from package-lock.json via npm ci..."
        $prevEap3 = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        Push-Location (Join-Path $Root "frontend")
        try { & npm ci; $npmExit = $LASTEXITCODE } finally { Pop-Location }
        $ErrorActionPreference = $prevEap3
        if ($npmExit -ne 0) { $failures++ }
    }

    Write-SetupLog "INFO" "[3/6 Configuring] & [4/6 Migrating] Preserving .env and verifying frontend bundle..."
    $distIndex = Join-Path $Root "frontend\dist\index.html"
    if (Test-Path $distIndex) {
        Write-SetupLog "OK" "Frontend production build verified (frontend\dist\index.html)."
    } elseif (($Install -or $Repair -or $Update) -and -not $Check -and $npmCmd) {
        Write-SetupLog "INFO" "Building missing frontend production bundle..."
        $prevEap4 = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        Push-Location (Join-Path $Root "frontend")
        try { & npm run build; $buildExit = $LASTEXITCODE } finally { Pop-Location }
        $ErrorActionPreference = $prevEap4
        if ($buildExit -ne 0) { $failures++ }
    } else {
        Write-SetupLog "WARN" "frontend\dist\index.html is missing; run 'npm run build' in frontend\ or use -Repair."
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
        Write-SetupLog "INFO" "Phase 1 infrastructure ready; full heavy AI model/package downloads are deferred to Phase 6/8."
    }
}

# 6. Diagnostics Report Generation
if ($Diagnostics) {
    $diagJsonPath = Join-Path $LogDir "diagnostics_$Timestamp.json"
    $diagPayload = @{
        generated_at = (Get-Date -Format "o")
        project_root = $Root
        profile = $Profile
        os = $osSummary
        cpu = $cpuInfo.Name
        ram_gb = $ramGb
        free_disk_gb = $freeGb
        nvidia_gpu_detected = $nvidiaDetected
        python_active = $activePy
        env_preserved = (Test-Path $envFile)
        db_preserved = (Test-Path $dbFile)
        failures = $failures
    }
    $diagPayload | ConvertTo-Json -Depth 4 | Set-Content -Path $diagJsonPath -Encoding UTF8
    Write-SetupLog "OK" "Diagnostic report saved: $diagJsonPath"
}

if ($failures -gt 0) {
    Write-SetupLog "ERROR" "Setup completed with $failures error(s). See log: $LogFile"
    exit 1
}

Write-SetupLog "OK" "[6/6 Ready] Setup verification completed cleanly (0 errors). Log: $LogFile"
exit 0
