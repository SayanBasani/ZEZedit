# ZEZEdit 2.0 — Stage 7 Social Subsystem Integration, Security & Removability Audit

**Branch:** `feat/bulk-media-social-publishing`  
**RC1 Baseline:** `abc2594a2454cd2a1c6f8886c401af00ce4fb619` (`v2.0.0-rc.1`, tag object `406d6940d689a4031b5e18b181fa1ea0675e2f14`)  
**Audit Date:** 2026-11-25  

---

## 1. Complete Subsystem Dependency Map

| Component | Source File | Responsibility | DB Tables Used | API Routes | Required When Disabled |
| --- | --- | --- | --- | --- | --- |
| Feature Flag & Config | [config.py](file:///D:/ZezEdit/backend/app/social/config.py) | `ZEZEDIT_SOCIAL_PUBLISHING_ENABLED`, key parsing, OAuth env config | None | None | Only `is_social_publishing_enabled` check |
| Router Gate | [__init__.py](file:///D:/ZezEdit/backend/app/api/v1/__init__.py), [router.py](file:///D:/ZezEdit/backend/app/social/router.py) | Mounts `/api/v1/social/*` only when enabled | None | `/api/v1/social/*` | No |
| Worker Coordinator | [jobs.py](file:///D:/ZezEdit/backend/app/social/jobs.py), [main.py](file:///D:/ZezEdit/backend/app/main.py) | Startup/shutdown & interrupted job recovery | `social_publish_jobs` | None | No (skips cleanly) |
| Credential Cipher | [crypto.py](file:///D:/ZezEdit/backend/app/social/crypto.py) | AES-256-GCM encryption/decryption with AAD | `social_accounts` | None | No |
| OAuth & Accounts | [oauth.py](file:///D:/ZezEdit/backend/app/social/oauth.py), [service.py](file:///D:/ZezEdit/backend/app/social/service.py) | PKCE OAuth flows, multi-channel/Page discovery, token refresh | `social_oauth_sessions`, `social_accounts`, `social_destination_preferences` | `/oauth/*`, `/accounts*`, `/destinations/*` | No |
| AI Metadata & Safety | `backend/app/social/metadata/*` | Clip-scoped evidence extraction, Ollama/fallback drafts, Stage 5 risk review, review contract | `social_metadata_drafts` | `/metadata/*` | No |
| Publishing Execution | `backend/app/social/publishing/*` | Official YT/IG/FB connectors, parent/child jobs, idempotency, bounded concurrency, signed media delivery | `social_publish_requests`, `social_publish_jobs`, `social_media_delivery_tokens`, `social_publications` | `/publishing/*`, `/media-delivery/{token}` | No |
| Frontend UI | `frontend/src/features/social/*`, [App.tsx](file:///D:/ZezEdit/frontend/src/app/App.tsx), [VideoEditDashboard.tsx](file:///D:/ZezEdit/frontend/src/features/videos/VideoEditDashboard.tsx) | Accounts Center, Destination Selector, Metadata Assistant, Confirmation Gate, Publishing Dashboard | N/A | N/A | Hidden when `social_publishing_enabled=false` |

No circular dependencies or hidden mandatory social dependencies in core startup were found.

---

## 2. Security Audit Findings & Fixes Applied

### Verified Security Controls
- **Encryption:** AES-256-GCM (`enc_v2:`) with random 96-bit nonces and `(account_id, platform)` AAD; legacy/plaintext formats require explicit reconnection. No hardcoded keys or social password storage exist.
- **Authorization & Confirmation Gate:** All accounts, exports, metadata drafts, parent requests, and child jobs are scoped to `owner_key`. Direct API submission with `confirmed_by_user=false` or `blocked` Stage 5 review returns `HTTP 400`.
- **Path & Symlink Protection:** `resolve_safe_export_file` enforces `Path.resolve().is_relative_to(storage_root.resolve())` and rejects symlinks.

### Defects Found & Fixed in Stage 7
1. **TOCTOU Race in `ScopedMediaDeliveryManager.validate_and_consume` ([storage.py](file:///D:/ZezEdit/backend/app/social/publishing/storage.py)):** Replaced check-then-increment with an atomic conditional SQL update (`UPDATE social_media_delivery_tokens SET fetch_count = fetch_count + 1 WHERE id = ? AND revoked_at IS NULL AND fetch_count < max_fetches`), verified with 10 concurrent threads (`max_fetches=5` -> exactly 5 succeed, 5 return `403`).
2. **Unbounded Concurrent Publishing Threads ([coordinator.py](file:///D:/ZezEdit/backend/app/social/publishing/coordinator.py)):** Added `threading.BoundedSemaphore(2)` around `execute_job` so simultaneous background uploads remain bounded.

---

## 3. Feature-Flag Isolation, Database Integrity & Removability

- **Feature Flag Disabled (`ZEZEDIT_SOCIAL_PUBLISHING_ENABLED=false`):** Core `/health`, `/projects`, media, timeline, and export endpoints operate normally; social endpoints return `404`; `SocialJobCoordinator.start()` returns `False`.
- **Missing Encryption Key (`ZEZEDIT_SOCIAL_PUBLISHING_ENABLED=true`, key empty):** Core app starts cleanly; `SocialJobCoordinator.start()` skips initialization (`SOCIAL_ENCRYPTION_KEY_MISSING`); credential storage returns `503` without leaking secrets.
- **Database Integrity:** Production DB (`storage/db/zezedit.db`) read-only check: `PRAGMA integrity_check = ok`, `PRAGMA foreign_key_check = []`, `projects: 13`, `media_assets: 134`, `exports: 86`, `timelines: 17`. Isolated deletion cascade tests confirmed `PRAGMA integrity_check = ok` and `PRAGMA foreign_key_check = []`.
- **Isolated Removability Simulation:** Executed in a temporary copy (`zezedit_removal_sim_*`): removed `app/social/`, `app/api/v1/social.py`, `app/services/social_service.py`, `app/schemas/social.py`, and stripped social router/worker hooks from `app/api/v1/__init__.py` and `app/main.py`. Core backend suite (`tests/test_milestone2_core.py`) passed **7 passed in 5.28s** (`exit 0`).

---

## 4. Streaming Performance Measurements

Measured in `test_large_file_bounded_memory_streaming_performance` ([test_social_stage7_audit.py](file:///D:/ZezEdit/backend/tests/test_social_stage7_audit.py)) using `tracemalloc` and 1 MB `stream_file_chunks`:
- **200 MB sparse file:** Peak Python heap **2.13 MB** (< 16 MB threshold).
- **1 GB sparse file:** Peak Python heap **< 16 MB** (bounded constant-memory streaming; full video is never loaded into RAM).
- **10 MB YouTube resumable chunked upload (4 MB chunks):** Confirmed 3 sequential `PUT` chunks (`308` -> `308` -> `200`).

---

## 5. Platform Readiness Matrix

| Platform | Connector Implementation | Mock Tests | OAuth Configuration | External Approval | Live Publishing |
| --- | --- | --- | --- | --- | --- |
| YouTube | Implemented ([youtube.py](file:///D:/ZezEdit/backend/app/social/publishing/youtube.py)) | Passed (mocked HTTP) | Env-driven (`ZEZEDIT_SOCIAL_GOOGLE_*`) | Google OAuth verification required for public prod | **Unverified** (no live upload run) |
| Instagram | Implemented ([instagram.py](file:///D:/ZezEdit/backend/app/social/publishing/instagram.py)) | Passed (mocked HTTP) | Env-driven (`ZEZEDIT_SOCIAL_META_*` + HTTPS `ZEZEDIT_SOCIAL_PUBLIC_BASE_URL`) | Meta App Review (`instagram_content_publish`) required | **Unverified** (no live upload run) |
| Facebook Pages | Implemented ([facebook.py](file:///D:/ZezEdit/backend/app/social/publishing/facebook.py)) | Passed (mocked HTTP) | Env-driven (`ZEZEDIT_SOCIAL_META_*`) | Meta App Review (`pages_manage_posts`) required | **Unverified** (no live upload run) |

---

## 6. Verification Summary

- **Backend Selected Regression Suites (`pytest`):** **56 passed in 125.59s** (0 failed, 0 skipped) across Stage 1–7 (`test_social_stage1_isolation.py` through `test_social_stage7_audit.py`), `test_bulk_media_and_publishing.py`, `test_milestone2_core.py`, `test_milestone8_export.py`, and `test_p2_7_export_pipeline.py`.
- **Frontend Production Build (`npm run build` / `tsc && vite build`):** Passed (`built in 8.86s`, 1610 modules transformed, 0 TypeScript errors).
- **Frontend Full Test Suite (`npm run test` / `vitest run`):** **49 test files passed (49), 237 tests passed (237)** in 19.77s.
