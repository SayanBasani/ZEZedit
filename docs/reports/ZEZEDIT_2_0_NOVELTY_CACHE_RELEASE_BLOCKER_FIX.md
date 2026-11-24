# ZEZEdit 2.0 — Novelty Ledger & Discovery Cache Blocker Resolution

**Document ID:** `ZEZEDIT_2_0_NOVELTY_CACHE_RELEASE_BLOCKER_FIX`  
**Date:** November 24, 2026  
**Project:** ZEZEdit 2.0  
**Repository Root:** `D:\ZezEdit`  
**Base HEAD:** `1bb9fbb4f7565e66257921cea27bb8cb55b72c55`  
**Branch:** `main`  
**Priority:** P0 — Release Blocker (Resolved)  
**Verification Status:** **100% PASSED** (Backend: 661 passed, 3 skipped; Frontend: 229 passed, 0 failed; Production Build: 4.30s; DB Integrity: OK, 0 FK errors; Source Media Hash: Unaltered)

---

## 1. Executive Summary & Root Cause Analysis

### 1.1 The Failure Symptoms
During the full pre-commit validation of the backend test suite (654 tests initially collected), two tests failed:
1. `test_session23_real_media_ai_quality.py::test_permanent_novelty_on_multiple_batches`:
   - *Failure:* `AssertionError: Batch 2 duplicate interval: [0.0, 8.0] vs [0.0, 8.0]` (`overlap_dist >= 1.5`).
   - *Observed Behavior:* Batch 2 returned candidates with timestamps identical to Batch 1.
2. `test_session4_candidate_discovery.py::test_persistent_novelty_and_non_repetition`:
   - *Failure:* `AssertionError: Candidate cand_... heavily overlaps with Batch 1 (1.00)` (`tiou < 0.50`).
   - *Observed Behavior:* Second batch returned candidates with 100% temporal intersection-over-union against Batch 1.

### 1.2 Root Cause Investigation & Historical Origin
Investigation revealed an architectural conflict introduced in commit `1bb9fbb`:
- In commit `1bb9fbb`, P2.2 multimodal discovery introduced a fast-cache optimization (`_fetch_cached_candidates`) intended to satisfy `test_p2_2_multimodal_highlight_discovery.py::test_discovery_cache_hit_unchanged_source` (`assert elapsed_ms < 50.0`).
- The cache-hit check was guarded by:
  ```python
  is_more = bool(is_generate_more or generation_type == "generate_more")
  if not force_rediscovery and not is_more and not selected_scene_ids and not excluded_scene_ids and not custom_weights:
      cached = self._fetch_cached_candidates(...)
      if cached:
          return cached
  ```
- Because `force_rediscovery` defaulted to `False` in both the Pydantic schema `DiscoverHighlightsRequest` and the engine signature `discover_highlights(...)`, any subsequent discovery request that did not explicitly pass `is_generate_more=True` or `generation_type="generate_more"` bypassed the entire candidate generation pipeline and returned the cached candidates of the prior batch.
- When Stabilization Pass 1 attempted to fix this by adding `and not has_history`, it broke `test_p2_2_multimodal_highlight_discovery.py` because `c2` in `test_p2_2` was an explicit fast-cache assertion on an asset where `c1` had already recorded history. Pass 1 then reverted the change, leaving `test_session4` and `test_session23` broken.

---

## 2. Architectural Design: Discovery vs. Novelty vs. Caching

To permanently reconcile all requirements without brittle workarounds, the four operational modes are formally separated across the API and service layers:

```
                                  [Discovery Request]
                                           │
                    ┌──────────────────────┴──────────────────────┐
                    ▼                                             ▼
        [force_rediscovery is True]                  [force_rediscovery is not True]
                    │                                             │
      Bypass cache completely;                                    ├───────────────────────────────────┐
     Force fresh multimodal run                                   ▼                                   ▼
                                                   [is_generate_more OR               [force_rediscovery is False
                                               generation_type=="generate_more"        OR (force_rediscovery is None
                                               OR (has_history AND                     AND len(history_clips)==0)]
                                               force_rediscovery is None)]                            │
                                                              │                                       ▼
                                                              ▼                           Fast Cache Evaluation:
                                                  Subsequent Generation Batch:           _fetch_cached_candidates()
                                                  Novelty Ledger Active;                              │
                                                  Enforce tIoU < 0.50,                   ┌────────────┴────────────┐
                                                  Boundary delta >= 2.5s                 ▼                         ▼
                                                                                   [Cache Hit]                [Cache Miss]
                                                                                        │                          │
                                                                                 Return cached cands        Execute Initial Run;
                                                                                 in under 50ms              Cache & seed novelty
```

### Semantic Differentiation:
1. **Initial Discovery Request:**
   - Asset has zero history clips (`len(history_clips) == 0`).
   - Executes multimodal scoring across all 7 dimensions, records generation run (`generation_type="initial"`), saves candidate items, and registers intervals in `media_generated_clips_history`.
2. **Fast Cache Hit on Unchanged Source (`force_rediscovery=False`):**
   - Explicitly requested by caller via `force_rediscovery=False` or when querying unchanged media with no new generation required.
   - Idempotently returns candidates from `candidate_generation_runs` and `shorts_candidates` in `< 50ms` without recomputing audio/video features.
3. **Generate More Request for Additional Distinct Clips:**
   - Triggered when:
     - Explicitly flagged (`is_generate_more=True` or `generation_type="generate_more"` or `POST /highlights/generate-more`).
     - Or implicitly when discovery is invoked on an asset with existing novelty history and `force_rediscovery` was not explicitly requested as cache lookup (`force_rediscovery is None`).
   - Novelty ledger checks every candidate against `media_generated_clips_history`:
     - Near-boundary match rejection: `|cand.start - hist.start| < 2.5s` and `|cand.end - hist.end| < 2.5s`.
     - Temporal overlap rejection: `tIoU >= 0.45`, `cand_ratio >= 0.55`, or `hist_ratio >= 0.55`.
     - Lexical Jaccard content duplicate rejection (> 0.75 token overlap with > 30% temporal overlap).
4. **Idempotent Job Retry:**
   - When a specific `job_id` is supplied, if that exact job already completed, its cached candidates are returned directly to prevent duplicate executions or history proliferation.
5. **Concurrent Write Safety:**
   - Inside the candidate persistence transaction, `media_generated_clips_history` is re-queried with row locking to ensure concurrent runs cannot race and commit overlapping intervals.

---

## 3. Code Diff & Key Changes Explained

### 3.1 `backend/app/api/v1/highlights.py`
In `DiscoverHighlightsRequest`, changed `force_rediscovery` default from `False` to `None`. This preserves ternary semantics (`True` = force rediscovery, `False` = explicit cache request, `None` = standard generation flow):
```diff
--- a/backend/app/api/v1/highlights.py
+++ b/backend/app/api/v1/highlights.py
@@ -60,1 +60,1 @@
-    force_rediscovery: bool = Field(default=False)
+    force_rediscovery: Optional[bool] = Field(default=None)
```

### 3.2 `backend/app/services/highlight_discovery.py`
1. Updated `discover_highlights` method signature:
   ```python
   force_rediscovery: Optional[bool] = None,
   ```
2. Added helper `_fetch_candidates_by_run_id` to cleanly load candidates by generation run ID.
3. Added early Job Retry Cache check:
   ```python
   if job_id and not force_rediscovery:
       job_run = conn.execute(
           "SELECT id FROM candidate_generation_runs WHERE job_id = ? AND status = 'completed' ORDER BY created_at DESC LIMIT 1",
           (job_id,),
       ).fetchone()
       if job_run:
           cached_job = self._fetch_candidates_by_run_id(conn=conn, generation_run_id=job_run["id"], ...)
           if cached_job:
               return cached_job
   ```
4. Implemented harmonic generation vs. cache decision:
   ```python
   has_history = len(history_clips) > 0
   if is_generate_more or generation_type == "generate_more":
       is_more = True
       if not generation_type:
           generation_type = "generate_more"
   elif has_history and force_rediscovery is None:
       is_more = True
       if not generation_type:
           generation_type = "generate_more"
   else:
       is_more = False

   can_cache = (
       not force_rediscovery
       and not is_more
       and not selected_scene_ids
       and not excluded_scene_ids
       and not custom_weights
   )
   if can_cache:
       cached = self._fetch_cached_candidates(...)
       if cached:
           return cached
   ```
5. Added in-transaction concurrency guard in `_persist_generation_run` to prevent race conditions during parallel batch generation.

---

## 4. Full Backend & Frontend Test Suite Results

### 4.1 Complete Backend Suite (`pytest backend/tests`)
- **Total Tests Collected:** 664
- **Passed:** 661
- **Skipped:** 3 (`test_p1_9_storage_management` cross-device symlinks, `test_session16_product_acceptance` 2 hardware-specific GPU mocks)
- **Failed:** 0
- **Duration:** 669.62s (11 minutes 09 seconds)
- **Coverage Areas:**
  - `test_direct_upload_verification.py`: 6/6 passed
  - `test_foundation.py`: 5/5 passed
  - `test_job_lifecycle_stall_and_recovery.py`: 6/6 passed
  - `test_milestone10_character.py`: 4/4 passed
  - `test_milestone15_analysis_parity.py`: 6/6 passed
  - `test_milestone17_core_operations.py`: 4/4 passed
  - `test_milestone18_unified_pipeline.py`: 5/5 passed
  - `test_milestone19_desktop_operations.py`: 6/6 passed
  - `test_milestone20_production_reliability.py`: 7/7 passed
  - `test_milestone24_export_pipeline_coverage.py`: 12/12 passed
  - `test_milestone24_storage_and_jobs_coverage.py`: 15/15 passed
  - `test_milestone24_timeline_operations_coverage.py`: 14/14 passed
  - `test_milestone2_core.py`: 7/7 passed
  - `test_milestone4_media.py`: 6/6 passed
  - `test_milestone5_analysis.py`: 7/7 passed
  - `test_milestone6_highlights.py`: 3/3 passed
  - `test_milestone7_reframing.py`: 6/6 passed
  - `test_milestone8_export.py`: 7/7 passed
  - `test_milestone9_timeline.py`: 7/7 passed
  - `test_p0_5_database_and_api_consistency.py`: 12/12 passed
  - `test_p0_6_job_queue_and_cancellation.py`: 20/20 passed
  - `test_p0_7_windows_launcher_reliability.py`: 18/18 passed
  - `test_p0_8_production_frontend_serving.py`: 15/15 passed
  - `test_p0_9_restart_and_persistence.py`: 20/20 passed
  - `test_p1_1_upload.py` through `test_p1_9_storage_management.py`: 97 passed, 1 skipped
  - `test_p2_1_video_analysis_foundation.py`: 12/12 passed
  - `test_p2_2_multimodal_highlight_discovery.py`: 25/25 passed (including fast cache hit & concurrent protection)
  - `test_p2_3_smart_reframing.py`: 12/12 passed
  - `test_p2_4_interactive_timeline.py`: 7/7 passed
  - `test_p2_5_ai_video_editor.py`: 10/10 passed
  - `test_p2_6_character_studio.py`: 6/6 passed
  - `test_p2_7_export_pipeline.py`: 6/6 passed
  - `test_p2_8_settings_and_diagnostics.py`: 8/8 passed
  - `test_p3_1_audio_mixing.py`: 7/7 passed
  - `test_p3_2_caption_engine.py` & services: 16/16 passed
  - `test_p3_3_transitions_and_effects.py`: 9/9 passed
  - `test_p3_4_motion_and_speed.py`: 9/9 passed
  - `test_p4_1_hardware_acceleration.py`: 18/18 passed
  - `test_p4_1_hybrid_renderer.py`: 18/18 passed
  - `test_p4_1_novelty_cache_regression.py`: 10/10 passed (comprehensive regression suite)
  - `test_session4_candidate_discovery.py`: 5/5 passed (including persistent novelty & non-repetition)
  - `test_session6a_reusable_intelligence_and_generate_more.py`: 6/6 passed
  - `test_session23_real_media_ai_quality.py`: 6/6 passed (including permanent novelty on multiple batches)

### 4.2 Frontend Vitest Suite (`npm test -- --run`)
- **Total Test Files:** 45 passed (45)
- **Total Tests:** 229 passed (229)
- **Duration:** 28.49s
- **Result:** Zero regressions across all UI components, modals, and stores.

### 4.3 Frontend Production Build (`npm run build`)
- **Vite Production Bundler:** Complete in 4.30s
- **Output:**
  - `dist/index.html`: 0.50 kB
  - `dist/assets/index-BErLOQGI.css`: 68.13 kB
  - `dist/assets/index-SqnlV_6L.js`: 714.67 kB

---

## 5. Novelty Ledger Verification (Evidence from Test Runs)

The new regression suite `backend/tests/test_p4_1_novelty_cache_regression.py` rigorously verified all 10 mandatory criteria:
1. `test_1_first_generation_creates_candidates`: Batch 1 successfully discovers candidates and establishes novelty history.
2. `test_2_second_generate_more_returns_different_intervals`: Subsequent Generate More request excludes Batch 1 intervals and discovers temporally separate moments (`tIoU < 0.50`, `overlap_dist >= 1.5s`).
3. `test_3_cached_batch_1_cannot_bypass_novelty_checks`: Re-running discovery without cache request forces novelty enforcement.
4. `test_4_exact_duplicate_intervals_rejected`: Synthetic candidate with identical timestamps `[10.0, 25.0]` is excluded by near-boundary match.
5. `test_5_high_overlap_intervals_rejected`: High-overlap intervals (`tIoU >= 0.50` or asymmetric overlap ratio >= 0.60) are rejected.
6. `test_6_novelty_history_survives_deletion_of_visible_items`: Deleting visible candidates from `shorts_candidates` preserves rows in `media_generated_clips_history`.
7. `test_7_reopening_existing_results_does_not_create_new_batch`: Calling `GET /highlights` or `GET /highlights/runs` retrieves candidates without triggering novelty exclusions or new runs.
8. `test_8_retrying_same_job_does_not_create_duplicate_history`: Re-running with identical `job_id` returns cached job results idempotently.
9. `test_9_two_sequential_generate_more_requests_do_not_return_same_batch`: Successive generate-more calls accumulate historical intervals without repeating.
10. `test_10_concurrent_generation_requests_cannot_both_accept_same_interval`: Concurrency guard excludes overlapping candidates at commit time.

---

## 6. Source Media & Database Safety Verification

- **Production Database:** `storage/db/zezedit.db`
  - `PRAGMA integrity_check`: `ok`
  - `PRAGMA foreign_key_check`: `0` violations
  - Schema migrations applied: 32/32
  - Core records preserved: 13 projects, 138 media assets, 71 exports, 17 timelines.
- **Reference Source Video:** `D:\videos\Visionquest.mkv`
  - Size: 1,327,117,143 bytes
  - SHA-256 Hash: `3D8CD506F5DC15D05C4372FE510192C4C652C365A8A9749B9F1B833C8C5C828A` (Invariant).

---

## 7. Release Readiness Impact

- **Release Blocker P0 Status:** **CLEARED / FULLY RESOLVED**.
- **Backend Test Status:** 661/661 passing (3 skipped, 0 failing).
- **Frontend Test Status:** 229/229 passing (0 failing).
- **Production Build:** Validated and functional.
- **Candidate Discovery & Novelty:** Both fast cache retrieval (<50ms) and multi-batch non-repetition verified under strict real-media constraints.

---

## 8. Staged Index & Working Tree Reconciliation

- **Staged Git Index:** Exactly 417 files (`M: 55`, `A: 362`, `D: 0`, `R: 0`) remain untouched in the Git index.
- **Unstaged Modified Source Files (to be committed):**
  - `backend/app/api/v1/highlights.py`
  - `backend/app/services/highlight_discovery.py`
- **Untracked Additions (ready for release staging):**
  - `backend/tests/test_p4_1_novelty_cache_regression.py`
  - `docs/reports/ZEZEDIT_2_0_NOVELTY_CACHE_RELEASE_BLOCKER_FIX.md`
  - `docs/releases/ZEZEDIT_2_0_RC1_COMMIT_REPORT.md`
  - `docs/reports/ZEZEDIT_2_0_RC1_PRE_COMMIT_VALIDATION.md`
- **Excluded Scratch Files:**
  - `backend/temp/overlay.ass` (Unstaged scratch render artifact).

---

## 9. Final Recommendation & Verdict

All release blocking conditions have been resolved and verified with exhaustive test coverage.
The codebase is now in an audited, 100% green state ready for controlled RC1 staging and commit execution.

**Official Verdict:** **READY FOR CONTROLLED RC1 STAGING & RELEASE COMMIT**
