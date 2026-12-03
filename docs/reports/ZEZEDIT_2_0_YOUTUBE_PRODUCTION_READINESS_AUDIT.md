# ZEZEdit 2.0 — YouTube Production Readiness Audit (YT-01)

**Audit Date:** 2026-12-02  
**Repository:** `D:\ZezEdit`  
**Branch:** `feat/bulk-media-social-publishing`  
**HEAD:** `732bcbf9ed7059f94fe544cbc1f2b433a3361a18`  
**Tag:** `v2.0.0-rc.1`  
**Scope:** Audit-only technical & functional assessment of the YouTube subsystem (OAuth, Resumable Upload, Privacy Safety, AI Metadata Quality, Publishing UI, Recovery, Documentation, and Regression). **No source code, docs, credentials, or production DB records were modified.**

---

## 1. Executive Summary

| Domain | Status | Summary Verdict |
| :--- | :--- | :--- |
| **YouTube Upload Readiness** | **FAIL** | Resumable upload does **not** actually resume (`offset = 0` hardcoded); `complete_publication` polls 12 times with `0.0s` delay (`outcome_unknown` on every real upload); category & made-for-kids are hardcoded. |
| **OAuth & Account Readiness** | **PARTIAL** | PKCE + state CSRF + AES-256-GCM encryption + channel binding are solid (`PASS`). Live connected account (`soc_5b2f9a345686`) has an expired access token (`2026-11-28`, HTTP 401 on read-only check); Google Cloud app is in Testing mode (unverified apps force uploads to `private` unless audited). |
| **Privacy & Publication Safety** | **FAIL** | Both `coordinator.py` and `SocialPublishModal.tsx` dangerously default to `"public"`. `complete_publication` never checks returned `status.privacyStatus` for mismatches against requested privacy. |
| **AI Metadata Quality** | **FAIL** | Ollama (`qwen3-vl:4b-instruct`) timed out/was unavailable (`8.0s`), triggering `deterministic_fallback` (`zezedit-grounded-v1`), which outputs repetitive template titles, English prefixes on Bengali/Hindi titles, ASCII-only keyword extraction (dropping Bengali/Hindi tags to `["Shorts"]`), and short generic descriptions. |
| **Description & Tag Budget Validation** | **FAIL** | `validators.py` and `youtube.py` sum tag lengths without counting commas (`len(",".join(tags))`), and check description length in characters rather than UTF-8 bytes (`len(desc.encode("utf-8"))`). |
| **Publishing UI & UX** | **PARTIAL** | Unsaved edits auto-save before submit (`PASS`); duplicate check & confirmation gate exist (`PASS`). Missing category, language, made-for-kids, and privacy mismatch alerts (`FAIL`). |
| **Documentation** | **PARTIAL** | Setup, OAuth, and credential security guides exist, but lack YouTube quota math (1,600 units/upload), Testing-mode `private` restriction details, 100/5000-byte/500-char metadata rules, and upload/processing troubleshooting. |
| **Controlled Real-Upload Readiness** | **NOT READY (BLOCKED)** | Must fix resumable offset probe, polling interval, and privacy default/verification before a controlled real upload test. |

---

## 2. YouTube Subsystem Architecture

- **Backend Core (`backend/app/social/`):**
  - `oauth.py` (`SocialOAuthManager`): Google OAuth 2.0 + PKCE (`S256`), CSRF state, channel discovery (`channels.list?mine=true`), token refresh.
  - `crypto.py` (`SocialCredentialCipher`): AES-256-GCM encryption (`enc_v2`) bound to `(account_id, platform)`.
  - `config.py`, `configuration.py`: `.env` + DB-backed OAuth credentials (`social_platform_app_credentials`).
  - `router.py`: REST API under `/api/v1/social/*` gated by `ZEZEDIT_SOCIAL_PUBLISHING_ENABLED`.
- **Metadata (`backend/app/social/metadata/`):**
  - `generator.py` (`EvidenceExtractor`, `MetadataGenerator`): Extracts clip-scoped transcript/scenes/characters; calls Ollama (`qwen3-vl:4b-instruct`) or `_deterministic_fallback`.
  - `validators.py`: Validates limits (`title_max=100`, `description_max=5000`, `tags` 500-char budget).
  - `policy_review.py`, `service.py`, `repository.py`: Safety review contract & SQLite draft persistence (`social_metadata_drafts`).
- **Publishing (`backend/app/social/publishing/`):**
  - `coordinator.py` (`MultiPublishCoordinator`): Pre-publish validation, idempotency, bounded concurrency (`BoundedSemaphore(2)`), token refresh, retry/reconciliation.
  - `youtube.py` (`YouTubePublishingConnector`): Official YouTube Data API v3 resumable upload (`videos/insert?uploadType=resumable`) & `videos.list` status polling.
  - `sync.py` (`PublishStatusSynchronizer`): 4-dimensional status sync (`remote_processing_status`, `remote_publication_status`, `visibility_status`, `sync_error`).
  - `repository.py`, `base.py`, `errors.py`: Job persistence (`social_publish_requests`, `social_publish_jobs`) and HTTP error classification.
- **Frontend (`frontend/src/features/social/`):**
  - `SocialAccountsPage.tsx`, `SocialConnectionWizard.tsx`, `SocialConfigurationCenter.tsx`
  - `SocialPublishModal.tsx`, `DestinationSelector.tsx`, `SocialMetadataAssistant.tsx`, `PublishingDashboard.tsx`, `PublicationDetailModal.tsx`

---

## 3. Complete Source-Code Execution Path

1. **Generated Export:** `exports` table (`status='completed'`), validated via `resolve_safe_export_file()` (`publishing/storage.py`).
2. **Publishing UI:** `SocialPublishModal.tsx` loads destinations (`DestinationSelector.tsx`), drafts (`SocialMetadataAssistant.tsx`), duplicate check (`duplicates.py`), and review contract (`fetchSocialReviewContract`).
3. **Metadata Generation:** `POST /api/v1/social/metadata/generate` -> `SocialMetadataService.generate_drafts()` -> `EvidenceExtractor.extract()` -> `MetadataGenerator.generate_for_platform()`.
4. **Metadata Review & Edit:** `SocialPublishModal.tsx` (`handleSaveSection3Draft` auto-saves dirty edits on publish) -> `updateSocialMetadataDraft()` -> `validate_platform_metadata()` + `policy_review.py`.
5. **Upload Request:** `handleConfirmMultiPublish()` -> `POST /api/v1/social/publishing/submit` -> `MultiPublishCoordinator.submit_publish_request()` -> creates `social_publish_requests` + `social_publish_jobs`.
6. **YouTube API Upload:** `MultiPublishCoordinator._execute_job_inner()` -> `YouTubePublishingConnector.validate_capabilities()` -> `validate_metadata()` -> `init_upload()` -> `execute_upload()`.
7. **Upload Processing & Remote Verification:** `YouTubePublishingConnector.complete_publication()` polls `videos.list?part=processingDetails,status`.
8. **Database Update & History:** `_finalize_job_result()` updates `social_publish_jobs` and records `social_publications` (`history.py`).

---

## 4. OAuth & Channel Verification

| Check | Classification | Evidence & Source |
| :--- | :--- | :--- |
| Auth URL, PKCE (`S256`), CSRF `state`, 15-min expiry | **PASS** (Source + Unit Test) | `oauth.py:201-280`, `test_social_stage8c_youtube_oauth.py` |
| Redirect URI validation | **PASS** (Source + Unit Test) | `oauth.py:179`, `config.py` |
| Code exchange & channel discovery (`channels.list?mine=true`) | **PASS** (Source + Unit Test) | `oauth.py:454-550` |
| Token encryption (`enc_v2` AES-256-GCM) | **PASS** (Source + Live DB Decrypt) | `crypto.py`, verified decrypt on `soc_5b2f9a345686` |
| Channel-to-account binding & selection | **PASS** (Source) | `coordinator.py:134-144`, `329-330` binds exact `account_id` (`UCFKQqySE0G7TNu8n63ZlaDA`) |
| Token refresh flow | **PARTIAL** (Source) | `oauth.py` & `coordinator.py:479-534` refresh on expiry, but stored token for `soc_5b2f9a345686` expired `2026-11-28T19:12:51+00:00` (live read-only `channels.list` returned HTTP 401 before refresh; DB not mutated per audit rules). |
| Google Cloud App Status & Quotas | **PARTIAL** (Config + Docs) | `.env` uses Google OAuth client; YouTube Data API v3 default quota is 10,000 units/day (~1,600 units per `videos.insert` = max ~6 uploads/day). Unverified Testing apps restrict uploads to `private`. |

---

## 5. Automated Upload Engine & 6. Resumable Upload Findings

- **Local Export Selection & Validation (`PASS` - Source):** `resolve_safe_export_file` checks path containment, existence, size, and SHA-256 (`coordinator.py:115-123`).
- **Chunk Size & Alignment (`PASS` - Source):** `PublishContext.chunk_size_bytes = 4 * 1024 * 1024` (4 MiB, exact multiple of Google's 256 KiB requirement; `youtube.py:201`).
- **CRITICAL FAIL — Resumable Upload Does Not Resume (`youtube.py:191-269`):**
  - `init_upload()` returns `ctx.remote_session_id` if already set (`line 121-122`), **but `execute_upload()` hardcodes `offset = 0` (`line 202`)**.
  - On retry after `upload_interrupted` (`YT_CHUNK_TIMEOUT` / `YT_UPLOAD_NETWORK_ERROR`), it **never issues `PUT session_id` with `Content-Range: bytes */<total>`** to query the `Range: bytes=0-<last>` header from YouTube. Re-sending `bytes 0-...` to an existing resumable URI fails or restarts.
- **CRITICAL FAIL — Processing Polling Fires Instantly With Zero Delay (`base.py:76-77`, `coordinator.py:325-341`, `youtube.py:294-366`):**
  - `PublishContext.poll_interval_seconds` defaults to `0.0` and `max_poll_attempts` defaults to `12`.
  - `MultiPublishCoordinator._execute_job_inner()` does **not** override `poll_interval_seconds`, so `complete_publication()` fires 12 `videos.list` calls in <1 second and immediately returns `status="outcome_unknown"` (`REMOTE_PROCESSING_UNCERTAIN`).
  - **Live DB Evidence:** All 4 real uploaded jobs in `zezedit.db` (`spjob_1b54cf1f1ad7` -> `reS4rLUvLhM`, `spjob_f28232bfdd0c` -> `ZR1ibbbzG_U`, `spjob_feef45b70d35` -> `cn3rj-ZruXQ`, `spjob_07f8bbb3f75d` -> `Ylv6DBkCxA0`) failed polling into `outcome_unknown` / `requires_user_action` for this exact reason.
- **Hardcoded Video Attributes (`PARTIAL` - Source):** `youtube.py:144,148` hardcodes `"categoryId": "22"` and `"selfDeclaredMadeForKids": False`, and omits `defaultLanguage` / `defaultAudioLanguage`.

---

## 7. Privacy Discrepancy Investigation (`M0-0syybMXw`)

- **Historical Video `M0-0syybMXw` (`UNVERIFIED` in current DB / `BLOCKED` live):**
  - No records for `M0-0syybMXw` exist in `social_publications` or `social_publish_jobs` in the current `D:\ZezEdit\storage\db\zezedit.db` (likely from an earlier pre-migration DB).
  - Read-only `videos.list?id=M0-0syybMXw` returned HTTP 401 because the stored token in `soc_5b2f9a345686` is expired (`2026-11-28`) and could not be refreshed in read-only audit mode.
- **Root Cause Found in Current Codebase (`FAIL` - Source):**
  1. **Dangerous `"public"` Default:** `coordinator.py:210` falls back to `"public"` if `privacy_settings` is missing a key, and `SocialPublishModal.tsx:80,322,450,1282` initializes YouTube `privacyStatus` to `'public'` instead of requiring an explicit user choice (or defaulting to `'private'`).
  2. **No Post-Upload Privacy Verification:** `youtube.py:300` (`complete_publication`) only queries `processingDetails,status` and **never compares `status.privacyStatus` against `ctx.privacy_status`**. Neither `coordinator.py` nor `sync.py` raises a mismatch alert if the remote privacy differs from the requested privacy.

---

## 8–12. AI Metadata Quality Audit & 5-Fixture Benchmark

### Architecture & Limitations (`generator.py`, `validators.py`)
- **Provider:** Calls Ollama `/api/generate` with `default_model = qwen3-vl:4b-instruct` and `ollama_timeout_seconds = 8.0`. When Ollama is offline or exceeds 8s, it silently falls back to `_deterministic_fallback` (`zezedit-grounded-v1`).
- **Prompt Gaps (`_build_prompt`, lines 342-363):** Truncates transcript to `1200` chars and scenes to `600` chars; omits `language`, `detected_entities`, `highlight_reason`, `aspect_ratio` (Short vs Long-form), and YouTube-specific structural/byte-limit rules.
- **Fallback Defects (`_deterministic_fallback`, lines 449-616):**
  - Prepends English templates (`"Inside this moment: ..."`, `"Key Takeaway: ..."`, `"Guide: ..."`) regardless of video language.
  - `_extract_grounded_keywords` uses `[A-Za-z][A-Za-z0-9]{2,20}` — **drops all non-Latin (Bengali, Hindi) words completely**.
- **Validation Bugs (`validators.py:107,126` & `youtube.py:103`):**
  - **Tag budget:** Computes `sum(len(t) for t in tags_list)` instead of `len(",".join(tags))` (misses comma separators).
  - **Description limit:** Checks `len(desc) > 5000` (character count) instead of `len(desc.encode("utf-8")) > 5000` (YouTube's UTF-8 byte limit).

### 5-Fixture Benchmark Results (Executed `2026-12-02` via `MetadataGenerator`)

| Fixture | Mode | Title Sample & Length | Desc (Chars / UTF-8 Bytes) | Tags (Count / `sum` / `comma_len`) | Quality Assessment |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1. Bengali Short** | `deterministic_fallback` | `কলকাতার সেরা ফুচকা চ্যালেঞ্জ!` (29c); Alt: `Guide: কলকাতার...` | 68c / 172B | 1 (`['Shorts']`, 6 / 6) | **FAIL:** English alt prefixes; 0 Bengali tags due to ASCII regex. |
| **2. English Educational** | `deterministic_fallback` | `How Binary Search Runs in O(log n) Time` (39c); Alt: `How: How Binary...` | 123c / 123B | 6 (`['How','Binary','Search','Runs','log','Time']`, 26 / 31) | **FAIL:** Duplicate word prefix (`How: How...`); low-value single-word tags. |
| **3. Hindi Comedy** | `deterministic_fallback` | `जब गेम में गाड़ी पानी में गिर गई` (32c); Alt: `Guide: जब गेम...` | 62c / 148B | 1 (`['Shorts']`, 6 / 6) | **FAIL:** English `"Guide:"` prefix on Hindi comedy; 0 Hindi tags. |
| **4. Tech Demo** | `deterministic_fallback` | `Auto-Reframing 16:9 Video to 9:16 Locally` (41c); Alt: `Auto: Auto-Reframing...` | 126c / 126B | 6 (`['Auto','Reframing','Locally','Here','load','horizontal']`, 38 / 43) | **FAIL:** Repetitive prefix (`Auto: Auto...`); noisy tag `'Here'`. |
| **5. Long-form Video** | `deterministic_fallback` | `Complete Documentary: Building Solar Microgrids...` (62c); Alt: `Complete: Complete...` | 365c / 365B | 6 (`['Complete','Documentary','Building','Solar','Microgrids','Rural']`, 47 / 52) | **FAIL:** No chapters, no structured summary, underutilized description & tag budget. |

---

## 13. Publishing UI Findings (`SocialPublishModal.tsx`, `PublishingDashboard.tsx`)

- **Verified via Source + Vitest (`PARTIAL` — not yet live-browser verified with real upload):**
  - **Works (`PASS`):** Export selection, channel display (`DestinationSelector.tsx`), metadata generation & regeneration, title alternative selection, editing title/description/tags, tag budget display (`tags.join(',').length` in `SocialPublishModal.tsx:390`), auto-saving dirty edits before submit (`lines 441-445`), confirmation gate, progress/status dashboard (`PublishingDashboard.tsx`), manual fallback.
  - **Missing/Broken (`FAIL`):**
    1. Defaults YouTube `privacyStatus` to `'public'` (`line 80`) instead of requiring explicit selection or defaulting to `'private'`.
    2. Missing UI controls for YouTube **Category**, **Video/Audio Language**, and **Made for Kids** declaration.
    3. `PublishingDashboard.tsx` does not surface a **Privacy Mismatch** alert if `job.visibility_status !== job.privacy_status`.
    4. `SocialPublishModal.tsx` still displays `tagsBudgetUsed` as `tags.join(',').length` while backend `validators.py` checks `sum(len(t))` (frontend/backend mismatch).

---

## 14. Upload Recovery & Duplicate Prevention

- **Idempotency & Pre-Submit Duplicate Check (`PASS` - Source + Unit Test):** `submit_publish_request` checks `idempotency_key` and `DuplicateDetector.check_duplicates` (SHA-256 + export history).
- **Resumable Retry & `outcome_unknown` (`PARTIAL` - Source):**
  - If `complete_publication` times out or final chunk times out (`YT_FINAL_CHUNK_TIMEOUT`), job transitions to `outcome_unknown` with `remote_media_id` or `remote_session_id` preserved, and `retry_job` checks `synchronizer.sync_job` if `remote_media_id` is set.
  - **Gap (`FAIL`):** If the final chunk succeeds on YouTube's server **but the HTTP 200/201 response is lost**, `remote_media_id` is `None` (only `remote_session_id` is saved). Calling `reconcile_status` returns `None` when `remote_media_id` is `None` (`youtube.py:369`), and `execute_upload` does not probe `Content-Range: bytes */total` on `remote_session_id` (which returns `200`/`201` with the `video_id` if already finalized, or `308` with `Range` if partial!).

---

## 15. Documentation Audit

Inspected `ZEZEDIT_SOCIAL_ACCOUNT_SETUP_GUIDE.md`, `ZEZEDIT_SOCIAL_APPLICATION_CONFIGURATION.md`, `ZEZEDIT_2_0_SOCIAL_PUBLISHING_SETUP_AND_OPERATIONS.md`, `ZEZEDIT_SOCIAL_CREDENTIAL_SECURITY.md`:
- **Present (`PASS`):** OAuth setup `.env` vars, redirect URIs, Testing-mode `private` note, AES-256-GCM security, manual fallback, subsystem removal.
- **Missing/Outdated (`PARTIAL`):**
  1. No documentation of YouTube Data API v3 **daily quota cost** (10,000 units/day; ~1,600 units per `videos.insert`).
  2. No user-facing guide on **reviewing/editing AI metadata**, **UTF-8 byte limits (5,000B)**, **500-char comma-separated tag budget**, or **category/language/made-for-kids**.
  3. No troubleshooting guide for `outcome_unknown` / `REMOTE_PROCESSING_UNCERTAIN`, HTTP 400 `uploadLimitExceeded` ("exceeded the number of videos they may upload"), or privacy mismatch.

---

## 16. Regression Test Results

All tests executed read-only on `2026-12-02` without modifying source or test files:
- **Backend YouTube/Social Suites** (`pytest test_social_stage2_oauth_and_accounts.py test_social_stage4_metadata.py test_social_stage6_publishing.py test_social_stage8c_youtube_oauth.py test_social_stage8f1_acceptance.py -q`): **28 passed** in `23.33s` (exit code `0`).
- **Frontend Social Suites** (`vitest run src/test/socialStage3DestinationSelector.test.tsx src/test/socialStage4MetadataAssistant.test.tsx src/test/socialStage6Publishing.test.tsx src/test/socialStatusSynchronization.test.tsx src/test/socialDuplicateDetection.test.tsx`): **5 test files, 20 passed** in `3.18s` (exit code `0`; expected `console.warn` stderr from mocked duplicate-check URL in jsdom).

---

## 17. Known Defects & 18. External Blockers

### Critical Defects
1. **D1 (`youtube.py:202`):** `execute_upload` hardcodes `offset = 0` and never probes `Content-Range: bytes */<total>` to resume interrupted sessions or recover lost final-chunk responses.
2. **D2 (`base.py:76`, `coordinator.py:325`):** `poll_interval_seconds` defaults to `0.0`, causing `complete_publication` to exhaust 12 polls in <1s and fail every real upload into `outcome_unknown`.
3. **D3 (`coordinator.py:210`, `SocialPublishModal.tsx:80,322`):** Defaults privacy to `"public"` instead of requiring explicit user selection / safe `"private"` default, and never verifies returned `status.privacyStatus` against requested privacy.
4. **D4 (`generator.py:449-616`):** Fallback keyword extractor is ASCII-only (breaks Bengali/Hindi tags), alt titles prepend English prefixes to non-English titles and duplicate first words, and Ollama `8.0s` timeout is too short for `qwen3-vl:4b-instruct` on CPU.
5. **D5 (`validators.py:107,126`, `youtube.py:103`):** Tag budget omits commas; description limit checks characters instead of UTF-8 bytes.
6. **D6 (`youtube.py:144,148`, `SocialPublishModal.tsx`):** `categoryId` (`"22"`) and `selfDeclaredMadeForKids` (`False`) are hardcoded with no UI controls; `defaultLanguage` is omitted.

### External Blockers
- **B1:** Google Cloud OAuth app in Testing mode forces uploaded videos to `private` until Google YouTube API Services compliance audit is approved.
- **B2:** Connected channel (`UCFKQqySE0G7TNu8n63ZlaDA`) hit YouTube's daily channel upload limit (`HTTP 400: The user has exceeded the number of videos they may upload`) during prior Nov 28 testing, and its stored token expired (`2026-11-28`, needs refresh/re-auth before live API tests).

---

## 19–21. Recommended Changes, Exact Files & Roadmap

| Priority | Change | Exact Files |
| :--- | :--- | :--- |
| **P0** | Implement true resumable `Content-Range: bytes */<total>` probe in `execute_upload` + `reconcile_status` so interrupted uploads resume from exact byte offset and lost final-chunk responses recover `video_id` without duplicate upload. | `backend/app/social/publishing/youtube.py` |
| **P0** | Set production polling defaults (`poll_interval_seconds = 5.0`, `max_poll_attempts = 24` in `coordinator.py` while keeping `0.0` in `PublishContext` for fast unit tests) and verify `status.privacyStatus == ctx.privacy_status` in `complete_publication` & `sync.py`. | `backend/app/social/publishing/coordinator.py`, `backend/app/social/publishing/youtube.py`, `backend/app/social/publishing/sync.py` |
| **P0** | Remove `"public"` default: require explicit privacy selection (or default UI to `'private'`, backend reject missing `privacy_settings`), and surface privacy mismatch alerts in UI. | `backend/app/social/publishing/coordinator.py`, `frontend/src/features/social/SocialPublishModal.tsx`, `frontend/src/features/social/PublishingDashboard.tsx` |
| **P1** | Fix UTF-8 byte description check (`len(desc.encode("utf-8")) <= 5000`) and comma-aware tag budget (`len(",".join(tags)) <= 500`); upgrade `MetadataGenerator` prompt (language, entities, Short vs Long-form) and multilingual fallback (Unicode `\w+` keywords, natural non-repetitive alt titles). | `backend/app/social/metadata/validators.py`, `backend/app/social/metadata/generator.py`, `backend/app/social/publishing/youtube.py` |
| **P1** | Expose YouTube Category, Video Language, and Made-for-Kids controls in metadata/publish modal and forward them in `youtube.py:init_upload`. | `frontend/src/features/social/SocialPublishModal.tsx`, `backend/app/social/publishing/youtube.py`, `backend/app/social/metadata/schemas.py` |
| **P2** | Update YouTube docs (quotas, Testing-mode `private` behavior, UTF-8/tag budgets, troubleshooting `outcome_unknown` & upload limits). | `docs/integrations/ZEZEDIT_SOCIAL_ACCOUNT_SETUP_GUIDE.md`, `docs/integrations/ZEZEDIT_SOCIAL_APPLICATION_CONFIGURATION.md`, `docs/releases/ZEZEDIT_2_0_SOCIAL_PUBLISHING_SETUP_AND_OPERATIONS.md` |

---

## 22. Controlled Real-Upload Test Plan (Requires Separate Authorization)

**Prerequisite:** Complete P0/P1 fixes above and refresh/re-authorize `soc_5b2f9a345686` (verify channel upload quota is available).
1. Select a short (5–10s) synthetic or existing completed MP4 export.
2. Generate & review YouTube metadata in `SocialPublishModal.tsx` (verify title ≤ 100 chars, UTF-8 desc ≤ 5,000 bytes, comma-joined tags ≤ 500 chars, category, language, made-for-kids).
3. Explicitly select **`private`** privacy and confirm upload.
4. Observe live chunked upload progress, `complete_publication` polling until `processed` / `published`, and `videos.list` verification confirming `status.privacyStatus == "private"`.
5. Verify `social_publish_jobs`, `social_publications`, and `PublishingDashboard.tsx` show accurate final state and URL.
