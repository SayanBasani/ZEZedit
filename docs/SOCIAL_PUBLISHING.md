# ZEZEdit 2.0 — Social Publishing, Security & SEO Guide

**Subsystem Root:** `backend/app/social/` · **Frontend:** `frontend/src/features/social/`  
**Feature Flag:** `ZEZEDIT_SOCIAL_PUBLISHING_ENABLED=true`

---

## 1. Credential Security & Encryption (`crypto.py`, `configuration.py`)

* **At-Rest Token & Secret Encryption:** Uses **AES-256-GCM** (`enc_v2:` prefix, random 96-bit nonce per encryption, AAD bound to `account_id` and `platform`) powered by `ZEZEDIT_SOCIAL_ENCRYPTION_KEY`.
* **DB-First App Credentials (No `.env` Edits Required):**
  * Platform OAuth credentials (`youtube` and `meta` for Instagram/Facebook) are stored encrypted in `social_platform_app_credentials`.
  * `list_platforms()`, `oauth.py`, and `preflight.py` check database credentials first and fall back to `.env` if absent.
  * Inside **Social Accounts → Add Account** (`SocialConnectionWizard.tsx`), missing credentials show an inline **App ID / App Secret form**, a 1-click copyable **Redirect URI**, and step-by-step Meta Developer Portal instructions.

---

## 2. Platform Capabilities & Requirements

| Platform | Connector | Upload Flow | External / Account Requirements |
| :--- | :--- | :--- | :--- |
| **YouTube** | `youtube.py` | Official YouTube Data API v3 `videos.insert` (`uploadType=resumable`), native `publishAt` scheduling (uploaded as `private` until scheduled UTC time). | Google Cloud OAuth 2.0 Client ID/Secret (`youtube.upload` scope). Unverified apps restrict uploads to `private`; verified channel features recommended. |
| **Instagram Reels** | `instagram.py` | Meta Graph API Reels container create → status poll → `media_publish`. | **Meta App ID/Secret**, **Instagram Business or Creator** account linked to a Facebook Page, **public HTTPS** media delivery URL (`ZEZEDIT_SOCIAL_PUBLIC_BASE_URL`), and Meta App Review for live external users. |
| **Facebook Reels** | `facebook.py` | Meta Graph API 3-phase Reels upload (init → binary upload → finish) using Page Access Token. | **Meta App ID/Secret**, Page `CREATE_CONTENT` permission, and Meta App Review for live external users. |

---

## 3. YouTube Daily Quota Guard (`scheduler.py`, `router.py`)

* **Why YouTube Fails After ~6 Uploads/Day:** Google's default YouTube Data API v3 quota is **10,000 units/day** (resets at midnight Pacific / ~08:00 UTC). Each `videos.insert` upload costs **1,600 units**, capping bursts at **6 videos/day**.
* **How ZEZEdit Prevents Failures:**
  * `GET /api/v1/social/publishing/youtube-quota` returns live remaining daily uploads (`remaining_today / 6`).
  * `BulkSchedulerService.create_batch()` tracks active/published YouTube uploads in the current 24-hour quota window, uploads up to today's remaining cap, and **automatically spaces overflow items** across subsequent daily quota reset windows.
  * `BulkArchivePublishModal` displays live remaining daily quota and warns before submitting batches exceeding today's budget.

---

## 4. Bulk Scheduling & Grounded SEO Metadata (`metadata/`)

* **Bulk Scheduling (`scheduler.py`):** Persistent `publication_batches` and `scheduled_publications` with DST-aware timezone handling (`zoneinfo`), idempotency keys, pause/resume/cancel/reorder/retry/overdue recovery, and exponential backoff.
* **SEO Metadata Engine (`seo_engine.py`, `generator.py`, `validators.py`, `policy_review.py`):**
  * **Strict Grounding:** Uses only clip transcript, visual scenes, entities, and user topic/context—strips deceptive virality bait (`guaranteed viral`, etc.) and unverified quote marks.
  * **Discovery Tag Expansion:** Mixes exact clip terms with viewer search-intent queries (`<topic> shorts`, `<topic> clip`, `<topic> edit`, `<topic> moment`, `action scene`, `youtube shorts`, `bangla shorts` / `hindi shorts`) up to YouTube's 500-character serialized tag limit.
  * **Hashtags & Interactive Prompts:** Generates up to 5 focused hashtags plus language-matched viewer discussion questions in English, Hindi, or Bengali.
  * **Platform Limits Enforced:** YouTube (`title <= 100`, `desc <= 5000 bytes`, `tags <= 500 chars`), Instagram (`caption <= 2200`, `hashtags <= 30`), Facebook (`hashtags <= 15`).
