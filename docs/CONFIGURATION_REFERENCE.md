# ZEZEdit 2.0 — Configuration Reference Manual

This document provides a reference for runtime configuration parameters, environment variables, encryption settings, and storage paths defined in `backend/app/core/config.py` (`Settings`), `backend/app/social/config.py`, and `.env.example`.

---

## 1. Environment File (`.env`)

ZEZEdit 2.0 loads environment variables from a `.env` file located in the project root directory (`D:\ZezEdit\.env`). A template without secrets is provided at `.env.example`.

All configuration variables use the `ZEZEDIT_` prefix (`env_prefix="ZEZEDIT_"`).

---

## 2. Application, Server & Network Configuration

| Variable | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `ZEZEDIT_APP_NAME` | String | `"ZezEdit"` | Application display name. |
| `ZEZEDIT_APP_VERSION` | String | `"2.0.0-alpha.1"` | Version string returned by `/api/v1/health` and OpenAPI metadata. |
| `ZEZEDIT_ENVIRONMENT` | String | `"development"` | Runtime environment (`development`, `production`, `test`). |
| `ZEZEDIT_DEBUG` | Boolean | `false` | Enables debug mode when `true`. |
| `ZEZEDIT_API_HOST` | String | `"127.0.0.1"` | Network binding interface (loopback by default). |
| `ZEZEDIT_API_PORT` | Integer | `8000` | HTTP listening port for FastAPI / Uvicorn. |
| `ZEZEDIT_CORS_ORIGINS` | String (comma-separated) | `"http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000,http://127.0.0.1:8000"` | Allowed CORS origins. |
| `ZEZEDIT_LOG_LEVEL` | String | `"INFO"` | Logging verbosity level. |

---

## 3. Storage, Ingestion & Worker Limits

| Variable | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `ZEZEDIT_STORAGE_ROOT` | Path | `<PROJECT_ROOT>/storage` | Root directory for SQLite DB (`storage/db/zezedit.db`), media, proxies, thumbnails, analysis, shorts, exports, backups, temp, and logs. Must not point to a drive root (e.g. `D:\`). |
| `ZEZEDIT_FRONTEND_DIST_DIR` | Path | `<PROJECT_ROOT>/frontend/dist` | Built frontend SPA directory served by FastAPI. |
| `ZEZEDIT_MAX_CONCURRENT_JOBS` | Integer | `1` | Maximum concurrent background processing jobs. |
| `ZEZEDIT_FFMPEG_THREADS` | Integer | `4` | Thread budget passed to FFmpeg workers. |
| `ZEZEDIT_DEFAULT_ACCELERATION_MODE` | String | `"cpu"` | Default encoder acceleration (`"cpu"`, `"auto"`, `"qsv"`, `"nvenc"`, `"amf"`). Falls back to CPU (`libx264`/`libx265`) on hardware errors. |
| `ZEZEDIT_MAX_MEMORY_MB` | Integer | `8192` | Memory budget hint (MB). |
| `ZEZEDIT_MAX_UPLOAD_SIZE_BYTES` | Integer | `2621440000` (`2.5 GB`) | Maximum media ingestion upload size. |
| `ZEZEDIT_UPLOAD_CHUNK_SIZE_BYTES` | Integer | `1048576` (`1 MB`) | Bounded streaming upload chunk size. |
| `ZEZEDIT_MIN_DISK_FREE_BYTES` | Integer | `524288000` (`500 MB`) | Minimum required free disk headroom. |
| `ZEZEDIT_MAX_CONCURRENT_UPLOADS` | Integer | `2` | Maximum concurrent media ingestion uploads. |
| `ZEZEDIT_UPLOAD_TIMEOUT_SECONDS` | Float | `600.0` | Upload request timeout in seconds. |

---

## 4. Media Tooling & Local AI Runtime

| Variable | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `ZEZEDIT_FFMPEG_PATH` | String | `""` | Explicit path to `ffmpeg.exe`; empty auto-detects from `PATH`. |
| `ZEZEDIT_FFPROBE_PATH` | String | `""` | Explicit path to `ffprobe.exe`; empty auto-detects from `PATH`. |
| `ZEZEDIT_OLLAMA_BASE_URL` | URL | `"http://127.0.0.1:11434"` | Endpoint for local Ollama daemon. |
| `ZEZEDIT_DEFAULT_MODEL` | String | `"qwen3-vl:4b-instruct"` | Default Ollama model for semantic/SEO generation. |
| `ZEZEDIT_OLLAMA_TIMEOUT_SECONDS` | Float | `8.0` | Timeout for Ollama metadata generation before falling back to deterministic CPU generation (`zezedit-seo-v2`). |

---

## 5. Social Publishing Subsystem & AES-256-GCM Security

| Variable | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `ZEZEDIT_SOCIAL_PUBLISHING_ENABLED` | Boolean | `false` | Master switch for the isolated social subsystem. When `false`, social routes return `404` (`SOCIAL_PUBLISHING_DISABLED`). |
| `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` | String | `""` | **Required when social credentials are stored/used.** Must decode to exactly **32 bytes (256 bits)** as base64/urlsafe-base64 or 64-character hex. |
| `ZEZEDIT_SOCIAL_PUBLIC_BASE_URL` | URL | `"http://127.0.0.1:8000"` | Backend base URL used for OAuth callback redirects. |
| `ZEZEDIT_SOCIAL_FRONTEND_BASE_URL` | URL | `"http://127.0.0.1:5173"` | Frontend base URL used after OAuth completion. |
| `ZEZEDIT_SOCIAL_GOOGLE_CLIENT_ID` | String | `""` | Google Cloud OAuth 2.0 Client ID for YouTube Data API v3. |
| `ZEZEDIT_SOCIAL_GOOGLE_CLIENT_SECRET` | String | `""` | Google Cloud OAuth 2.0 Client Secret for YouTube Data API v3. |
| `ZEZEDIT_SOCIAL_META_APP_ID` | String | `""` | Meta App ID (Facebook/Instagram — externally blocked pending Meta App Review). |
| `ZEZEDIT_SOCIAL_META_APP_SECRET` | String | `""` | Meta App Secret. |
| `ZEZEDIT_SOCIAL_INSTAGRAM_APP_ID` | String | `""` | Optional Instagram-specific App ID. |
| `ZEZEDIT_SOCIAL_INSTAGRAM_APP_SECRET` | String | `""` | Optional Instagram-specific App Secret. |

### Encryption & Fail-Closed Key Handling (`backend/app/social/crypto.py`, `config.py`)

- **Cipher:** `cryptography.hazmat.primitives.ciphers.aead.AESGCM` (**AES-256-GCM**) with a fresh 96-bit `os.urandom(12)` nonce per encryption, `enc_v2:` prefix, and Associated Authenticated Data (`zezedit-social-v2|<account_id>|<platform>`).
- **Missing or Invalid Key Behavior:** `parse_master_key_256()` fails closed with HTTP `503`:
  - Empty/missing key raises `SOCIAL_ENCRYPTION_KEY_MISSING`.
  - Non-32-byte or malformed key raises `SOCIAL_ENCRYPTION_KEY_INVALID`.
- **Legacy/Tampered Ciphertext:** Plaintext or legacy `enc_v1:` values are rejected (`SOCIAL_INVALID_CREDENTIAL_FORMAT` / `SOCIAL_LEGACY_CREDENTIAL_RECONNECT_REQUIRED`), and authentication failures raise `SOCIAL_CREDENTIAL_DECRYPTION_FAILED` (`401`).
- **Key Rotation/Loss:** If `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` is changed or lost, stored tokens in `social_accounts` (`access_token_enc`, `refresh_token_enc`) cannot be decrypted and affected accounts must be reconnected via OAuth.
