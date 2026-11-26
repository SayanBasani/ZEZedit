# ZEZEdit 2.0 — Stage 4 AI Social Metadata Assistant Report

**Branch:** `feat/bulk-media-social-publishing`  
**RC1 Baseline:** `abc2594a2454cd2a1c6f8886c401af00ce4fb619` (`v2.0.0-rc.1`)  
**Scope:** Clip-scoped evidence extraction, platform-specific AI metadata generation with deterministic fallback, risk review, isolated draft persistence, and frontend metadata editor.

---

## 1. Architecture & Isolation

- **Backend Package (`backend/app/social/metadata/`):**
  - `schemas.py` — `ClipEvidenceBundle`, `MetadataVariant`, `MetadataValidationResult`, `RiskReviewIssue`, `SocialMetadataDraftResponse`.
  - `validators.py` — Configurable `PLATFORM_LIMITS` (YouTube 100/5000, Instagram 2200/30 hashtags, Facebook 63206/480-char fold advisory — verified 2026-11-25) and hashtag normalization/format validation.
  - `policy_review.py` — Conservative risk review (`passed`, `warning`, `needs_review`, `blocked`) checking virality promises, unsupported endorsement claims, sensitive topic signals, copyright audio signals, and missing clip evidence, with explicit non-legal-advice disclaimer.
  - `generator.py` — `EvidenceExtractor` (strictly filtering `transcript_segments`, `visual_observations`, and `character_observations` to `[clip_start_time, clip_end_time]`) + `MetadataGenerator` (Ollama `/api/generate` JSON mode with safe repair and deterministic grounded fallback).
  - `repository.py` & `service.py` — Isolated draft persistence and ownership/relationship enforcement.
- **Database Migration:** [0035_social_metadata_drafts.sql](file:///D:/ZezEdit/backend/migrations/0035_social_metadata_drafts.sql) — Additive `social_metadata_drafts` table keyed by `(owner_key, export_id, platform)` with `ON DELETE CASCADE` from `projects`/`exports`. Deleting a draft never affects exports, source media, or projects.

---

## 2. API Endpoints Added (Gated by `ZEZEDIT_SOCIAL_PUBLISHING_ENABLED`)

- `POST /api/v1/social/metadata/generate`
- `GET /api/v1/social/metadata/{export_id}`
- `PUT /api/v1/social/metadata/{export_id}/{platform}`
- `POST /api/v1/social/metadata/{export_id}/{platform}/select-variant`
- `POST /api/v1/social/metadata/{export_id}/{platform}/regenerate`
- `POST /api/v1/social/metadata/{export_id}/{platform}/restore`
- `POST /api/v1/social/metadata/{export_id}/{platform}/review`

---

## 3. Frontend Integration

- Created [SocialMetadataAssistant.tsx](file:///D:/ZezEdit/frontend/src/features/social/SocialMetadataAssistant.tsx) with platform tabs, optional topic/tone/audience inputs, source-evidence summary, variant switcher (`Recommended`, `Engaging & Conversational`, `Curiosity-Driven`), per-field `Regen` and `Copy` buttons, live character counters, draft status badges, and Validation & Risk Review panel.
- Integrated `DestinationSelector` (Stage 3) and `SocialMetadataAssistant` (Stage 4) into [SocialPublishModal.tsx](file:///D:/ZezEdit/frontend/src/features/social/SocialPublishModal.tsx), strictly gated by `socialPublishingEnabled`.

---

## 4. Verification Summary

- **SQLite Migration `0035` (`social_metadata_drafts`):** Applied cleanly in isolated test databases (`migration version=0035`).
- **Backend Regression Suite (`pytest`):** **44 passed in 57.87s** across:
  - `backend/tests/test_social_stage4_metadata.py` (4 passed)
  - `backend/tests/test_social_stage3_destinations.py` (3 passed)
  - `backend/tests/test_social_stage2_oauth_and_accounts.py` (7 passed)
  - `backend/tests/test_social_stage1_isolation.py` (5 passed)
  - `backend/tests/test_bulk_media_and_publishing.py` (5 passed)
  - `backend/tests/test_milestone2_core.py` (7 passed)
  - `backend/tests/test_milestone8_export.py` (7 passed)
  - `backend/tests/test_p2_7_export_pipeline.py` (6 passed)
- **Frontend Build (`tsc && vite build`):** Passed (`✓ built in 5.93s`, 1609 modules transformed, 0 TypeScript errors).
- **Frontend Test Suite (`vitest run`):** **47 test files passed (47), 232 tests passed (232)** in 33.33s, including [socialStage4MetadataAssistant.test.tsx](file:///D:/ZezEdit/frontend/src/test/socialStage4MetadataAssistant.test.tsx).

---

## 5. Known Limitations

- Live AI output quality depends on the user's configured local Ollama model when online; when offline or malformed, deterministic fallback produces conservative, clip-grounded copy.
- Risk review is advisory only and does not determine copyright ownership or guarantee platform moderation approval.
- Final multi-destination publishing execution belongs to Stage 6.
