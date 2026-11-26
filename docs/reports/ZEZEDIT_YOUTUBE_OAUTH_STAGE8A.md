# ZEZEdit 2.0 — Stage 8A: YouTube OAuth Configuration & Account Connection Report

**Branch:** `feat/bulk-media-social-publishing`  
**RC1 Baseline Commit:** `abc2594a2454cd2a1c6f8886c401af00ce4fb619`  
**RC1 Annotated Tag:** `v2.0.0-rc.1` (tag object `406d6940d689a4031b5e18b181fa1ea0675e2f14`)  
**Audit Date:** 2026-11-25  
**Stage:** 8A (YouTube OAuth Configuration & Live Account Connection Readiness)

---

## 1. Executive Summary & Objective

Stage 8A prepares and audits the real Google OAuth 2.0 connection workflow for YouTube channels within the ZEZEdit social publishing subsystem.

### Key Audit Highlights:
- **No Uploads Executed:** No videos were uploaded or published. All publishing mechanisms remain gated.
- **Fail-Closed Isolation:** The subsystem remains deactivated (`ZEZEDIT_SOCIAL_PUBLISHING_ENABLED=false`) until explicitly enabled by the user in `.env`.
- **Preflight Diagnostic Engine:** Implemented a non-sensitive preflight engine (`python -m app.social.preflight` and `GET /api/v1/social/config/preflight/youtube`) that validates all configuration prerequisites without ever printing secrets or tokens.
- **Clear Status Accounting:** In the absence of local Google OAuth credentials in `.env`, the real connection is clearly documented as **Configuration-Blocked / Unverified**. No mocked test is represented as a verified live connection.
- **Git State Pristine:** No commits, tags, pushes, or resets have been executed. The RC1 baseline remains untouched.

---

## 2. Exact Configuration Requirements

The YouTube integration uses the following environment variables in `D:\ZezEdit\.env`:

| Environment Variable | Description | Example / Format | Current Runtime Value |
| --- | --- | --- | --- |
| `ZEZEDIT_SOCIAL_PUBLISHING_ENABLED` | Master feature flag gating `/api/v1/social/*` routes and background workers | `true` or `false` | `false` (Disabled) |
| `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` | 256-bit AES-GCM master key used to encrypt access & refresh tokens with AAD | 32-byte base64 or 64-char hex string | *Missing* |
| `ZEZEDIT_SOCIAL_PUBLIC_BASE_URL` | Public or local base URL for server callback resolution | `http://127.0.0.1:8000` | `http://127.0.0.1:8000` |
| `ZEZEDIT_SOCIAL_FRONTEND_BASE_URL` | Frontend URL for browser redirect after OAuth completion | `http://127.0.0.1:5173` | `http://127.0.0.1:5173` |
| `ZEZEDIT_SOCIAL_GOOGLE_CLIENT_ID` | OAuth 2.0 Client ID from Google Cloud Console | `*.apps.googleusercontent.com` | *Missing* |
| `ZEZEDIT_SOCIAL_GOOGLE_CLIENT_SECRET` | OAuth 2.0 Client Secret from Google Cloud Console | Alphanumeric string | *Missing* |

> [!IMPORTANT]
> Never hardcode, commit, or display `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` or `ZEZEDIT_SOCIAL_GOOGLE_CLIENT_SECRET`.

---

## 3. Exact Callback URI & Required Scopes

### 3.1 OAuth Redirect Callback URI
- **Exact Registered Callback URL:**  
  `http://127.0.0.1:8000/api/v1/social/oauth/callback/youtube`  
  *(Or `<ZEZEDIT_SOCIAL_PUBLIC_BASE_URL>/api/v1/social/oauth/callback/youtube` if customized).*
- **Callback Routing Behavior:**
  - `GET /api/v1/social/oauth/callback/youtube`: Receives Google's redirect containing `state` and `code`. Validates CSRF state and PKCE verifier from `social_oauth_sessions`, exchanges code with Google for tokens, queries the YouTube Data API for the user's channel(s), and redirects cleanly to the frontend wizard:
    ```
    http://127.0.0.1:5173/social/accounts?oauth_session=<session_id>&platform=youtube&status=awaiting_selection
    ```
  - `POST /api/v1/social/oauth/callback/youtube`: API-accessible callback endpoint for direct client or testing flows.

### 3.2 Required OAuth 2.0 Scopes
Configured in `backend/app/social/oauth.py`:
1. `https://www.googleapis.com/auth/youtube.upload`
   - *Purpose:* Upload videos to the user's YouTube channel and set privacy status (`public`, `unlisted`, `private`).
2. `https://www.googleapis.com/auth/youtube.readonly`
   - *Purpose:* Discover channel identity, title, custom URL, subscriber count, and profile thumbnail during the connection wizard.

---

## 4. Encryption Key Preparation Procedure

Tokens are stored using authenticated AES-256-GCM encryption (`enc_v2:` format) bound to `(account_id, platform)` AAD.

### 4.1 Key Format Requirements
- Must decode to **exactly 32 bytes (256 bits)**.
- Accepted representations:
  - Standard Base64 / URL-safe Base64 (43–44 characters).
  - Hexadecimal (exactly 64 characters).

### 4.2 Local Key Generation Procedure
Run the following local command in PowerShell or Bash to generate a cryptographically secure key and append it directly to `.env` without printing or displaying it in terminal output:

```powershell
# PowerShell / Windows:
python -c "import secrets, base64; open('.env', 'a', encoding='utf-8').write(f'\nZEZEDIT_SOCIAL_ENCRYPTION_KEY={base64.b64encode(secrets.token_bytes(32)).decode()}\n')"
```

```bash
# Bash / Linux / macOS:
python3 -c "import secrets, base64; open('.env', 'a', encoding='utf-8').write(f'\nZEZEDIT_SOCIAL_ENCRYPTION_KEY={base64.b64encode(secrets.token_bytes(32)).decode()}\n')"
```

> [!WARNING]
> If a key has already been used to encrypt credentials in `social_accounts`, do not overwrite it. Overwriting the key invalidates existing tokens and requires account reconnection.

---

## 5. Google Cloud Console Step-by-Step Setup Guide

Follow these official steps in Google Cloud Console ([https://console.cloud.google.com/](https://console.cloud.google.com/)):

### Step 1: Create or Select a Project
1. Log in to the [Google Cloud Console](https://console.cloud.google.com/).
2. Click the project dropdown in the top bar and select **New Project**.
3. Name the project (e.g. `ZEZEdit Local Publisher`) and click **Create**.

### Step 2: Enable the YouTube Data API v3
1. Navigate to **APIs & Services > Library**.
2. Search for `YouTube Data API v3`.
3. Select the card and click **Enable**.

### Step 3: Configure the OAuth Consent Screen
1. Navigate to **APIs & Services > OAuth consent screen**.
2. Choose User Type:
   - Select **External** (unless your organization uses Google Workspace and you only publish to internal Workspace channels).
   - Click **Create**.
3. Fill in App Information:
   - **App name:** `ZEZEdit Local Publisher`
   - **User support email:** Select your email address.
   - **Developer contact information:** Enter your email address.
   - Click **Save and Continue**.
4. Configure Scopes:
   - Click **Add or Remove Scopes**.
   - Filter or manually add:
     - `.../auth/youtube.upload`
     - `.../auth/youtube.readonly`
   - Click **Update** and then **Save and Continue**.
5. Configure Test Users (*Critical for Testing Mode*):
   - Under **Test users**, click **Add Users**.
   - Enter the exact Google email address that owns or manages the YouTube channel you want to connect.
   - Click **Save and Continue**.

### Step 4: Create OAuth 2.0 Client Credentials
1. Navigate to **APIs & Services > Credentials**.
2. Click **Create Credentials** > **OAuth client ID**.
3. Under **Application type**, select **Web application**.
4. Set **Name**: `ZEZEdit Web Client`.
5. Under **Authorized redirect URIs**, click **Add URI**:
   - Enter: `http://127.0.0.1:8000/api/v1/social/oauth/callback/youtube`
6. Click **Create**.
7. Copy the **Client ID** and **Client Secret**.

### Step 5: Update Local `.env`
Append or update the values in `D:\ZezEdit\.env`:
```env
ZEZEDIT_SOCIAL_PUBLISHING_ENABLED=true
ZEZEDIT_SOCIAL_GOOGLE_CLIENT_ID=your-client-id.apps.googleusercontent.com
ZEZEDIT_SOCIAL_GOOGLE_CLIENT_SECRET=your-client-secret
```

---

## 6. Preflight Diagnostic Results

Running the non-sensitive diagnostic tool (`python -m app.social.preflight`):

```
========================================================================
  ZEZEDIT 2.0 — YOUTUBE OAUTH CONFIGURATION PREFLIGHT DIAGNOSTIC
========================================================================
  1. Feature Flag (ZEZEDIT_SOCIAL_PUBLISHING_ENABLED) : DISABLED [fail-closed]
  2. Master Encryption Key (ZEZEDIT_SOCIAL_ENCRYPTION_KEY) : MISSING [blocked]
  3. Google Client ID (ZEZEDIT_SOCIAL_GOOGLE_CLIENT_ID)     : MISSING [blocked]
  4. Google Client Secret (ZEZEDIT_SOCIAL_GOOGLE_CLIENT_SECRET) : MISSING [blocked]
  5. OAuth Redirect URI (Google Console target)          : http://127.0.0.1:8000/api/v1/social/oauth/callback/youtube (MATCH [ok])
  6. Required OAuth Scopes                                : 2 scopes
     - https://www.googleapis.com/auth/youtube.upload
     - https://www.googleapis.com/auth/youtube.readonly
  7. OAuth Callback Route Registered                     : AVAILABLE [ok]
------------------------------------------------------------------------
  OVERALL YOUTUBE OAUTH STATUS: [DISABLED]
  BLOCKING REASONS:
    * ZEZEDIT_SOCIAL_PUBLISHING_ENABLED is false (subsystem fail-closed).
    * ZEZEDIT_SOCIAL_ENCRYPTION_KEY is missing (requires 256-bit AES-GCM key).
    * ZEZEDIT_SOCIAL_GOOGLE_CLIENT_ID is missing.
    * ZEZEDIT_SOCIAL_GOOGLE_CLIENT_SECRET is missing.
========================================================================
```

The diagnostic accurately confirms that:
- Core application startup is completely independent of Google credentials.
- The system fails closed safely.
- No secrets are leaked or exposed.

---

## 7. Account Connection Workflow & Destination Selector Integration

When the user populates `.env` and initiates connection from the ZEZEdit UI:

```mermaid
sequenceDiagram
    actor User
    participant Frontend as Frontend (Social Wizard)
    participant Backend as ZEZEdit Backend
    participant Google as Google OAuth & YouTube API
    participant DB as SQLite (zezedit.db)

    User->>Frontend: Clicks "Connect YouTube"
    Frontend->>Backend: POST /api/v1/social/oauth/start {"platform": "youtube"}
    Backend->>Backend: Generate PKCE & State; encrypt verifier
    Backend-->>Frontend: Return authorization_url
    Frontend->>Google: Opens Google Consent Screen
    User->>Google: Grants permissions (Upload + Readonly)
    Google->>Backend: Redirects to /api/v1/social/oauth/callback/youtube?state=...&code=...
    Backend->>Google: POST /token (code + code_verifier)
    Google-->>Backend: access_token + refresh_token
    Backend->>Google: GET /youtube/v3/channels?part=snippet,statistics&mine=true
    Google-->>Backend: Channel list + thumbnails
    Backend->>DB: Encrypt & store discovered accounts in session
    Backend-->>Frontend: Redirect to /social/accounts?oauth_session=...
    Frontend->>Backend: POST /api/v1/social/oauth/sessions/{id}/finalize
    Backend->>DB: Encrypt tokens with AES-256-GCM; INSERT INTO social_accounts
    Backend-->>Frontend: Channel connected successfully
    Frontend->>Frontend: Connected YouTube Channel appears in DestinationSelector
```

### Destination Selector Verification:
Once saved in `social_accounts`, the YouTube channel:
1. Is discovered by `SocialService.list_eligible_destinations()`.
2. Appears in `DestinationSelector.tsx` as an active, selectable target.
3. Is selected by default (following the Stage 3 default-all policy).

---

## 8. Verification & Test Suite Results

All test suites were executed to verify that the preflight additions and schema extensions introduced zero regressions:

| Suite | Scope | Result | Execution Time |
| --- | --- | --- | --- |
| **Backend Social Suite** | Stages 1–7 + Stage 8A Preflight (`test_social_stage1_isolation.py` through `test_social_stage7_audit.py`) | **32 / 32 Passed** | 109.18s |
| **Backend Core Suite** | Core project, media, export, and render pipelines (`test_milestone2_core.py`, `test_milestone8_export.py`, etc.) | **25 / 25 Passed** | 52.48s |
| **Frontend Test Suite** | Full vitest suite (49 test files) | **237 / 237 Passed** | 33.14s |
| **Frontend Production Build** | TypeScript compiler (`tsc`) + Vite production bundle | **Built in 7.93s (0 errors)** | 7.93s |
| **Database Integrity** | Production DB (`storage/db/zezedit.db`) | `integrity_check = ok`, `fk_check = []` | < 1s |

---

## 9. Current Status & Remaining Blockers

### Current Status: **Configuration-Blocked / Unverified**
The code, API routes, PKCE OAuth logic, encryption cipher, channel discovery parser, and preflight diagnostics are completely implemented and verified in automated tests.

### Remaining Prerequisites for Live Connection:
1. **User Action:** Add a generated 256-bit encryption key to `.env` using the provided local command.
2. **User Action:** Register a Web application in Google Cloud Console with the exact callback URL `http://127.0.0.1:8000/api/v1/social/oauth/callback/youtube`.
3. **User Action:** Add Google Client ID and Secret to `.env`.
4. **User Action:** Enable the subsystem with `ZEZEDIT_SOCIAL_PUBLISHING_ENABLED=true` and restart the backend.
5. **User Action:** Click "Connect Account" under YouTube in the Social Connection Center (`/social/accounts`) to complete the live Google OAuth prompt.
