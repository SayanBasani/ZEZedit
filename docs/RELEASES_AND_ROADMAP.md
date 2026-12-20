# ZEZEdit 2.0 — Releases & Roadmap History

**Current Production Branch:** `main` @ `5c910de`  
**Previous Release Tags:** `v2.0.0-rc.1` (`abc2594`), `v2.0.0-rc.2` (`918311a`)

---

## 1. Release Milestones Summary

* **RC1 (`v2.0.0-rc.1`, 2026-11-24):** Core FastAPI/SQLite NLE, media ingestion, Whisper/scene analysis, highlight discovery, smart reframing, timeline editor, FFmpeg export pipeline, and storage/backup hardening.
* **RC2 (`v2.0.0-rc.2`, 2026-12-03):** Resumable YouTube Data API v3 publishing, grounded SEO metadata engine, and bulk media management.
* **Post-RC2 Phases 1–23:** `setup.ps1` / `start.bat` one-click launcher, Facebook & Instagram Reels connectors, persistent bulk scheduler, adaptive hardware capabilities (`Lite`/`Balanced`/`Performance`), and polling/traffic optimization.
* **Simplification & Master Editor Roadmap (2026-12-20 — All 13 Tasks 🟢 Complete):**

| Index | Status | Milestone |
| :---: | :---: | :--- |
| **1.1** | 🟢 | Move AI Providers into Settings (removed duplicate sidebar entry, preserved `/ai-providers`). |
| **1.2** | 🟢 | Unify Diagnostics & ZEZ Setup + removed leftover AI Stylizer environment entries. |
| **2.1** | 🟢 | Simplify General & Performance with collapsible system paths and advanced tuning. |
| **2.2** | 🟢 | Simplify Storage (removed duplicate low-storage banner, grouped technical breakdown/quotas/audit). |
| **2.3** | 🟢 | Clarify Backup & Restore with Manual vs. Auto Migration / Auto Safety labels & filters. |
| **3.1** | 🟢 | Simplify Documentation with Quick-Start vs. Technical filtering. |
| **4.1** | 🟢 | Fix Instagram & Facebook UI Setup (DB-first `list_platforms()` + inline credential form in wizard). |
| **4.2** | 🟢 | YouTube Daily Quota Guard (`6` uploads/day tracking, API endpoint, auto-spacing, UI warning). |
| **4.3** | 🟢 | Upgrade Bulk Social Metadata Generator (viewer search-intent tags, 5 hashtags, interactive prompts). |
| **5.1** | 🟢 | Multi-Segment Montage & Gap-Removal Engine (`edit_mode="montage"`, Hook→Buildup→Climax, FFmpeg stitching + caption remap). |
| **5.2** | 🟢 | Visual-First & Scene-Aware Analysis (action/fight, attitude, sadness cues, rapid scene clustering). |
| **5.3** | 🟢 | Artistic Editing Styles & Presets (6 FFmpeg color/contrast/pacing presets + `attitude_edit`). |
| **6.1** | 🟢 | Full Regression & Build Verification (`122/122` backend tests, `71/71` frontend test files / `346` tests, `vite build` clean). |

* **Phase 2 — Documentation Consolidation (2026-12-20 — 🟢 Complete):**

| Index | Status | Milestone |
| :---: | :---: | :--- |
| **2.1–2.4** | 🟢 | Merged 67 `docs/` files across subfolders into 6 structured root guides (`0` subfolders) and cleaned up `README.md` links (`0` broken links). |

* **Phase 3 — Path Sanitization & Multi-Instance Isolation (2026-12-20 — 🟢 Complete):**

| Index | Status | Milestone |
| :---: | :---: | :--- |
| **3.1** | 🟢 | Replaced hardcoded device paths in `README.md` and `docs/*.md` with generic `<ZEZEDIT_ROOT>` placeholders (`0` remaining). |
| **3.2** | 🟢 | Removed hardcoded `storage_root` from `.env.example` / `.env` and updated `backend/app/core/config.py` to resolve empty/relative storage roots against `PROJECT_ROOT`. |
| **3.3** | 🟢 | Updated `Start-ZEZEdit.ps1`, `start.bat`, `frontend/vite.config.ts`, and `backend/app/main.py` for dynamic free-port selection and `PYTHONPATH` folder isolation. |
| **3.4** | 🟢 | Verified 3 simultaneous independent instances (`FolderA` on `:8001`, `FolderB` on `:8002`, Root on `:8000`) with isolated SQLite DBs and zero cross-folder interference. |

* **Phase 4 — Multimodal Narrative Montage Engine (MMNME v2, 2026-12-20 — 🟢 Complete):**

| Index | Status | Milestone | Effort |
| :---: | :---: | :--- | :---: |
| **4.1** | 🟢 | Extensible Multi-Category Taxonomy (`narrative_taxonomy.py`: 8 emotions, 7 actions, 8 genres) + `VisualObservation` wiring. | **Medium** |
| **4.2** | 🟢 | Shot-Aware Multi-Frame Contact Strips (`frame_sampler.py`), WAV Audio Prosody (`audio_extractor.py`), JSON Strip Vision (`visual_understanding.py`), and migration `0050`. | **Extra High** |
| **4.3** | 🟢 | Cross-Scene Character Re-ID & Whisper Speaker-Face Linking (`character_reid.py`) across voiced & silent non-contiguous scenes. | **High** |
| **4.4** | 🟢 | Narrative Scene-Beat Graph & Coherence Rejection Gate (`narrative_graph.py`) with disjoint subplot pruning. | **Extra High** |
| **4.5** | 🟢 | Senior-Videographer Montage Planner (`montage_planner.py`), per-segment subject crops, and FFmpeg `xfade` + `acrossfade` transitions (`export_service.py`). | **High** |
| **4.6** | 🟢 | End-to-End Multi-Scene Validation (`test_end_to_end_mmnme_v2_m4_6.py`), full backend regression (`960 passed`, `2` pre-existing test-fixture issues), frontend (`71/71` files, `346` tests), and `vite build` (`7.77s`). | **Medium** |

---

## 2. Known External Limitations (Host / Platform Side)

1. **YouTube API Default Quota:** Unextended Google Cloud projects get `10,000` units/day (~6 uploads/day); ZEZEdit's Quota Guard automatically spaces larger batches across daily reset windows.
2. **Meta (Instagram & Facebook) Live Publishing:** Requires your own Meta Developer App ID/Secret (entered in UI), a Business/Creator Instagram account linked to a Facebook Page, Meta App Review for external users, and a public HTTPS URL (`ZEZEDIT_SOCIAL_PUBLIC_BASE_URL`) for Instagram Reels media pull.
3. **Hardware:** Host laptop has Intel Core i3-1220P with Intel UHD integrated graphics (supports CPU & Intel QSV encoding; no NVIDIA CUDA GPU).
