# ZEZEdit 2.0 — Social Publishing Setup, Operations & Removal Guide

## 1. Web-based Social Platform Configuration Center

ZEZEdit 2.0 provides an in-app developer configuration center located at `/social/settings` (accessible via sidebar **Social Accounts -> Developer Settings**).

### Features & Capabilities
1. **In-App Credential Management:** Add, update, validate, enable/disable, and remove Google/YouTube and Meta application credentials without editing `.env`.
2. **Credential Precedence Policy:**
   - **Database (Active):** Takes highest precedence. Managed through the UI and encrypted with AES-256-GCM.
   - **Environment (`.env`):** Used as fallback if no database record exists.
   - **Disabled:** If a platform is explicitly disabled in the Configuration Center, OAuth flows fail closed with `SOCIAL_PLATFORM_DISABLED` regardless of `.env`.
3. **Secret Preservation:** When editing credentials, leaving the client secret or app secret field blank preserves the existing encrypted secret.
4. **Impact Warning on Removal:** Removing credentials checks for dependent connected accounts and prompts for confirmation. Removing credentials never deletes connected accounts, video files, or publication history.
5. **Safe `.env` Import:** A one-click import scans `.env` for `ZEZEDIT_SOCIAL_GOOGLE_CLIENT_ID` / `ZEZEDIT_SOCIAL_GOOGLE_CLIENT_SECRET` and Meta credentials, reports any database conflicts, and imports clean entries into encrypted DB storage.
6. **Embedded Setup Guides:** Step-by-step instructions for Google Cloud Console and Meta Developer Portal (including redirect URIs, scopes, and App Review checklists) are built directly into the UI.

---

## 2. Environment Configuration (`.env`)

For headless, automated, or initial bootstrap deployments, set the following environment variables in `.env` (keep `ZEZEDIT_SOCIAL_PUBLISHING_ENABLED=false` when social publishing is not needed):

```env
ZEZEDIT_SOCIAL_PUBLISHING_ENABLED=true
# 32-byte base64 or 64-char hex AES-256-GCM key (never commit to Git)
ZEZEDIT_SOCIAL_ENCRYPTION_KEY=<your-256-bit-key>

# Public HTTPS origin (required for Instagram Reels media fetch)
ZEZEDIT_SOCIAL_PUBLIC_BASE_URL=https://your-public-https-domain.example
ZEZEDIT_SOCIAL_FRONTEND_BASE_URL=http://127.0.0.1:5173

# Optional fallback credentials (if not configured via UI)
# Google / YouTube Data API v3 OAuth 2.0
ZEZEDIT_SOCIAL_GOOGLE_CLIENT_ID=<google-client-id>
ZEZEDIT_SOCIAL_GOOGLE_CLIENT_SECRET=<google-client-secret>

# Meta / Instagram Reels & Facebook Page Reels
ZEZEDIT_SOCIAL_META_APP_ID=<meta-app-id>
ZEZEDIT_SOCIAL_META_APP_SECRET=<meta-app-secret>
```

### Required Platform Scopes, Quotas & Operational Notes
- **YouTube:** `https://www.googleapis.com/auth/youtube.upload` and `https://www.googleapis.com/auth/youtube.readonly`. Requires Google OAuth consent screen verification for public/unlisted API uploads (unverified Testing-mode apps are restricted to `private` uploads). Default YouTube Data API v3 `videos.insert` quota is **100 uploads/day** in the Video Uploads bucket (plus 10,000 units/day for general read/status calls).
- **YouTube Resumable Upload & Recovery:** ZEZEdit uploads in 4 MiB chunks, tracks server-confirmed `Range` offsets, probes `Content-Range: bytes */<total>` on resume/reconcile to prevent duplicate uploads, polls `videos.list` with bounded exponential backoff, and checks `status.privacyStatus` for mismatches.
- **YouTube Metadata Limits:** Title ≤ 100 chars (no `<` or `>`); Description ≤ **5,000 UTF-8 bytes**; Tags ≤ **500 serialized characters** (comma-separated, multi-word tags quoted).
- **Instagram Reels:** Professional (Business or Creator) account linked to a Facebook Page, `instagram_content_publish` and `instagram_basic` permissions, Meta App Review approval, and a publicly reachable HTTPS `ZEZEDIT_SOCIAL_PUBLIC_BASE_URL`.
- **Facebook Page Reels:** Managed Facebook Page with `pages_manage_posts` and `pages_show_list` permissions and Meta App Review approval.

---

## 3. Manual Upload Fallback

Manual upload fallback is always available in the Publish modal for YouTube, Instagram, and Facebook:
1. Click **1. Download MP4** to save the rendered export.
2. Copy the platform-specific Title, Caption, and Hashtags.
3. Open the official studio link (`Open YouTube Shorts Studio`, `Open Instagram Reels Studio`, or `Open Facebook Reels Studio`).
4. Optionally click **Confirm Manual Upload Completed** to record a `manual_confirmed` entry (distinct from verified API `published` records).

---

## 4. Safe Backup & Subsystem Removal Procedure

If you ever need to disable or remove the Social Publishing subsystem without affecting ZEZEdit core:

1. **Disable Immediately (Zero Code Changes):** Set `ZEZEDIT_SOCIAL_PUBLISHING_ENABLED=false` and restart the server. All `/api/v1/social/*` routes return `404` and all social UI is hidden.
2. **Full Removal Backup:**
   - Revoke OAuth tokens at Google Account Permissions and Meta Business Integrations.
   - Back up `storage/db/zezedit.db` (e.g., via ZEZEdit Settings -> Backups & Recovery).
3. **Remove Code Hooks:**
   - Delete `backend/app/social/`, `backend/app/api/v1/social.py`, `backend/app/services/social_service.py`, `backend/app/schemas/social.py`, and `frontend/src/features/social/`.
   - Remove the conditional `app.social.router` block in `backend/app/api/v1/__init__.py` and `SocialJobCoordinator` in `backend/app/main.py`.
   - Remove `SocialAccountsPage` / `SocialPublishModal` references in `frontend/src/app/App.tsx` and `frontend/src/features/videos/VideoEditDashboard.tsx`.
4. **Database Tables:** Migrations `0033`–`0037` are strictly additive (`social_*` tables). Leaving them in place preserves historical audit logs without affecting core tables (`projects`, `media_assets`, `exports`, `timelines`). If a full schema purge is desired, drop only `social_*` tables after verifying the backup.
