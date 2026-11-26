# ZEZEdit 2.0 — One-Time Application OAuth Configuration

This guide is for the **one-time administrator setup** of ZEZEdit's application-level OAuth credentials. Once configured, end users connect their YouTube, Instagram, and Facebook accounts through official sign-in screens without ever entering developer keys or social passwords.

---

## 1. Environment Variables

Add the following variables to your `.env` file (never commit `.env` to Git):

```dotenv
# Enable the isolated Social Publishing subsystem (default: false)
ZEZEDIT_SOCIAL_PUBLISHING_ENABLED=true

# Required 256-bit AES-GCM master key (generate once and back up securely)
# python -c "import os, base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
ZEZEDIT_SOCIAL_ENCRYPTION_KEY=

# Application URLs
ZEZEDIT_SOCIAL_PUBLIC_BASE_URL=http://127.0.0.1:8000
ZEZEDIT_SOCIAL_FRONTEND_BASE_URL=http://127.0.0.1:5173

# Google / YouTube Data API v3
ZEZEDIT_SOCIAL_GOOGLE_CLIENT_ID=
ZEZEDIT_SOCIAL_GOOGLE_CLIENT_SECRET=

# Meta / Facebook Pages (and Facebook Login for Instagram Business)
ZEZEDIT_SOCIAL_META_APP_ID=
ZEZEDIT_SOCIAL_META_APP_SECRET=

# Optional: Instagram API with Instagram Login (if using direct Instagram Login app)
ZEZEDIT_SOCIAL_INSTAGRAM_APP_ID=
ZEZEDIT_SOCIAL_INSTAGRAM_APP_SECRET=
```

---

## 2. Registered OAuth Redirect URIs

Register these **exact** callback URLs in your developer consoles:

- **YouTube (Google Cloud Console):**
  `{ZEZEDIT_SOCIAL_PUBLIC_BASE_URL}/api/v1/social/oauth/callback/youtube`
  *(Default: `http://127.0.0.1:8000/api/v1/social/oauth/callback/youtube`)*
- **Instagram (Meta App Dashboard):**
  `{ZEZEDIT_SOCIAL_PUBLIC_BASE_URL}/api/v1/social/oauth/callback/instagram`
  *(Default: `http://127.0.0.1:8000/api/v1/social/oauth/callback/instagram`)*
- **Facebook (Meta App Dashboard):**
  `{ZEZEDIT_SOCIAL_PUBLIC_BASE_URL}/api/v1/social/oauth/callback/facebook`
  *(Default: `http://127.0.0.1:8000/api/v1/social/oauth/callback/facebook`)*

---

## 3. External Platform Verification & Review Notes

- **One-time setup does not bypass platform review:**
  - **Google/YouTube:** Newly created Google Cloud apps in Testing mode can authorize test users, but videos uploaded via unverified apps are restricted to `private` until Google's YouTube API Services compliance audit is approved.
  - **Meta (Instagram & Facebook):** Apps in Development Mode work for App Admins, Developers, and Testers. Public distribution requires **Meta App Review** for `instagram_business_content_publish` / `instagram_content_publish`, `pages_show_list`, `pages_manage_posts`, and `publish_video` (plus Business Verification where required by Meta).
- **Security Guarantees:** Client secrets and `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` are never sent to the frontend, never stored in SQLite, and never written to logs.
