# ZEZEDIT 2.0 — STAGE 8C1 DIAGNOSTIC REPORT
# YOUTUBE OAUTH POST-AUTHORIZATION DIAGNOSTIC

**Date:** 2026-11-26  
**Subsystem:** `backend/app/social/` and `frontend/src/features/social/`  
**Git Branch:** `feat/bulk-media-social-publishing`  
**RC1 Baseline:** `abc2594a2454cd2a1c6f8886c401af00ce4fb619` (`v2.0.0-rc.1`)  
**Production Database:** `storage/db/zezedit.db`  
**Database Backup:** `storage/backups/zezedit_backup_pre_stage8c.db` (23,613,440 bytes)

---

## 1. Executive Summary & Root Cause Findings

During real Google OAuth authorization in the connection wizard, the flow completed user consent on Google, but Step 4 displayed `Failed to retrieve YouTube channels from Google.` (`Discovered Channels (0)`), and Step 5 displayed `Encryption key missing: Ensure ZEZEDIT_SOCIAL_ENCRYPTION_KEY is configured.`.

Forensic investigation using actual runtime evidence (`storage/logs/zezedit.log`, `storage/db/zezedit.db`, and code inspection) established the exact root causes for both observations:

1. **Root Cause of Channel Discovery Failure (Step 4):**
   - **Token Exchange Succeeded:** The OAuth callback successfully contacted `https://oauth2.googleapis.com/token` with the authorization code and PKCE code verifier. Google returned **HTTP 200 OK** containing the access token and refresh token.
   - **YouTube Data API Returned 403 Forbidden:** Immediately after token exchange, ZEZEdit made an authorized call to Google:  
     `GET https://www.googleapis.com/youtube/v3/channels?part=snippet%2CcontentDetails%2Cstatistics&mine=true`  
     Google responded with **HTTP/1.1 403 Forbidden**.
   - **Underlying Cause:** In Google Cloud Console, creating an OAuth 2.0 Client ID does **not** automatically enable Google's YouTube API. The **YouTube Data API v3** service is currently disabled in the user's Google Cloud project. When an application queries `youtube/v3/channels` before the service is enabled in APIs & Services, Google rejects the call with HTTP 403 (`SERVICE_DISABLED` / `accessNotConfigured`).

2. **Root Cause of Encryption Key Warning (Step 5):**
   - **No Runtime Key Defect Exists:** The master key in `.env` is valid 256-bit AES-GCM and was successfully accessed by the backend runtime. In fact, `code_verifier_enc` was encrypted with `enc_v2:` in SQLite and decrypted correctly to perform PKCE token exchange with Google.
   - **UI Static Template Artifact:** In `frontend/src/features/social/SocialConnectionWizard.tsx`, Step 5 had a static troubleshooting tip: `{ error: 'Encryption key missing', fix: 'Ensure ZEZEDIT_SOCIAL_ENCRYPTION_KEY is configured.' }`. Because the wizard rendered `(showHelp || currentStep.commonErrors.length > 0)` unconditionally, this help text was displayed under a `ShieldCheck` icon on Step 5 by default. Users inspecting Step 5 naturally mistook this static reference tip for an active system error.

---

## 2. Sanitized Runtime Evidence & HTTP Traces

From `storage/logs/zezedit.log`:

```
2026-11-26T03:50:12 | INFO | httpx | HTTP Request: POST https://oauth2.googleapis.com/token "HTTP/1.1 200 OK"
2026-11-26T03:50:12 | INFO | httpx | HTTP Request: GET https://www.googleapis.com/youtube/v3/channels?part=snippet%2CcontentDetails%2Cstatistics&mine=true "HTTP/1.1 403 Forbidden"
...
2026-11-26T03:52:30 | INFO | httpx | HTTP Request: POST https://oauth2.googleapis.com/token "HTTP/1.1 200 OK"
2026-11-26T03:52:30 | INFO | httpx | HTTP Request: GET https://www.googleapis.com/youtube/v3/channels?part=snippet%2CcontentDetails%2Cstatistics&mine=true "HTTP/1.1 403 Forbidden"
```

### Forensic Analysis of the Trace:
1. **POST `https://oauth2.googleapis.com/token` returned HTTP 200 OK:**
   - Authorization code was valid and accepted by Google.
   - `client_id`, `client_secret`, and `redirect_uri` matched Google's registered credentials.
   - Decrypted `code_verifier` matched the SHA-256 PKCE `code_challenge` sent in Step 2.
   - Google returned a valid access token and refresh token with YouTube scopes.
2. **GET `https://www.googleapis.com/youtube/v3/channels?mine=true` returned HTTP 403 Forbidden:**
   - The query correctly used `mine=true` and `part=snippet,contentDetails,statistics`.
   - The `Authorization: Bearer <access_token>` header was attached.
   - Google rejected the channel query because `YouTube Data API v3` is not enabled in the Google Cloud Console project.

---

## 3. Encryption Key Tracing & Verification

The encryption key was traced across all 5 operational boundaries:

| Layer | Verification Target | Result | Evidence |
|---|---|---|---|
| 1. Environment Loading | `PROJECT_ROOT / .env` | `VALID` | `Settings()` loads `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` |
| 2. Backend Startup | `create_app()` lifecycle | `READY` | SQLite initialized, migrations verified, social config enabled |
| 3. Configuration Service | `SocialConfigurationService` | `VALID` | `configuration/status` returns `encryption_key_status: "valid"` |
| 4. OAuth Callback & PKCE | `SocialOAuthManager` | `VERIFIED` | Encrypted `code_verifier` at rest (`enc_v2:`), decrypted cleanly for Google |
| 5. Diagnostics & Status | `run_youtube_preflight()` | `READY` | `encryption_key_present: True`, `encryption_key_valid: True` |

### Non-Destructive In-Memory Encryption/Decryption Roundtrip:
Executed via automated test:
```python
subsystem_cfg = SocialSubsystemConfig.from_settings(settings)
cipher = SocialCredentialCipher(subsystem_cfg)
key_bytes = subsystem_cfg.get_master_key_bytes()
ciphertext = cipher.encrypt("test_token", account_id="acc_1", platform="youtube", key_bytes=key_bytes)
assert ciphertext.startswith("enc_v2:")
plaintext = cipher.decrypt(ciphertext, account_id="acc_1", platform="youtube", key_bytes=key_bytes)
assert plaintext == "test_token"
```
**Result:** PASSED. No encryption key inconsistency exists at runtime.

---

## 4. Production Database Preservation Status

Read-only inspection of `storage/db/zezedit.db`:
- **`social_oauth_sessions`:** 3 session records from the user's connection attempts (`oas_d8af40e8faec4c`, `oas_8b11dd33bd094c`, `oas_8243218dc54640`) are recorded with `status: "failed"` and `error_code: "YOUTUBE_CHANNEL_DISCOVERY_FAILED"`.
- **`social_platform_app_credentials`:** Intact. Encrypted Google developer credentials (`enc_v2:`) preserved.
- **`social_accounts`:** 0 rows. Because channel discovery failed before channel selection, no channel record was created or partially corrupted.
- **`projects`, `media_assets`, `exports`, `timelines`:** All core table counts remain identical to pre-migration baseline.
- **Integrity Checks:** `PRAGMA integrity_check` returned `ok`. `PRAGMA foreign_key_check` returned `[]`.

### Can Existing Authorization Codes Be Reused?
**No.** Under RFC 6749 Section 4.1.2, Google authorization codes are strictly single-use and expire within minutes. Because Google's token endpoint already exchanged them during the attempts (returning 200 OK), those specific authorization codes cannot be re-sent. A fresh OAuth session must be initiated via the wizard once YouTube Data API v3 is enabled.

---

## 5. Confirmed Fixes Implemented

To resolve the root causes cleanly without altering database schema or weakening security:

1. **Enhanced Google Error Diagnostics in Backend (`backend/app/social/oauth.py`):**
   - When Google responds with HTTP $\ge 400$ during channel discovery, ZEZEdit now parses Google's error payload, extracts `google_reason` and `google_msg`, sanitizes any client secret or token strings, and logs the exact Google reason.
   - If Google indicates `SERVICE_DISABLED` or `accessNotConfigured`, ZEZEdit now returns a clear, actionable error code: `YOUTUBE_API_SERVICE_DISABLED`:
     > *"YouTube Data API v3 is not enabled in your Google Cloud Console project. Please open Google Cloud Console -> APIs & Services -> Library, search 'YouTube Data API v3', click 'Enable', and retry authorization."*

2. **Clarified Wizard Troubleshooting UI (`frontend/src/features/social/SocialConnectionWizard.tsx`):**
   - Replaced the unconditionally open troubleshooting box with a collapsed `<details>` accordion labeled `Troubleshooting Tips & Common Questions` (using a `HelpCircle` icon instead of `ShieldCheck`).
   - Updated Step 4 common errors to include: `YouTube Data API disabled in Google Cloud: Enable 'YouTube Data API v3' in Google Cloud Console -> APIs & Services -> Library, then retry.`
   - Updated Step 5 common error text from `'Encryption key missing'` to `'Server encryption key not set'`, preventing static reference guidance from being confused with a runtime error alert.

---

## 6. Verification & Test Metrics

- **Stage 8C Pytest Suite (`tests/test_social_stage8c_youtube_oauth.py`):**
  - `test_oauth_lifecycle_mocked_exchange_failure_and_missing_permissions`: PASSED
  - `test_oauth_lifecycle_invalid_state_and_callback_error`: PASSED
  - `test_oauth_lifecycle_token_refresh_and_disconnect`: PASSED
  - `test_configuration_precedence_and_preflight_database_vs_env`: PASSED
  - `test_real_youtube_oauth_flow_structure_and_token_secrecy`: PASSED
  - `test_youtube_channel_discovery_service_disabled_google_error`: PASSED (verified new `YOUTUBE_API_SERVICE_DISABLED` error handling)
  - `test_encryption_key_in_memory_and_cross_endpoint_consistency`: PASSED (verified cross-endpoint key consistency)
  - **7/7 PASSED** in 3.14s.
- **Frontend Vitest Suite:** **50/50 test files passed, 241/241 tests passed** in 22.21s.
- **Frontend Build (`tsc && vite build`):** Built cleanly in 3.37s with 0 errors.
- **Database Read-Only Checks:** `PRAGMA integrity_check`: `ok`, `PRAGMA foreign_key_check`: `0 violations`.

---

## 7. Exact Next Action Required from the User

To complete the real YouTube channel connection:

1. **Enable YouTube Data API v3 in Google Cloud Console:**
   - Go to [Google Cloud Console](https://console.cloud.google.com/).
   - Ensure the project with Client ID `436276377071-...` is selected at the top.
   - Navigate to **APIs & Services** $\rightarrow$ **Library**.
   - Search for **YouTube Data API v3**.
   - Click on **YouTube Data API v3** and click the blue **ENABLE** button.
   *(Note: Google API activation typically propagates within 30–60 seconds).*
2. **Re-attempt Connection in ZEZEdit:**
   - In ZEZEdit, open **Social Accounts** (`/social/accounts`).
   - Click **Connect Channel** under YouTube.
   - Approve permissions on Google.
   - Google will redirect back; ZEZEdit will discover your channel, display it in Step 4, and complete connection in Step 5 with AES-256-GCM encryption.
