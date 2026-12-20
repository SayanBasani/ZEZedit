# ZEZEdit 2.0 — Setup & Installation Guide

**Canonical Installer:** `D:\ZezEdit\setup.ps1`  
**Supported OS:** Windows 11 64-bit  
**Baseline:** `v2.0.0-rc.2` + Phase 1 ZEZ Setup

---

## 1. Quick Start

```powershell
cd D:\ZezEdit
.\setup.ps1 -Check
.\setup.ps1
```

### Supported Operations
- `.\setup.ps1` — Default `Core` verification/setup (never overwrites `.env`, SQLite DB, or media).
- `.\setup.ps1 -Check` — Read-only prerequisite and dependency health check.
- `.\setup.ps1 -Repair` — Repairs missing/damaged managed dependencies without touching user data.
- `.\setup.ps1 -Diagnostics` — Generates a diagnostic report under `storage\logs\setup\`.
- `.\setup.ps1 -Profile <Core|Video|AIAnalysis|Stylizer|VoiceStudio|Social> [-Yes]` — Inspects or prepares a specific profile.
- `.\setup.ps1 -Help` — Displays usage and safety guarantees.

---

## 2. Profiles & Environment Isolation

| Profile | Target | Scope & Notes |
| :--- | :--- | :--- |
| **`Core`** *(default)* | `backend/.venv`, `frontend` | Python `>=3.11` (`3.14.6` tested), Node `20+`, FastAPI, Uvicorn, Pydantic. |
| **`Video`** | System + `backend/.venv` | FFmpeg & FFprobe `6.0+` (`9.1` tested), OpenCV (`libx264`/`libx265`/Intel QSV). |
| **`AIAnalysis`** | `backend/.venv` + optional Ollama | Faster-Whisper (`ctranslate2`), optional Ollama (`http://127.0.0.1:11434`). |
| **`Stylizer`** *(optional)* | `envs/stylizer-wan` (`>=3.10,<3.13`) | Isolated future V2V runtime; requires NVIDIA CUDA GPU or opt-in Remote GPU. |
| **`VoiceStudio`** *(optional)* | `envs/voice-studio` (`>=3.10,<3.13`) | Isolated future audio stem/diarization/VC runtime; original audio preserved. |
| **`Social`** | `backend/.venv` | AES-256-GCM OAuth encryption, YouTube resumable upload, SEO engine. |

**Why Isolated `envs/` Are Used:** `backend/.venv` runs **Python 3.14.6**, whereas PyTorch/CUDA diffusion and audio stacks require Python `3.10–3.12`. Keeping them under `D:\ZezEdit\envs\` prevents dependency conflicts and protects the core editor.

---

## 3. Preservation Guarantees (Tested)

- Never overwrites an existing `.env` file (only initializes from `.env.example` if `.env` is absent).
- Never deletes, resets, or migrates `storage\db\zezedit.db`, `storage\media\`, `storage\exports\`, or `storage\backups\`.
- Never installs heavy AI dependencies into `backend\.venv`.
- Never downloads AI model weights automatically.
- Existing launch scripts (`Start-ZEZEdit.bat` / `Start-ZEZEdit.ps1` / `Stop-ZEZEdit.*`) remain unchanged and operational.

---

## 4. Troubleshooting & Known Limitations

- **Intel UHD / Integrated Graphics:** Intel UHD supports QSV video encoding but **cannot** run NVIDIA CUDA diffusion models locally. `setup.ps1` and the Setup UI explicitly report this distinction.
- **Clean-Machine Install:** Tested on the configured `D:\ZezEdit` Windows 11 environment and isolated `tmp_path` fixtures; full clean-machine Windows 11 installation remains scheduled for Phase 13.
