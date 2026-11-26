# ZEZEdit 2.0 — Stage 5 Content Safety & Platform Policy-Risk Review Report

**Branch:** `feat/bulk-media-social-publishing`  
**RC1 Baseline:** `abc2594a2454cd2a1c6f8886c401af00ce4fb619` (`v2.0.0-rc.1`)  
**Policy Config Version:** `2026-11-25.1`

> **Important Notice:** This review system is informational and advisory only. It cannot guarantee platform approval, copyright clearance, legal compliance, or monetization eligibility.

---

## 1. Risk Taxonomy

| Status | Meaning | Example Triggers |
| --- | --- | --- |
| `passed` | No issue was detected by the checks performed. Does **not** guarantee platform safety or approval. | All technical and heuristic checks clear |
| `warning` | Potentially undesirable issue detected; available evidence does not justify blocking. | Duplicate hashtags, fold-length advisories, keyword repetition, unresolved music signal, limited clip evidence |
| `needs_review` | Material uncertainty or potentially serious concern requiring human judgment. | Unsupported numeric/statistical claims, unverified quoted speech, implied endorsements, sensitive topics (including educational/quoted context), PII detection, third-party watermark/brand signals |
| `blocked` | Narrowly defined deterministic application restriction with explicit `rule_id`, explanation, and remediation. | Empty required title/caption/description, hard character/hashtag limit exceeded, explicit dangerous/self-harm instructional phrasing |

---

## 2. Deterministic Rules & Clip-Evidence Accuracy

Implemented in [policy_review.py](file:///D:/ZezEdit/backend/app/social/metadata/policy_review.py) extending Stage 4 rather than creating a duplicate engine:
- **Technical & Platform Validation:** Hard limits and fold advisories from [validators.py](file:///D:/ZezEdit/backend/app/social/metadata/validators.py), enriched with `rule_id`, `affected_field`, `suggested_remediation`, and concrete `suggested_replacement` (e.g. deduplicated hashtags).
- **Clip-Evidence Accuracy:**
  - Quoted dialogue (`"..."`) checked against clip-scoped `transcript_segments` (`UNVERIFIED_QUOTED_DIALOGUE`), distinguishing missing transcript from verbatim mismatch.
  - Numeric/statistical claims (`99%`, `$500`, `10x`) checked against clip evidence (`UNSUPPORTED_NUMERIC_CLAIM`), distinguishing unsupported claims from confirmed falsehoods.
  - Endorsement/sponsorship phrases (`UNSUPPORTED_ENDORSEMENT_CLAIM`, `IG_BRANDED_CONTENT_DISCLOSURE`) and unverified tutorial/demonstration promises (`UNSUPPORTED_DEMONSTRATION_CLAIM`).
  - Absent transcript never implies speech is absent (`LIMITED_CLIP_EVIDENCE` advisory).
- **Sensitive Content & Privacy:**
  - Context-aware detection for educational, reporting, and quoted contexts (`SENSITIVE_TOPIC_SIGNAL` -> `needs_review`, not automatic endorsement).
  - Unambiguous dangerous/self-harm instructions (`SENSITIVE_DANGEROUS_INSTRUCTION` -> `blocked`).
  - Misleading financial/health guarantees (`SENSITIVE_SCAM_OR_HEALTH_FINANCIAL`).
  - PII detection (`PRIVACY_PII_DETECTED`) with masked snippets (`ab***yz`) so raw PII is not logged.

---

## 3. AI-Assisted Checks

- Optional bounded AI review (`run_ai_review=True`) via Ollama `/api/generate` with an 8-second timeout and strict Pydantic schema validation (`_AIReviewOutput`).
- AI findings are capped at `warning` or `needs_review` with `confidence="uncertain"` and `human_review_recommended=True`; AI output can never produce a `blocked` decision.
- Provider unavailability (HTTP errors), timeouts, or malformed JSON fall back cleanly to deterministic checks without breaking metadata editing or startup.

---

## 4. Platform Policy Sources & Verification Dates

Defined in [platform_policies.py](file:///D:/ZezEdit/backend/app/social/metadata/platform_policies.py) (all verified **2026-11-25**):

| Platform | Rule IDs | Source Type | Source URL |
| --- | --- | --- | --- |
| YouTube Shorts | `YT_TITLE_REQUIRED`, `YT_TITLE_MAX_LENGTH`, `YT_DESCRIPTION_MAX_LENGTH`, `YT_HASHTAG_OVER_TAGGING`, `YT_MISLEADING_METADATA`, `YT_TITLE_MOBILE_FOLD` | `technical_requirement`, `published_policy`, `advisory_best_practice` | https://support.google.com/youtube/answer/2801973 |
| Instagram Reels | `IG_CAPTION_REQUIRED`, `IG_CAPTION_MAX_LENGTH`, `IG_CAPTION_FOLD_ADVISORY`, `IG_HASHTAG_RECOMMENDATION`, `IG_BRANDED_CONTENT_DISCLOSURE` | `technical_requirement`, `published_policy`, `advisory_best_practice` | https://help.instagram.com/477434105621119 & https://help.instagram.com/116947042301556 |
| Facebook Reels | `FB_DESCRIPTION_REQUIRED`, `FB_DESCRIPTION_MAX_LENGTH`, `FB_DESCRIPTION_FOLD_ADVISORY`, `FB_UNORIGINAL_CONTENT_SIGNAL` | `technical_requirement`, `published_policy`, `advisory_best_practice` | https://transparency.meta.com/policies/community-standards/ & https://www.facebook.com/help/publisher/monetization-policies |

Internal accuracy/safety/PII heuristics are explicitly tagged `rule_source_type="internal_heuristic"`.

---

## 5. Copyright Limitations

- `COPYRIGHT_AUDIO_UNRESOLVED` (`warning`) and `COPYRIGHT_BRAND_OR_REUSE_SIGNAL` / `FB_UNORIGINAL_CONTENT_SIGNAL` (`needs_review`) surface conservative signals from clip evidence and metadata.
- ZEZEdit does **not** claim to detect all copyrighted material, prove infringement, predict platform Content ID/copyright claims, certify content as copyright-free, or alter audio/video tracks.

---

## 6. Cache, Invalidation, Persistence & Privacy

- **Content/Evidence Hashing:** `compute_metadata_hash`, `compute_evidence_hash`, and `compute_review_cache_key` (including `POLICY_CONFIG_VERSION` and AI mode). Unchanged reviews return `cached=True` without repeating AI calls; any metadata edit, evidence change, or policy version bump invalidates the cache.
- **No Unnecessary DB Migration:** Review results, hashes, cache keys, and user acknowledgement (`acknowledged_by_user`, `acknowledged_at`, `acknowledged_metadata_hash`) are stored in the existing isolated `social_metadata_drafts.validation_json` column ([0035_social_metadata_drafts.sql](file:///D:/ZezEdit/backend/migrations/0035_social_metadata_drafts.sql)), scoped by `(owner_key, export_id, platform)`.
- **Privacy & Isolation:** All endpoints remain gated behind `ZEZEDIT_SOCIAL_PUBLISHING_ENABLED`. No raw OAuth tokens, credentials, or internal AI prompts are persisted or returned.

---

## 7. API Contract & Frontend Experience

- **Updated/New Endpoints (`backend/app/social/router.py`):**
  - `POST /api/v1/social/metadata/{export_id}/{platform}/review` (supports `run_ai_review`, `force_refresh`, and backward-compatible `?project_id=...`)
  - `POST /api/v1/social/metadata/{export_id}/{platform}/acknowledge`
  - `GET /api/v1/social/metadata/{export_id}/review-contract` (reusable Stage 6 readiness contract: `review_exists`, `is_stale`, `unresolved_warnings_count`, `needs_review_count`, `has_blocking_issues`, `user_acknowledged`, `acknowledgement_valid`)
- **Frontend ([SocialMetadataAssistant.tsx](file:///D:/ZezEdit/frontend/src/features/social/SocialMetadataAssistant.tsx)):**
  - Displays overall summary across selected platforms (`Warnings`, `Human Review`, `Blocked`), per-platform status, stale-review notice when unsaved edits exist, expandable issue details, one-click `Accept Suggestion` / `Reject` (never silently altering text), `Re-run Review` with optional `AI-assisted check` toggle, and `Acknowledge Human-Review Items`.
  - Uses conservative `"No issues detected in the checks performed"` wording instead of false "safe" or "approved" badges.

---

## 8. Verification Results

- **Backend Regression Suite (`pytest`):** **48 passed in 81.14s** (selected suites):
  - `backend/tests/test_social_stage5_policy_review.py` (4 passed)
  - `backend/tests/test_social_stage4_metadata.py` (4 passed)
  - `backend/tests/test_social_stage3_destinations.py` (3 passed)
  - `backend/tests/test_social_stage2_oauth_and_accounts.py` (7 passed)
  - `backend/tests/test_social_stage1_isolation.py` (5 passed)
  - `backend/tests/test_bulk_media_and_publishing.py` (5 passed)
  - `backend/tests/test_milestone2_core.py` (7 passed)
  - `backend/tests/test_milestone8_export.py` (7 passed)
  - `backend/tests/test_p2_7_export_pipeline.py` (6 passed)
- **Frontend TypeScript & Production Build (`npm run build` / `tsc && vite build`):** Passed (`built in 7.49s`, 1609 modules transformed, 0 TypeScript errors).
- **Frontend Full Test Suite (`npm run test` / `vitest run`):** **48 test files passed (48), 235 tests passed (235)** in 30.52s, including [socialStage5PolicyReview.test.tsx](file:///D:/ZezEdit/frontend/src/test/socialStage5PolicyReview.test.tsx) (3 passed).

---

## 9. Known Limitations

- Deterministic rules use pattern matching and clip-scoped evidence; subtle sarcasm, visual-only policy issues without scene descriptions, or regional legal nuances require human review.
- Audio copyright detection relies on existing transcript/scene/metadata text signals rather than audio fingerprinting.
- Actual multi-destination publishing execution belongs to Stage 6.
