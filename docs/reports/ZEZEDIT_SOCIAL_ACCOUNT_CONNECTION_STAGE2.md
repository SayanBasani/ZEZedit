# ZEZEdit 2.0 — Stage 2 Social Account Connection Center Report

**Branch:** `feat/bulk-media-social-publishing`  
**RC1 Baseline:** `abc2594a2454cd2a1c6f8886c401af00ce4fb619` (`v2.0.0-rc.1`)  
**Scope:** Stage 1 follow-ups + Stage 2 OAuth Connection Center, multi-account discovery, revocation, and guided UI wizard.

---

## 1. Stage 1 Follow-Ups Resolved

1. **API Fallback Routing (`backend/app/main.py`):**
   - Added `/api/{full_path:path}` catch-all route for all HTTP methods before `serve_spa_frontend`.
   - Unmounted or disabled social endpoints (including `POST /api/v1/social/publish`) now return **JSON 404** instead of HTTP 405 or HTML.
2. **Encryption-Key Guard on Background Worker (`backend/app/social/jobs.py`):**
   - `SocialJobCoordinator.start()` now validates `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` via `get_master_key_bytes()`.
   - When `ZEZEDIT_SOCIAL_PUBLISHING_ENABLED=true` but the encryption key is missing or invalid, `app.state.social_worker_initialized` remains `False` and core startup proceeds normally.

---

## 2. Database & Migration Changes

- **Additive Migration:** [0034_social_oauth_sessions_and_account_fields.sql](file:///D:/ZezEdit/backend/migrations/0034_social_oauth_sessions_and_account_fields.sql)
  - Created `social_oauth_sessions` table storing server-side OAuth `state`, AES-256-GCM encrypted PKCE `code_verifier_enc`, `redirect_uri`, `status`, AES-256-GCM encrypted temporary `discovered_accounts_enc` (wiped after selection), and `expires_at`.
  - Added `owner_key`, `user_label`, `account_type`, `scopes_json`, `authorized_at`, `last_validated_at` to `social_accounts` with unique index `idx_social_accounts_unique_identity` on `(owner_key, platform, account_id)` to prevent duplicate accounts and enforce idempotent reconnects.
  - Zero existing project, media, export, timeline, or analysis tables were modified.

---

## 3. OAuth Flows & Security Implementation

- **YouTube (Google OAuth 2.0 + PKCE `S256`):**
  - Authorization URL (`accounts.google.com/o/oauth2/v2/auth`) with `access_type=offline`, `prompt=consent`, scopes `youtube.upload` + `youtube.readonly`.
  - Channel discovery via `youtube/v3/channels?mine=true`, supporting multi-channel selection, refresh token exchange, and token revocation (`oauth2.googleapis.com/revoke`).
- **Instagram (Instagram Login & Meta Business Discovery):**
  - Supports Instagram API with Instagram Login (`instagram_business_basic`, `instagram_business_content_publish`) and Facebook Login for Business (`instagram_basic`, `instagram_content_publish`).
  - Explicitly rejects `PERSONAL` Instagram accounts (`UNSUPPORTED_ACCOUNT_TYPE`) with clear user guidance toward Business/Creator conversion or Manual Upload Fallback.
- **Facebook Pages (Meta Graph API):**
  - Requests `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `publish_video`.
  - Discovers managed Pages via `/v21.0/me/accounts`, validates `CREATE_CONTENT` / `MANAGE` tasks, and stores independent encrypted Page Access Tokens per Page.
- **Security Guarantees:**
  - Exact redirect URI validation, 15-minute expiring CSRF `state`, server-side code exchange, AES-256-GCM encryption bound to `(account_id, platform)` AAD, ownership isolation via `owner_key`, and zero secrets in frontend storage, URLs, API responses, or logs.

---

## 4. Verification & Mocked vs. Live Classification

- **Mocked OAuth Automated Tests (`httpx.MockTransport`):**
  - `backend/tests/test_social_stage2_oauth_and_accounts.py` verified: missing app config fail-closed (`503`), arbitrary redirect URI rejection (`400`), YouTube multi-channel discovery + idempotent callback + refresh + revoke, Instagram Business vs Personal rejection, Facebook multi-Page discovery + missing permission filtering, OAuth cancellation, invalid state (`400`), ownership isolation, and zero secret leakage in responses/logs.
- **Live External Authorization Status:**
  - **Implemented, externally unconfigured:** Live Google Cloud and Meta App Developer credentials (`ZEZEDIT_SOCIAL_GOOGLE_CLIENT_ID/SECRET`, `ZEZEDIT_SOCIAL_META_APP_ID/SECRET`) and platform App Review are external to this workspace and were not executed against live Google/Meta production servers.
