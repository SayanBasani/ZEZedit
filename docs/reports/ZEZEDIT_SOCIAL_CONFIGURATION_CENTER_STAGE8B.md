# ZEZEDIT 2.0 — STAGE 8B ENGINEERING REPORT
# SOCIAL PLATFORM CONFIGURATION CENTER & CREDENTIAL MANAGEMENT

**Date:** 2026-11-26  
**Subsystem:** `backend/app/social/` and `frontend/src/features/social/`  
**Git Branch:** `feat/bulk-media-social-publishing`  
**RC1 Baseline:** `abc2594a2454cd2a1c6f8886c401af00ce4fb619` (`v2.0.0-rc.1`)  
**Current Migration Version:** `0037`

---

## 1. Executive Summary

Stage 8B delivers a comprehensive, enterprise-grade **Social Platform Configuration Center** inside ZEZEdit at `/social/settings`. Application administrators can now configure, inspect, test, toggle, and manage developer application credentials for Google/YouTube and Meta (Instagram & Facebook) directly in the UI without manually modifying `.env` files.

All credentials stored in the database are encrypted at rest using AES-256-GCM. Secret values are never returned to the frontend or written to logs. The system adheres to a strict precedence policy (**Database > Environment `.env` > None**), provides an automated conflict-aware `.env` credential import workflow, protects existing secrets when updating configuration, checks dependent account impact before credential removal, and presents permanent step-by-step developer setup guides.

---

## 2. Architecture & Database Design

### 2.1 Additive Database Migration (`0037_social_platform_credentials.sql`)

Migration `0037` was executed against SQLite (`storage/db/zezedit.db`). The schema introduces the `social_platform_app_credentials` table:

```sql
CREATE TABLE IF NOT EXISTS social_platform_app_credentials (
    platform TEXT PRIMARY KEY CHECK (platform IN ('youtube', 'meta')),
    client_id_enc BLOB NOT NULL,
    client_secret_enc BLOB NOT NULL,
    app_slug TEXT,
    is_enabled INTEGER NOT NULL DEFAULT 1,
    source TEXT NOT NULL DEFAULT 'db',
    validation_status TEXT NOT NULL DEFAULT 'untested',
    last_validated_at TEXT,
    validation_error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_social_platform_app_creds_enabled
ON social_platform_app_credentials(platform, is_enabled);
```

### 2.2 Domain Service & Repository Layer

- **`SocialPlatformConfigRepository` (`backend/app/social/configuration.py`):**
  - Encapsulates database operations for platform credentials.
  - Performs AES-256-GCM encryption before writing `client_id_enc` and `client_secret_enc`.
  - Performs decryption using `SocialCredentialCipher` when reading active credentials.
  - Exposes masked representation (`***...last4`) for UI display without exposing plaintext.
  - Implements dependent account impact assessment (`get_removal_impact`) checking active accounts across YouTube, Instagram, and Facebook.
- **`SocialConfigurationService` (`backend/app/social/configuration.py`):**
  - Manages credential lifecycle: `save_credentials`, `toggle_platform`, `remove_credentials`, `validate_platform`, `import_from_env`.
  - Enforces secret preservation: if `client_secret` is omitted or empty during an update, the existing encrypted secret is preserved.
  - Detects `.env` import candidates and flags existing DB records as conflicts requiring explicit overwrite confirmation.
  - Provides platform setup guides with required redirect URIs, OAuth scopes, and setup steps.

---

## 3. Credential Resolution & Precedence Engine

The OAuth resolution engine (`SocialOAuthManager._resolve_creds` in `backend/app/social/oauth.py`) enforces strict precedence:

1. **Explicit Disable Gate:** If a database credential record exists and `is_enabled` is `0`, OAuth authorization is immediately blocked with `SOCIAL_PLATFORM_DISABLED` error. Even if `.env` contains valid credentials, the administrative disable toggle takes precedence.
2. **Database Record (Precedence 1):** If an enabled database record exists, its decrypted `client_id` and `client_secret` are used.
3. **Environment `.env` (Precedence 2):** If no database record exists, the engine falls back to `ZEZEDIT_SOCIAL_GOOGLE_CLIENT_ID` / `ZEZEDIT_SOCIAL_GOOGLE_CLIENT_SECRET` (for YouTube) or `ZEZEDIT_SOCIAL_META_APP_ID` / `ZEZEDIT_SOCIAL_META_APP_SECRET` (for Meta).
4. **Fails Closed:** If neither DB nor `.env` credentials exist, the system raises `OAuthConfigurationError(PLATFORM_CREDENTIALS_MISSING)`.

---

## 4. REST API Endpoints

Mounted under `/api/v1/social/configuration/`:

| Method | Path | Description |
|---|---|---|
| `GET` | `/status` | Full Configuration Center status, platform health, and `.env` presence |
| `POST` | `/credentials` | Add or update platform credentials (encrypts with AES-256-GCM) |
| `POST` | `/toggle` | Enable or disable platform integration |
| `POST` | `/validate` | Validate credentials format and redirect URI compatibility |
| `GET` | `/removal-impact/{platform}` | Check dependent connected accounts before deletion |
| `POST` | `/remove` | Remove stored credentials (requires confirmation if dependent accounts exist) |
| `GET` | `/import-preview` | Preview `.env` credentials available for import and detect conflicts |
| `POST` | `/import-env` | Safely import `.env` credentials into encrypted DB storage |
| `GET` | `/guides/{platform}` | Retrieve embedded setup instructions and documentation |

---

## 5. Frontend Configuration Center UI

Built in `frontend/src/features/social/SocialConfigurationCenter.tsx`:

- **Route & Navigation:** Navigable at `/social/settings`. Added to sidebar navigation, breadcrumbs, and linked via a prominent "Developer Settings" button in `SocialAccountsPage.tsx`.
- **Section A — Platform Configuration Cards:**
  - Dedicated cards for **Google / YouTube** and **Meta (Instagram & Facebook)**.
  - Displays configuration status (`Configured (Database)`, `Configured (.env)`, or `Not Configured`).
  - Displays masked Client ID/App ID, active toggle switch, validation status, and action buttons (**Edit**, **Validate**, **Delete**).
- **Section B — Configuration Health Status Banner:**
  - Non-sensitive operational overview showing Encryption Key status, Public HTTPS Base URL, Callback URL, and Feature Flag state.
- **Section C — Embedded Step-by-Step Setup Guides:**
  - Tabbed guides for Google Cloud Console and Meta Developer Portal.
  - One-click copy buttons for authorized redirect URIs and required scopes.
  - App Review and account type checklists.
- **Modals:**
  - **Edit Modal:** Form with helper tooltips; allows updating Client ID and Secret (explicitly stating that leaving the secret empty keeps the existing encrypted secret).
  - **Delete Modal:** Fetches live impact assessment and lists affected connected accounts before requiring confirmation.
  - **.env Import Modal:** Lists detected environment credentials, shows conflict status, and provides an overwrite toggle.

---

## 6. Verification & Quality Gates

### 6.1 Backend Automated Test Suite
- **Configuration Center Tests (`tests/test_social_stage8b_configuration.py`):** 7/7 PASSED.
  - `test_credential_encryption_at_rest_and_no_plaintext`: Verifies AES-256-GCM storage and verifies secrets are never stored in plaintext.
  - `test_update_credentials_preserves_existing_secret_when_blank`: Verifies blank secret retains existing encrypted secret.
  - `test_database_overrides_env_and_fallback_when_db_absent`: Verifies precedence order.
  - `test_toggle_platform_disables_oauth`: Verifies disabling a platform blocks OAuth initiation.
  - `test_import_from_env_clean_and_conflict_handling`: Verifies clean import and conflict detection.
  - `test_removal_impact_and_force_removal`: Verifies impact check and safe removal.
  - `test_configuration_center_api_endpoints`: Verifies all 9 REST API endpoints.
- **All Social Subsystem Tests (Stages 1 through 8B):** 39/39 PASSED.
- **Core Regression Suites (`test_bulk_media_and_publishing`, `test_milestone2_core`, `test_milestone8_export`, `test_p2_7_export_pipeline`):** 25/25 PASSED.
- **Total Backend Tests Run:** **64/64 PASSED** (0 failures, 103.45s).

### 6.2 Frontend Automated Test Suite & Build
- **Vitest Suite (`src/test/socialStage8bConfigurationCenter.test.tsx`):** 4/4 PASSED.
- **Full Frontend Vitest Suite:** **50/50 test files passed, 241/241 tests passed** (18.79s).
- **TypeScript & Vite Production Build (`tsc && vite build`):** Built cleanly in 3.43s with 0 errors.

### 6.3 Database Integrity
- `PRAGMA integrity_check`: `ok`.
- `PRAGMA foreign_key_check`: `[]` (0 violations).

---

## 7. Scope & Safety Compliance

- **No Video Publishing:** No video was published or uploaded to YouTube, Instagram, or Facebook.
- **No Live OAuth Connection:** No live OAuth sessions were initiated.
- **RC1 Preservation:** `abc2594a2454cd2a1c6f8886c401af00ce4fb619` and tag `v2.0.0-rc.1` remain unmodified.
- **No Git Commits or Tags:** No commits, tags, or pushes were made.
- **Secret Redaction:** No keys, tokens, or client secrets are exposed in logs or API payloads.
