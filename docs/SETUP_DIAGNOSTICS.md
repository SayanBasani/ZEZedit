# ZEZEdit 2.0 — Setup Diagnostics & API Reference

**API Prefix:** `/api/v1/setup` (read-only inspection endpoints)  
**UI Workspace:** Sidebar → **System → ZEZ Setup** (`SetupDiagnosticsView`)

---

## 1. Read-Only Diagnostics Endpoints

| Endpoint | Method | Purpose |
| :--- | :---: | :--- |
| `/api/v1/setup/diagnostics` | `GET` | Dynamic OS, CPU, RAM, disk, Python/Node/FFmpeg/Git versions, GPU/CUDA capability differentiation, DB integrity (`mode=ro`), `.env` presence, and recent `storage/logs/setup/` filenames. |
| `/api/v1/setup/dependencies?profile=...` | `GET` | Pinned dependency checks from `manifests/setup_profiles.json` (`ok`, `missing`, `mismatch`, `optional_missing`, `unverified`). Rejects unknown profiles with HTTP `400`. |
| `/api/v1/setup/environments` | `GET` | Status of isolated optional AI environments under `envs/` (`stylizer-wan`, `stylizer-alternative`, `voice-studio`). |
| `/api/v1/setup/profiles` | `GET` | Full profile metadata, hardware notes, and dependency lists. |

**Security Boundary:** No arbitrary shell execution or unrestricted package-install endpoint is exposed over HTTP. All subprocess checks in `EnvironmentManager` validate executable paths inside `envs/` or `backend/.venv`, use `shell=False` with structured `argv`, enforce timeouts, strip `ZEZEDIT_SOCIAL_*`/secret env vars, and redact secrets from logs.

---

## 2. Diagnostic Report Contents

Exporting or copying the JSON report from **ZEZ Setup** includes:
- OS, CPU, RAM, disk, runtime versions, GPU/CUDA capability flags, and `PRAGMA integrity_check` boolean.
- Profile, environment, and dependency status tables.
- **Excluded:** `.env` values, API keys, OAuth access/refresh tokens, user media, and database rows are never included.
