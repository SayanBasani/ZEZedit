# ZEZEdit 2.0 — Social Publishing Capability Matrix

This document establishes the official API integration specifications, technical constraints, authentication requirements, and rate limits for publishing short-form and standard video content from ZEZEdit to major social media platforms.

---

## 1. Executive Summary & Architecture

ZEZEdit 2.0 provides dual-path publishing:
1. **Direct Official API Publishing:** Direct automated uploads using official developer APIs (OAuth 2.0, platform video containers, chunked resumable uploads).
2. **One-Click Manual Fallback:** Universal fallback workflow providing instant video download, formatted caption/hashtag copy to clipboard, step-by-step instructions, and direct links to official platform upload portals.

```
                      +-----------------------------+
                      |   ZEZEdit Video Export      |
                      |   (Verified 9:16 / 16:9 MP4)|
                      +--------------+--------------+
                                     |
               +---------------------+---------------------+
               |                                           |
    [Direct API Connected]                       [Manual Fallback / Unlinked]
               |                                           |
     +---------v---------+                       +---------v---------+
     | OAuth 2.0 Token   |                       | 1. Download MP4   |
     | (Fernet Encrypted)|                       | 2. Copy Caption   |
     +---------+---------+                       | 3. Copy Hashtags  |
               |                                 | 4. Open Studio URL|
      +--------+--------+                        +---------+---------+
      |        |        |                                  |
+-----v---+ +--v---+ +--v-----+             +--------------+--------------+
| YouTube | | Meta | | Face-  |             |  YouTube Studio / Instagram |
| Data v3 | | Insta| | book   |             |  Web / Meta Business Suite  |
+---------+ +------+ +--------+             +-----------------------------+
```

---

## 2. Platform Capability Comparison

| Feature / Dimension | YouTube (Data API v3) | Instagram (Content Publishing API) | Facebook (Graph API Reels/Videos) |
| :--- | :--- | :--- | :--- |
| **Primary Endpoint** | `POST https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status` | `POST https://graph.facebook.com/v19.0/{ig-user-id}/media` followed by `POST .../{ig-user-id}/media_publish` | `POST https://graph.facebook.com/v19.0/{page-id}/video_reels` (or `/{page-id}/videos`) |
| **Account Requirement** | Google/YouTube Account with channel created | Instagram Business or Creator Account connected to a Facebook Page | Facebook Page (or User with Page Task permissions) |
| **Auth Protocol** | OAuth 2.0 User Consent | Meta OAuth 2.0 (Facebook Login for Business) | Meta OAuth 2.0 (Page Access Token) |
| **Required Scopes** | `https://www.googleapis.com/auth/youtube.upload`, `https://www.googleapis.com/auth/youtube` | `instagram_basic`, `instagram_content_publish`, `pages_show_list`, `pages_read_engagement` | `pages_manage_posts`, `pages_read_engagement`, `publish_video` |
| **Supported Video Ratios** | 9:16 (Shorts), 16:9 (Standard), 1:1, 4:5 | 9:16 (Reels recommended), 4:5, 1:1, 16:9 | 9:16 (Reels), 16:9, 1:1 |
| **Video Format / Codecs** | MP4 / MOV (H.264 / HEVC / VP9 + AAC) | MP4 / MOV (H.264 + AAC, 4:2:0 chroma) | MP4 / MOV (H.264 + AAC) |
| **Frame Rates** | 24, 25, 30, 48, 50, 60 fps | 24, 25, 30, 60 fps (variable frame rate unsupported) | 24, 30, 60 fps |
| **Max Video Duration** | 60s (Shorts) / 12 hours (Standard) | 90s (Reels via API) / 15 min (Video) | 60s (Reels) / 240 min (Standard) |
| **Max File Size** | 256 GB | 1 GB (Reels via API container) | 10 GB |
| **Hosting Model** | Direct binary upload (Resumable or Multipart) | Publicly accessible URL required by Meta container ingestion (or Session Chunked Upload) | Direct binary upload or URL ingestion |
| **Rate Limits** | 10,000 quota units / day (upload ~1,600 units; ~6 uploads/day on default quota) | 50 posts per 24 hours per Instagram account | Standard Facebook Graph API rate limits (200 calls/hour/user) |
| **Privacy Levels** | `public`, `unlisted`, `private` | Public (default for Business/Creator accounts) | Public, Unpublished (Draft/Scheduled) |
| **Manual Fallback URL** | `https://studio.youtube.com/channel/upload` | `https://www.instagram.com/` | `https://www.facebook.com/reels/create` |

---

## 3. Platform Technical Specifications

### 3.1 YouTube Data API v3
- **Authentication Flow:**
  - Standard OAuth 2.0 Authorization Code flow with PKCE or client credentials.
  - Refresh tokens stored securely; access token expires every 3600 seconds.
- **Upload Mechanism:**
  - Small files (< 5 MB): Multipart POST request directly to upload endpoint.
  - Production files (> 5 MB): Resumable chunked upload protocol (`uploadType=resumable`).
  - Request body includes:
    ```json
    {
      "snippet": {
        "title": "Shorts Title #Shorts",
        "description": "Video caption and hashtags #viral #shorts",
        "tags": ["shorts", "zezedit", "ai"],
        "categoryId": "22"
      },
      "status": {
        "privacyStatus": "public",
        "selfDeclaredMadeForKids": false
      }
    }
    ```
- **Detection as YouTube Short:**
  - YouTube automatically detects any video as a Short if:
    1. Aspect ratio is 9:16 (vertical) or 1:1 (square).
    2. Total duration is $\le 60$ seconds.
    3. `#Shorts` included in the title or description (recommended for instant indexing).

### 3.2 Instagram Content Publishing API (Meta Graph API)
- **Account Prerequisites:**
  - Instagram account must be converted to **Business** or **Creator**.
  - Instagram account must be linked to a Facebook Page.
- **Publishing Two-Step Container Architecture:**
  - **Step 1 — Create Media Container:**
    `POST https://graph.facebook.com/v19.0/{ig-user-id}/media`
    Parameters:
    - `media_type=REELS`
    - `video_url`: Accessible video URL, or hosted via temporary local proxy tunnel / S3 / cloud bucket.
    - `caption`: Formatted text with hashtags.
    - `share_to_feed`: `true` (optional: also displays on main grid).
    Response: `{"id": "{creation-id}"}`
  - **Step 2 — Status Polling:**
    `GET https://graph.facebook.com/v19.0/{creation-id}?fields=status_code`
    Status progression: `IN_PROGRESS` $\rightarrow$ `FINISHED` (or `ERROR`).
  - **Step 3 — Publish Container:**
    `POST https://graph.facebook.com/v19.0/{ig-user-id}/media_publish`
    Parameter: `creation_id={creation-id}`
    Response: `{"id": "{instagram-media-id}"}`

### 3.3 Facebook Reels Publishing API
- **Endpoint:** `POST https://graph.facebook.com/v19.0/{page-id}/video_reels`
- **Publishing Flow:**
  - Phase 1: Initialize session (`upload_phase=start`).
  - Phase 2: Upload binary bytes to the `upload_url` provided in Phase 1.
  - Phase 3: Finalize and publish (`upload_phase=finish`, `video_state=PUBLISHED`, `description=...`).

---

## 4. Manual Fallback Design & Security

Direct social API uploads frequently encounter external impediments:
1. Missing developer credentials or unverified app review status.
2. Instagram API restriction requiring an active public URL for media container fetching.
3. Daily quota exhaustion (especially YouTube 10,000 units default cap).
4. User preference to review, add native trending audio, or add platform-specific interactive stickers in mobile apps.

**ZEZEdit Manual Publishing Experience:**
- Instant download of the exact rendered MP4 with verified aspect ratio and codecs.
- Instant copy to clipboard for:
  - Video Title.
  - Description / Caption.
  - Comma-separated or space-separated hashtags.
- Direct quick-launch links opening the official upload studio in the user's browser.
- Guidance banner specifying ideal post settings and tags.

---

## 5. Security & Token Protection

1. **At-Rest Token Encryption:** All OAuth access tokens and refresh tokens in `social_accounts` are encrypted using Fernet symmetric encryption derived from `ZEZEDIT_SECRET_KEY` or application storage master key.
2. **Zero Plaintext Exposure:** Endpoints returning account metadata strip all tokens and secrets (`access_token`, `refresh_token`, `client_secret` never returned to frontend clients).
3. **Audit Trail:** Every publication attempt (both direct API and manual fallback export) is recorded in `social_publications` with timestamps, status, platform, and error messages if any.
