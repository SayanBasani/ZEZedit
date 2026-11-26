# ZEZEdit 2.0 — Social Account Connection Capability Matrix

**Last Checked:** 2026-11-25  
**Scope:** Official OAuth 2.0 account authorization, channel/Page discovery, token lifecycle, and platform restrictions for Stage 2.

---

## 1. Platform Comparison Matrix

| Dimension | YouTube (Google OAuth 2.0) | Instagram (Instagram Login / Meta Graph) | Facebook Pages (Meta Graph) |
| :--- | :--- | :--- | :--- |
| **Official Documentation URL** | https://developers.google.com/youtube/v3/guides/auth/server-side-web-apps | https://developers.facebook.com/docs/instagram-platform/instagram-api-with-instagram-login | https://developers.facebook.com/docs/pages-api/getting-started |
| **Date Checked** | 2026-11-25 | 2026-11-25 | 2026-11-25 |
| **Authorization Method** | Google OAuth 2.0 Authorization Code + PKCE (`S256`) | Instagram API with Instagram Login (`api.instagram.com`) or Facebook Login for Business (`facebook.com/v21.0/dialog/oauth`) | Meta OAuth 2.0 (`facebook.com/v21.0/dialog/oauth`) |
| **Required Account Type** | Google account with an active YouTube Channel | **Business** or **Creator** (Professional) Instagram account; **Personal accounts are ineligible** | Managed **Facebook Page** with `CREATE_CONTENT` / `MANAGE` task; **Personal profiles are ineligible** |
| **Required Permissions / Scopes** | `https://www.googleapis.com/auth/youtube.upload`, `https://www.googleapis.com/auth/youtube.readonly` | Instagram Login: `instagram_business_basic`, `instagram_business_content_publish` <br> Facebook Login: `instagram_basic`, `instagram_content_publish`, `pages_show_list`, `pages_read_engagement` | `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `publish_video` |
| **Required App Configuration** | `ZEZEDIT_SOCIAL_GOOGLE_CLIENT_ID`, `ZEZEDIT_SOCIAL_GOOGLE_CLIENT_SECRET`, `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` | `ZEZEDIT_SOCIAL_INSTAGRAM_APP_ID` + `SECRET` (or `ZEZEDIT_SOCIAL_META_APP_ID` + `SECRET`), `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` | `ZEZEDIT_SOCIAL_META_APP_ID`, `ZEZEDIT_SOCIAL_META_APP_SECRET`, `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` |
| **Production Review / Verification** | Unverified/new GCP projects lock uploaded videos to `private` until Google API compliance audit passes | Meta Business App + **App Review** required for public users (`instagram_business_content_publish` / `instagram_content_publish`) | Meta **App Review** + **Business Verification** required for public users (`pages_manage_posts`, `publish_video`) |
| **Token Lifetime & Refresh** | Access token: 1 hour (3600s). Refresh token: long-lived (`access_type=offline&prompt=consent`); revoked on password change | Short-lived exchanged for **60-day** long-lived token (`ig_exchange_token`), refreshable via `ig_refresh_token` | User token exchanged for long-lived (~60 days); Page Access Token retrieved via `/me/accounts` |
| **Account Discovery Behavior** | `GET /youtube/v3/channels?part=snippet,contentDetails,statistics&mine=true` returns all channels so user selects 1 or more | Instagram Login: `GET graph.instagram.com/me?fields=id,username,name,account_type` <br> Meta Business: `GET /me/accounts?fields=...,instagram_business_account` | `GET /v21.0/me/accounts?fields=id,name,tasks,access_token` lists all managed Pages and per-Page tokens |
| **Known Restrictions** | Google accounts without a channel return 0 items | Personal IG accounts cannot use Content Publishing API; Manual Fallback remains available | Personal FB profiles cannot receive API video uploads |
| **Implementation Status** | Implemented with mocked OAuth provider tests (`httpx.MockTransport`); requires external Google Cloud credentials for live auth | Implemented (both Instagram Login & Meta Business discovery) with mocked OAuth tests; requires Meta App Review for live public auth | Implemented with mocked OAuth tests; requires Meta App Review for live public auth |
