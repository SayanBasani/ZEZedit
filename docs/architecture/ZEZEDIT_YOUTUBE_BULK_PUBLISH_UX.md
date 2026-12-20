# ZEZEdit 2.0 — YouTube Bulk Publishing & Metadata UX Architecture

**Phase:** 13 (Architecture Rebaseline) → **Implemented in Phase 16**  
**Baseline:** `feat/bulk-media-social-publishing` @ `918311a8359ab6388fdf6b3bda3528055468aaa4`

---

## 1. Current Gap Analysis

Inspection of `frontend/src/features/social/BulkArchivePublishModal.tsx` and `backend/app/social/metadata/service.py` identified four UX/reliability gaps in the current bulk YouTube workflow:
1. **Default Visibility:** Line 82 of `BulkArchivePublishModal.tsx` currently initializes `privacy: 'private'`. The user requires **`public`** selected by default, paired with an unmistakable pre-publish visibility banner and explicit batch confirmation.
2. **Per-Field Metadata Independence:** Currently, metadata generation returns a bundled draft. If description generation fails or returns empty while title/tags/thumbnail succeed, the whole generation looks successful or leaves the description blank.
3. **Edit Preservation:** Regenerating one field (e.g., tags) must never overwrite user-edited values in another field (e.g., title or description).
4. **Live Batch Upload Progress:** After clicking submit, the user needs a real-time per-video progress experience backed by actual backend job state—not static "queued" toast messages or fabricated percentages.

---

## 2. Robust Per-Field Metadata Generation Contract

Every video in the bulk publishing batch maintains an **isolated per-video metadata state** with **independent field results**:

| Field | Required for YouTube | Validation Rule | Independent Statuses |
| :--- | :---: | :--- | :--- |
| **`title`** | Yes | Non-empty, `<= 100` chars, not generic filename | `idle` \| `generating` \| `ready` \| `edited` \| `failed` |
| **`description`** | **Yes** (explicitly required) | Non-empty, `>= 20` chars meaningful summary, `<= 5000` chars | `idle` \| `generating` \| `ready` \| `edited` \| `failed` |
| **`tags`** | Yes | Valid comma-separated list, serialized length `<= 500` chars | `idle` \| `generating` \| `ready` \| `edited` \| `failed` |
| **`thumbnail`** | Optional / Recommended | Valid frame timestamp or generated image asset | `idle` \| `generating` \| `ready` \| `edited` \| `failed` |

### Contract Rules
1. **Explicit Failure Isolation:** A batch generation response where `tags` and `thumbnail` succeed while `description` fails or is empty MUST mark `description.status = "failed"` (with error reason) and **`must not`** mark the video metadata `ready`.
2. **Field-Level Retry:** Users can click **Retry Description** (or **Retry Failed Fields**) per video or across the batch without touching `title`, `tags`, or `thumbnail`.
3. **Edit Protection (`locked` / `edited`):** Manually editing any field marks it `edited` (or `locked`). Subsequent "Regenerate All" actions skip `edited`/`locked` fields unless the user explicitly unlocks or clicks "Overwrite with AI".
4. **Cross-Platform Separation:** YouTube (`title`, `description`, `tags`, `privacy`), Facebook (`caption`, `title`), and Instagram (`caption`, `hashtags`) remain strictly isolated per video so YouTube metadata rules never corrupt IG/FB payloads.

---

## 3. Visibility Defaults & Public Confirmation Guard

1. **Default Visibility:** New YouTube drafts in `BulkArchivePublishModal` default to **`public`** (replacing `'private'`), while still allowing per-video override to `unlisted` or `private`.
2. **Visual Prominence:** Each video card displays a high-contrast visibility pill (`PUBLIC`, `UNLISTED`, `PRIVATE`).
3. **Mandatory Final Confirmation Modal:** Before any `public` batch is submitted, the UI presents a **Final Batch Review Summary** listing for **every** video:
   - Exact video filename / export ID and duration
   - Exact `Title`
   - Exact `Description` (expandable preview)
   - Exact `Tags` & `Thumbnail`
   - Explicit **`Visibility: PUBLIC`** badge
   - Explicit confirmation button: `"Confirm & Publish N Videos"` (never silent single-click public upload).

---

## 4. Real-Time Bulk Upload Progress & Reconciliation

After batch submission, the modal transitions (or links cleanly) to an active **Batch Progress View** polling real backend job state (`GET /api/v1/social/publishing/batches/{batch_id}`):

- **Batch Counters:** `Total Videos`, `Completed`, `Currently Uploading`, `Remaining`, `Failed`, `Retryable Failures`, `Ambiguous (Outcome Unknown)`.
- **Per-Video Row:**
  - Status badge (`queued`, `uploading`, `processing`, `published`, `scheduled`, `failed_retryable`, `failed_terminal`, `outcome_unknown`, `cancelled`).
  - Real upload byte/percentage progress where the connector reports chunk progress (never fabricated smooth timers).
  - Platform video ID / URL on success, or actionable error code/message on failure (e.g., YouTube quota exceeded).
- **Safe Actions:**
  - **Cancel Remaining:** Cancels `queued` items safely; never aborts an already-committed remote publish mid-confirmation without marking `outcome_unknown`.
  - **Reconcile Ambiguous:** Queries YouTube (`videos.list` / duplicate check) before allowing retry on `outcome_unknown` so duplicate public uploads are prevented.
  - **Retry Failed:** Re-queues only `failed_retryable` items.

---

## 5. Controlled End-to-End Public Publishing Test Plan (For Phase 15 Execution)

*Note: No live upload is executed during Phase 13.* When Phase 15 verifies this workflow end-to-end:
1. **Preconditions:** User's own authorized YouTube OAuth account connected; user explicitly selects 2–3 test Shorts from **Generated Shorts**; YouTube quota verified.
2. **Metadata Generation Test:** Trigger bulk generation for `title`, `description`, `tags`, `thumbnail`; verify all 4 fields populate, simulate 1 field failure to verify independent retry, edit 1 title manually, regenerate tags, and confirm the edited title is preserved.
3. **Confirmation Gate Test:** Confirm `Public` is pre-selected and displayed in the Final Batch Review Summary alongside exact title, description, tags, and thumbnail for every selected video.
4. **Execution & Reconciliation Test:** Submit with user's explicit final confirmation; observe real `uploading → completed` transitions, real YouTube video IDs, and verify `0` duplicate uploads on status refresh.
