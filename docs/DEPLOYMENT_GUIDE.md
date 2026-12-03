# ZEZEdit 2.0 — Deployment & Operations Guide

This guide describes how to install, configure, launch, and verify ZEZEdit 2.0 on Windows 11.

> [!NOTE]
> **Environment Verification Scope:** All runtime checks were verified on the configured `D:\ZezEdit` Windows 11 environment. A clean-machine installation from scratch has **not** yet been tested.

---

## 1. System & Software Prerequisites

- **Operating System:** Windows 11 64-bit
- **RAM:** 16 GB+ recommended (1–2 GB full end-to-end media processing has not been verified under tight RAM limits)
- **Python:** 3.11+ (verified on Python `3.14.6`)
- **Node.js & npm:** Node 20+ (verified on Node `v24.18.1`)
- **FFmpeg & FFprobe:** Static build on `PATH` (verified on `ffmpeg version 9.1-full_build-www.gyan.dev`)
- **Local AI Daemon (Optional):** Ollama (`http://127.0.0.1:11434`, model `qwen3-vl:4b-instruct`). When Ollama is offline or unavailable, ZEZEdit falls back to deterministic CPU generation (`zezedit-seo-v2`).

---

## 2. Setup Steps

### Step 1: Python Virtual Environment (`backend/.venv`)
```powershell
cd D:\ZezEdit\backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\pip.exe install -e ".[dev]"
```

### Step 2: Frontend Dependencies & Build (`frontend/dist`)
```powershell
cd D:\ZezEdit\frontend
npm install
npm run build
```

### Step 3: Environment Configuration (`.env`)
In `D:\ZezEdit`:
```powershell
Copy-Item .env.example .env
```
Configure `.env` (never commit `.env` to Git):
1. Set `ZEZEDIT_STORAGE_ROOT=D:\ZezEdit\storage` (never point to a drive root).
2. To enable YouTube publishing (`ZEZEDIT_SOCIAL_PUBLISHING_ENABLED=true`):
   - Generate a 256-bit (32-byte) key for `ZEZEDIT_SOCIAL_ENCRYPTION_KEY`:
     ```powershell
     & "D:\ZezEdit\backend\.venv\Scripts\python.exe" -c "import os, base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
     ```
   - Set `ZEZEDIT_SOCIAL_GOOGLE_CLIENT_ID` and `ZEZEDIT_SOCIAL_GOOGLE_CLIENT_SECRET`.
   - Set `ZEZEDIT_SOCIAL_PUBLIC_BASE_URL=http://127.0.0.1:8000` and `ZEZEDIT_SOCIAL_FRONTEND_BASE_URL=http://127.0.0.1:5173`.

---

## 3. Database Initialization & Startup

On startup, `backend/app/main.py` initializes SQLite at `<ZEZEDIT_STORAGE_ROOT>/db/zezedit.db` in WAL mode and applies forward-only migrations `0001` through `0040`.

### Launch Commands
- **One-click launcher:** `D:\ZezEdit\Start-ZEZEdit.bat` or `.\Start-ZEZEdit.ps1 -Port 8000`
- **Backend (manual):**
  ```powershell
  cd D:\ZezEdit\backend
  .\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000
  ```
- **Frontend dev server (optional):**
  ```powershell
  cd D:\ZezEdit\frontend
  npm run dev -- --host 127.0.0.1 --port 5173
  ```

---

## 4. Health Verification (`/api/v1/health`)

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/health" | ConvertTo-Json -Depth 4
```

**Expected Shape (`backend/app/api/v1/health.py` & `core/config.py`):**
```json
{
  "status": "healthy",
  "app_name": "ZezEdit",
  "app_version": "2.0.0-alpha.1",
  "environment": "development",
  "database": {
    "connected": true,
    "journal_mode": "wal",
    "integrity_valid": true,
    "current_migration": "0040"
  },
  "storage": {
    "writable": true,
    "buckets_ready": true
  },
  "ffmpeg": {
    "available": true,
    "version": "9.1-full_build-www.gyan.dev"
  },
  "ollama": {
    "reachable": false,
    "connection_state": "offline",
    "fallback_active": true,
    "actual_processing_path": "deterministic_v2 (CPU)"
  }
}
```
*(When Ollama is running locally with `qwen3-vl:4b-instruct`, `ollama.reachable` is `true`, `connection_state` is `"connected"`, and `fallback_active` is `false`.)*
