# ZEZEdit 2.0 — One-Click Setup & Maintenance Design

**Phase:** 13 (Architecture Rebaseline)  
**Baseline:** `feat/bulk-media-social-publishing` @ `918311a8359ab6388fdf6b3bda3528055468aaa4`

---

## 1. User Experience Goal

A new user clones or downloads ZEZEdit, opens the root folder, and double-clicks **`setup.bat`** (Windows) — or runs `./setup.ps1` in PowerShell — without manually hunting for Python packages, FFmpeg binaries, or database commands.

### Existing Foundation to Reuse
- `setup.ps1` (259 lines): Already implements OS/CPU/RAM/disk/GPU detection, `-Check`, `-Repair`, `-Diagnostics`, `-Profile`, `-Yes`, secret-safe logging (`storage/logs/setup/`), and `.env`/`zezedit.db` preservation.
- `manifests/setup_profiles.json` (285 lines): Defines `Core`, `Video`, `AIAnalysis`, `Stylizer`, `VoiceStudio`, and `Social` profiles.
- `backend/app/services/setup_service.py` & `frontend/src/features/setup/SetupDiagnosticsView.tsx`: Provide live in-app diagnostics and profile inspection.

---

## 2. Entry Points & Setup Lifecycle

### Entry Points (Implemented in Phase 15)
1. **`setup.bat` (Windows Double-Click Wrapper):**
   - Launches PowerShell with `-ExecutionPolicy Bypass -File "%~dp0setup.ps1"`, maps `Check`/`Install`/`Repair`/`Diagnostics`/`Update`, preserves `%ERRORLEVEL%`, and pauses on interactive double-click.
2. **`start.bat` (Windows One-Click App Launcher):**
   - Verifies `backend\.venv` and `frontend\node_modules`, prevents duplicate listeners on ports `8000`/`5173`, launches backend + frontend, opens `http://127.0.0.1:5173`, and stops launched processes on exit (supports `--check`).
3. **`setup.ps1` (Canonical Orchestrator):**
   - Supports `-Check`, `-Install`, `-Repair`, `-Update`, `-Diagnostics`, `-Profile <Name>`, and `-Yes` with 6-stage logging (`[1/6 Checking]` → `[6/6 Ready]`) and FFmpeg filter verification (`loudnorm`, `rubberband`, `bass`, `treble`).

### Setup Lifecycle States
```mermaid
stateDiagram-v2
  [*] --> Checking: Detect OS, Python, Node, FFmpeg, GPU, .env, DB
  Checking --> Installing: Missing/outdated managed deps (with user consent)
  Checking --> Configuring: Core deps already satisfied
  Installing --> Configuring: Venv + npm + optional tools ready
  Configuring --> Migrating: Ensure .env (never overwrite) & storage buckets
  Migrating --> Verifying: Run SQLite migrations & backup pre-upgrade
  Verifying --> Ready: Health probe + FFmpeg/Python/Frontend build check pass
  Checking --> Failed: Missing unrecoverable prerequisite (e.g. unsupported OS)
  Installing --> PartialSetup: Interrupted / network error (resumable)
  Failed --> Checking: User fixes prerequisite & re-runs
  PartialSetup --> Installing: Safe idempotent retry
```

---

## 3. Five-Tier Dependency Classification

| Tier | Examples | Auto-Install Policy | Isolation & Storage |
| :--- | :--- | :--- | :--- |
| **1. Core Required** | Python `3.11–3.14`, Node.js `20+`, `backend/.venv` (`fastapi`, `uvicorn`, `pydantic`, `httpx`, `cryptography`), `frontend/node_modules`, FFmpeg & FFprobe `6.0+` | Installed/verified during `Core` setup (detects existing compatible installs first; winget/official zip fallback for FFmpeg if absent). | `backend/.venv/` & `frontend/node_modules/` (never global `pip install`). |
| **2. Optional Feature** | `opencv-python-headless`, `faster-whisper`, `psutil` | Included in `Video` / `AIAnalysis` profiles; lightweight CPU wheels. | `backend/.venv/`. |
| **3. Optional AI Engines** | `onnxruntime` / `openvino` (CPU/iGPU), `torch` + CUDA (`Stylizer` / `VoiceStudio`) | **Opt-in only** via `-Profile Stylizer` or in-app Setup Manager; checks GPU/RAM compatibility first. | Isolated `envs/stylizer-onnx/`, `envs/stylizer-wan/`, `envs/voice-studio/` (Python `3.10–3.12` where required). |
| **4. Optional Model Weights** | Whisper `tiny`/`base`, `Wan2.1-VACE-1.3B` (~19–32 GB), `Demucs`, `Seed-VC`, ONNX style models | **Never auto-downloaded.** Requires explicit user confirmation showing exact disk size, RAM/VRAM need, and license. | `storage/models/` or verified HuggingFace cache; SHA-256 verified against `manifests/models.json`. |
| **5. External Services & Credentials** | Ollama (`127.0.0.1:11434`), YouTube OAuth, Meta Facebook/Instagram App ID/Secret | Never bundled; setup checks reachability/configuration and guides user without touching `.env` secrets. | `.env` + AES-256-GCM encrypted SQLite credential store. |

### Ollama Distinction Policy
Setup explicitly separates:
1. **Binary Installed:** Is `ollama` present on the machine?
2. **Service Reachable:** Is `http://127.0.0.1:11434` responding?
3. **Model Present & Verified:** Is `qwen3-vl:4b-instruct` (or configured model) pulled, and does a minimal inference call succeed?
Setup **never** downloads multi-GB Ollama models without displaying disk/RAM requirements and obtaining explicit confirmation.

---

## 4. Safety, Isolation & Supply-Chain Guarantees

1. **Idempotent & Non-Destructive:**
   - Never overwrites `.env` (only creates `.env` from `.env.example` if `.env` does not exist).
   - Never deletes or resets `storage/db/zezedit.db`, `storage/media/`, `storage/exports/`, or `storage/backups/`.
   - Creates a timestamped DB backup before running schema migrations during upgrades.
2. **No Global Pollution:**
   - Avoids modifying system-wide `PATH` unnecessarily (prefers local tool discovery or app-local bin paths recorded in `.env` / settings).
   - Never installs Python packages into system/global Python; always uses `backend/.venv` or `envs/<profile>`.
3. **Supply-Chain & Checksum Verification:**
   - Pin or bound versions in `backend/pyproject.toml`, `frontend/package-lock.json`, and `manifests/setup_profiles.json`.
   - Verify SHA-256 checksums for downloaded model weights and portable tool archives (`FFmpeg`) against `manifests/models.json` / trusted release digests.
4. **Admin Privileges & Recovery:**
   - Standard setup (`venv`, `npm ci`, SQLite migrations) runs **without** Administrator privileges.
   - Only if `winget`/system runtime installation requires elevation does `setup.ps1` prompt and explain *why* elevation is needed, offering a non-admin portable ZIP alternative.
   - Interrupted installs write stage checkpoints to `storage/logs/setup/state.json` so re-running resumes safely.
