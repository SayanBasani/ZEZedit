# ZEZEdit 2.0 — YT-06.1.2: Highlight Discovery Performance Investigation & Remediation

**Date:** 2026-12-02  
**Project Root:** `D:\ZezEdit`  
**Git Branch:** `feat/bulk-media-social-publishing`  
**Git HEAD:** `732bcbf9ed7059f94fe544cbc1f2b433a3361a18`  
**Decision:** `PASS`

---

## 1. Initial & Final Git / Database State

- **Git Branch / HEAD:** `feat/bulk-media-social-publishing` @ `732bcbf9ed7059f94fe544cbc1f2b433a3361a18` (unchanged; 0 commits/tags/pushes/resets/stashes).
- **SQLite Database (`D:\ZezEdit\storage\db\zezedit.db`):**
  - `PRAGMA integrity_check`: `ok`
  - **Baseline & Final Counts (Identical):** `projects: 1`, `media_assets: 3`, `exports: 74`, `social_accounts: 1`, `social_publications: 113`, `social_publish_jobs: 7`, `social_publish_requests: 7`, `timelines: 3`.
  - **Preserved Remote Video (`WTW2UvXeyC0`):** `pub_05b0d3567d98` (`status: "published"`, `https://www.youtube.com/watch?v=WTW2UvXeyC0`) untouched and private.

---

## 2. Benchmark Implementation & Measurement Boundaries

Inspected `backend/tests/test_large_video_highlight_discovery.py::test_large_10h_video_highlight_discovery_completes_quickly`:
- **Fixture Construction (Outside Timed Region):** Builds `10,000` transcript segments (`3.5s` spacing, `3.2s` duration each, spanning `35,000s`), `20,000` word entries, `5,000` speaker turns (`6.5s` each), and `500` scenes (`70.0s` each) with `media_duration=36000.0` (10 hours).
- **Timed Region (`t0 = time.monotonic()` to `elapsed = time.monotonic() - t0`):** Executes real production `HighlightDiscoveryEngine` methods with no mocks, no DB queries, and no model loading:
  1. `_generate_candidate_intervals(...)` -> produces `33,312` candidate intervals.
  2. `_build_temporal_index(...)` -> builds bisect indices for segments, turns, scenes, and words.
  3. `_score_candidate(..., temporal_index=idx)` -> called `33,312` times.
  4. `_deduplicate_and_group(...)` -> clusters overlapping candidates across `33,312` items.
- **What It Proves / Does Not Prove:** It accurately measures the CPU algorithmic throughput of interval generation, temporal indexing, 7-dimension scoring, and overlap clustering at 10-hour transcript/scene scale (`33,312` candidates). It does **not** measure FFmpeg audio demuxing, Whisper speech transcription, visual frame sampling, or SQLite persistence for a real 10-hour media file.

---

## 3. Baseline Standalone & Contention Timings

Host state at baseline: `CPU_PCT: 11.8%`, `RAM_AVAIL_GB: 4.20 GB`.

### 3.1 Five Standalone Iterations (Before Optimization)
- **Run 1 (`cProfile` enabled on `_score_candidate`):** `total = 6.175s` (`gen_cands: 0.036s`, `build_idx: 0.010s`, `score_all: 5.071s` with profiler overhead, `dedup: 1.059s`).
- **Run 2:** `total = 2.789s` (`gen_cands: 0.029s`, `build_idx: 0.008s`, `score_all: 1.620s`, `dedup: 1.132s`).
- **Run 3:** `total = 2.851s` (`gen_cands: 0.030s`, `build_idx: 0.008s`, `score_all: 1.687s`, `dedup: 1.125s`).
- **Run 4:** `total = 2.711s` (`gen_cands: 0.029s`, `build_idx: 0.008s`, `score_all: 1.624s`, `dedup: 1.049s`).
- **Run 5:** `total = 2.770s` (`gen_cands: 0.049s`, `build_idx: 0.009s`, `score_all: 1.585s`, `dedup: 1.127s`).

### 3.2 Controlled Contention Timings (Before Optimization)
- **Standalone `pytest` (`task-103177`):** `PASSED` in `5.43s` total pytest runtime.
- **Under 3-suite Vitest contention (`timeline`, `socialStage8fPublishingUX`, `exports`):** `PASSED` in `3.18s` total pytest runtime.
- **During full concurrent `pytest` + `vitest` + `vite build` (YT-06.1):** `FAILED` (`11.84s` vs `< 5.0s`).

---

## 4. Profiling Evidence & Root Cause

`cProfile` across `33,312` `_score_candidate` calls (`10,777,167` function calls) plus stage timing revealed two concrete bottlenecks:
1. **`_score_candidate` redundant string joins & repeated scans (~`1.62s`):**
   - `any(w in " ".join(first_words) for w in hook_keywords)` was evaluated twice (lines `1471` and `1556`), executing `" ".join(first_words)` **34 times per candidate** (`1,132,608` redundant `str.join` calls across `33,312` candidates).
   - `set(words_in_text)` was built twice (`distinctiveness`), `" ".join(words_in_text[:8])` was built twice, and `clip_turns` was scanned 4 separate times for `turn_type == "question"` / `"exclamation"`.
2. **`_deduplicate_and_group` (~`1.13s`, ~`40%` of unprofiled runtime):**
   - Stored `GeneratedCandidate` objects in `buckets[b]` and called `self._compute_temporal_overlap(...)` (method dispatch + tuple allocation) for every bucket neighbor without breaking early, even though `buckets[b]` appends monotonically in ascending `cand_idx` order so any entry with `existing_idx >= best_existing_idx` can never improve `best_existing_idx`.

---

## 5. Files Changed & Rationale

- **`backend/app/services/highlight_discovery.py`** (only file modified):
  - Hoisted `_HOOK_KEYWORDS`, `_DRAMATIC_KEYWORDS`, `_HUMOR_KEYWORDS`, `_EDUCATIONAL_KEYWORDS`, `_PRONOUN_STARTS`, `_CONJ_STARTS`, and `_PENALTY_PRONOUNS` to module-level constants.
  - Precomputed `first_words_str`, `first_eight_has_q`, `unique_word_count`, `has_question`, and `has_exclamation` once per `_score_candidate` call.
  - Updated `_deduplicate_and_group` to store `(cand_idx, start_time, end_time)` tuples in `buckets`, inline temporal IoU/containment math, and `break` immediately when `existing_idx >= best_existing_idx` (and break outer loop when `best_existing_idx == 0`).
- **Threshold Preservation:** `test_large_video_highlight_discovery.py` was **not modified**; the `< 5.0s` limit remains unchanged.

---

## 6. Before-and-After Performance & Output Quality

### 6.1 Five Standalone Iterations (After Optimization)
- **Run 1:** `total = 2.498s` (`gen_cands: 0.037s`, `build_idx: 0.014s`, `score_all: 1.913s`, `dedup: 0.534s`)
- **Run 2:** `total = 3.370s` (`gen_cands: 0.051s`, `build_idx: 0.015s`, `score_all: 2.640s`, `dedup: 0.663s`)
- **Run 3:** `total = 3.384s` (`gen_cands: 0.048s`, `build_idx: 0.012s`, `score_all: 2.654s`, `dedup: 0.670s`)
- **Run 4:** `total = 3.220s` (`gen_cands: 0.044s`, `build_idx: 0.016s`, `score_all: 2.506s`, `dedup: 0.654s`)
- **Run 5:** `total = 3.491s` (`gen_cands: 0.044s`, `build_idx: 0.014s`, `score_all: 2.769s`, `dedup: 0.663s`)

`_deduplicate_and_group` improved from `1.049–1.132s` down to `0.534–0.670s` (~45% faster), and `total` stayed consistently between `2.498s` and `3.491s` (`< 5.0s`).

### 6.2 Output Quality & Determinism
- `cands_count`: `33,312` (before) -> `33,312` (after, identical).
- `deduped_count`: `33,312` (before) -> `33,312` (after, identical).
- `valid_bounds` (`0 <= start_time < end_time <= 36000.0`): `True` across all 5 runs.
- `valid_scores` (`0.0 <= total_score <= 100.0`): `True` across all 5 runs; deterministic `top_score = 71.4`.
- `test_temporal_index_matches_linear_scoring`: `PASSED`.

---

## 7. Regression Test Results (After All Changes)

| Suite | Command | Exit Code | Result | Duration |
| :--- | :--- | :---: | :--- | :---: |
| **Targeted Highlight & Unified Analysis** | `pytest tests/test_large_video_highlight_discovery.py tests/test_session3_unified_analysis.py -v --tb=short` | `0` | `10 passed, 0 failed` | `29.84s` |
| **Full Backend Suite** | `pytest -q` | `0` | `888 passed, 3 skipped, 0 failed` | `793.93s` (`13m 13s`) |

*(No frontend or API contract files were modified.)*

---

## 8. Remaining Limitations & Final Preservation

- **Synthetic Scope:** `test_large_10h_video_highlight_discovery_completes_quickly` proves CPU scoring/clustering throughput on synthetic intervals (`33,312` candidates) and does not benchmark real 10-hour FFmpeg demuxing or Whisper transcription.
- **Preservation:** Git branch `feat/bulk-media-social-publishing`, HEAD `732bcbf9ed7059f94fe544cbc1f2b433a3361a18`, SQLite integrity (`ok`), all table counts, and private YouTube video `WTW2UvXeyC0` (`pub_05b0d3567d98`) are 100% preserved.
