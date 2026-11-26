# ZEZEdit 2.0 — Stage 3 Default Publishing Destinations & Account Selection Report

**Branch:** `feat/bulk-media-social-publishing`  
**RC1 Baseline:** `abc2594a2454cd2a1c6f8886c401af00ce4fb619` (`v2.0.0-rc.1`)  
**Scope:** Reusable destination selection UI, user-specific default preferences, separate account eligibility evaluation, and validated destination-selection backend contract.

---

## 1. Selection Architecture & Default Behavior

- **Default Preference (`all_eligible_connected_accounts`):**
  When a new publishing session starts (`GET /api/v1/social/destinations/session`), the backend fetches all accounts owned by the caller (`owner_key`), re-evaluates live connection status and publishing eligibility, and selects **every eligible connected account** by default.
- **Optional Preference (`remember_last_selected`):**
  Users can switch to `remember_last_selected`. On session start, the backend intersects `last_selected_account_ids` with currently eligible accounts. Any disconnected, expired, or newly ineligible account is excluded and surfaced in `notices` with an explanation—never silently replaced with another account.
- **Preference Storage:**
  Stored per-user (`owner_key`) in the existing `app_settings` table under key `social_destination_prefs:{owner_key}` (no extra migration required).

---

## 2. Account Eligibility Model (Separate from Connection Status)

`SocialService._evaluate_account_eligibility()` evaluates publishing eligibility independently of OAuth connection status and returns `eligible_for_publishing`, `eligibility_status`, and `eligibility_reason`:

- `eligible`: Ready for destination selection.
- `requires_reconnection`: Legacy `enc_v1` or failed decryption.
- `publishing_capability_unavailable`: Encryption key missing.
- `expired` / `revoked` / `disconnected` / `temporarily_unavailable`.
- `missing_permissions`: Missing required scopes (`youtube.upload`, `instagram_*content_publish`, `publish_video` / `pages_manage_posts`, or Facebook Page `CREATE_CONTENT`/`MANAGE` task).
- `unsupported_account_type`: Personal Instagram accounts or Personal Facebook profiles.

---

## 3. Validated Destination Selection Contract

- `GET /api/v1/social/destinations/preferences` & `PUT /api/v1/social/destinations/preferences`
- `GET /api/v1/social/destinations/session`
- `POST /api/v1/social/destinations/validate`
  - Accepts `{ project_id, export_id, selected_account_ids, preference_mode?, idempotency_key? }`.
  - Validates export existence/completion, rejects duplicate account IDs (`400`), enforces `owner_key` ownership on every account (`404` on unknown/other-owner IDs), and rechecks live eligibility server-side.
  - Does **not** create publishing jobs or upload media.

---

## 4. Verification Evidence

- **Backend (`pytest`):** `backend/tests/test_social_stage3_destinations.py` verified default all-eligible selection, mixed-platform & multi-account selection, exclusion of missing-permission/personal/expired/legacy accounts, user preference isolation, disconnected-account notice without silent replacement, and validation contract rejections.
- **Frontend (`vitest`):** `frontend/src/test/socialStage3DestinationSelector.test.tsx` verified default selection, ineligible exclusion, individual toggling, `Deselect All`, and `Select All`.

---

## 5. Known Limitations

- Publishing job orchestration, AI metadata generation, content safety review, and live multi-destination uploads are intentionally deferred to Stages 4–6.
