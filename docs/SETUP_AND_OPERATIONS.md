# ZEZEdit 2.0 — Setup, Configuration & Operations Guide

**Canonical Installer:** `<ZEZEDIT_ROOT>\setup.ps1` (`setup.bat` wrapper)  
**Launcher:** `<ZEZEDIT_ROOT>\Start-ZEZEdit.ps1` / `Stop-ZEZEdit.ps1`  
**Supported OS:** Windows 11 64-bit (Python `3.11+`, `3.14.6` tested; Node `20+`)

---

## 1. Installation & Setup Commands

```powershell
cd <ZEZEDIT_ROOT>
.\setup.ps1 -Check        # Read-only prerequisite & dependency health check
.\setup.ps1               # Default Core setup (never overwrites .env, DB, or media)
.\setup.ps1 -Repair       # Repair missing/damaged dependencies safely
.\setup.ps1 -Diagnostics  # Write redacted diagnostic report to storage\logs\setup\
```

### Profiles & Isolation
* **`Core` (default):** `backend\.venv` + `frontend\dist` (FastAPI, Uvicorn, Pydantic, React/Vite).
* **`Video`:** System `ffmpeg` & `ffprobe` (`9.1` tested), OpenCV (`libx264`, `libx265`, Intel QSV).
* **`AIAnalysis`:** Faster-Whisper (`ctranslate2`, 16kHz mono CPU) + optional Ollama (`http://127.0.0.1:11434`, default `qwen3-vl:4b-instruct`).
* **`Social`:** AES-256-GCM OAuth token encryption, YouTube resumable upload, Meta Graph connectors, SEO engine.
* **`VoiceStudio` (optional isolated env):** `envs/voice-studio` (`>=3.10,<3.13`) for optional audio stem/voice tools without polluting `backend\.venv`.

### Safety Guarantees
* Never overwrites an existing `.env` file.
* Never deletes, resets, or alters `storage\db\zezedit.db`, `storage\media\`, `storage\exports\`, or `storage\backups\`.
* Never downloads AI model weights automatically.
* **Intel UHD Graphics Note:** Supports Intel Quick Sync (`h264_qsv` / `hevc_qsv`) video encoding, not NVIDIA CUDA.

---

## 2. Environment Configuration Reference (`.env`)

All settings use the `ZEZEDIT_` prefix (`backend/app/core/config.py`, template in `.env.example`).

### Server & Storage
| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `ZEZEDIT_APP_VERSION` | `"2.0.0-alpha.1"` | Version reported by `/api/v1/health`. |
| `ZEZEDIT_ENVIRONMENT` | `"development"` | `development`, `production`, or `test`. |
| `ZEZEDIT_API_HOST` / `ZEZEDIT_API_PORT` | `"127.0.0.1"` / `8000` | Loopback bind address and HTTP port. |
| `ZEZEDIT_STORAGE_ROOT` | `<PROJECT_ROOT>/storage` | Root for DB, media, exports, backups, temp, and logs (drive roots rejected). |
| `ZEZEDIT_FRONTEND_DIST_DIR` | `<PROJECT_ROOT>/frontend/dist` | Built SPA directory served by FastAPI. |
| `ZEZEDIT_MAX_CONCURRENT_JOBS` | `1` | Max simultaneous heavy render/analysis jobs (prevents thermal throttling). |
| `ZEZEDIT_FFMPEG_THREADS` | `4` | `-threads` passed to FFmpeg workers (UI max `16`, API max `64`). |
| `ZEZEDIT_DEFAULT_ACCELERATION_MODE` | `"cpu"` | `cpu`, `auto`, `qsv`, `nvenc`, or `amf` (auto-falls back to CPU on errors). |
| `ZEZEDIT_MAX_MEMORY_MB` | `8192` | Soft memory budget (MB). |
| `ZEZEDIT_MAX_UPLOAD_SIZE_BYTES` | `2621440000` (`2.5 GB`) | Max upload size; streamed in `1 MB` chunks (`ZEZEDIT_UPLOAD_CHUNK_SIZE_BYTES`). |

### Media Tooling & Local AI
| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `ZEZEDIT_FFMPEG_PATH` / `ZEZEDIT_FFPROBE_PATH` | `""` (auto-detect) | Explicit binary paths if not on `PATH`. |
| `ZEZEDIT_OLLAMA_BASE_URL` | `"http://127.0.0.1:11434"` | Local Ollama endpoint. |
| `ZEZEDIT_DEFAULT_MODEL` | `"qwen3-vl:4b-instruct"` | Vision & metadata model. |
| `ZEZEDIT_OLLAMA_TIMEOUT_SECONDS` | `8.0` | Timeout before deterministic CPU fallback (`zezedit-seo-v2`). |

### Social Subsystem & Encryption
| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `ZEZEDIT_SOCIAL_PUBLISHING_ENABLED` | `false` | Master switch (`false` returns `404` on `/api/v1/social/*`). |
| `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` | `""` | **Required 256-bit (32-byte) base64 or 64-char hex key** for AES-256-GCM credential encryption (`enc_v2:`). |
| `ZEZEDIT_SOCIAL_PUBLIC_BASE_URL` | `"http://127.0.0.1:8000"` | OAuth callback base URL (Instagram publishing requires public HTTPS). |
| `ZEZEDIT_SOCIAL_FRONTEND_BASE_URL` | `"http://127.0.0.1:5173"` | Frontend redirect URL after OAuth. |
| `ZEZEDIT_SOCIAL_GOOGLE_CLIENT_ID` / `_SECRET` | `""` | Optional `.env` fallback for YouTube OAuth (can be entered in UI instead). |
| `ZEZEDIT_SOCIAL_META_APP_ID` / `_SECRET` | `""` | Optional `.env` fallback for Meta OAuth (can be entered in UI instead). |

---

## 3. Adaptive Resource Profiles & Unified Diagnostics

* **Setup & Diagnostics UI (`/setup`, `/diagnostics`):** Displays adaptive resource profiles (`auto`, `lite`, `balanced`, `performance`), verified FFmpeg filters (`loudnorm`, `rubberband`), Ollama status, SQLite `PRAGMA integrity_check` & `foreign_keys`, active/queued jobs, and expandable runtime/environment diagnostics.
* **Settings (`/settings`):** Consolidates **General** (theme + workspace/export defaults), **AI Providers** (Ollama URL, model pull/inventory, active model), **Processing & Performance** (collapsible advanced limits + GPU encoder selection), **Storage Management** (disk overview, safe temp cleanup, Clear All User Data, collapsible 10-bucket breakdown & quotas), and **Backups & Recovery** (Manual vs. Auto `pre_migration_*` / `pre_restore_*` filtering).

---

## 4. Backup, Restore & Disaster Recovery

* **Live Database:** `storage/db/zezedit.db` in SQLite `WAL` mode with foreign keys enabled (`schema_migrations` version `0049`).
* **Automatic Snapshots (`storage/backups/`):** `migrator.py` creates `pre_migration_NNNN_<timestamp>.db` before schema upgrades, and `backup_service.py` creates `backup_pre_restore_<timestamp>.db` before any restore.
* **Manual Snapshots:** Created hot via **Settings → Backups & Recovery** and verified with `PRAGMA integrity_check`.
* **Clear All User Data (`storage/services/storage.py`):** Clears user media, proxies, thumbnails, analysis, characters, timelines, shorts, exports, temp files, and user tables (`projects`, `media_assets`, `jobs`, `exports`, `social_accounts`, etc.) while **preserving** code, `.venv`, `node_modules`, `.env`, `storage/backups/`, `schema_migrations`, and `app_settings`.

> [!IMPORTANT]
> Always back up `storage/db/zezedit.db`, `storage/` media directories, and `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` (`.env`) together. Losing or changing the encryption key makes stored `social_accounts` tokens undecryptable and requires reconnecting accounts via OAuth.
