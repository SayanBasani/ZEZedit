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

## 2. 25-Style Universal Editing Master Roadmap (ZE-0.1 – ZE-10.2)

**Status Legend:** 🔴 Not Started · 🔵 In Progress · 🟢 Completed · 🟡 Blocked · ⚪ Deferred  
**Mandatory Per-Phase Verification Gate:** Every phase (`ZE-5`–`ZE-10`) must pass: (1) focused unit/API tests, (2) real FFmpeg render & `OutputValidator` checks, (3) targeted existing regression suites, and (4) **isolated live browser verification with a real test video** (disposable `ZEZEDIT_STORAGE_ROOT`, zero production DB changes, zero console/HTTP 4xx–5xx errors) before completion.

| ID | Status | Task & Scope | Effort |
| :---: | :---: | :--- | :---: |
| **ZE-0.1** | 🟢 | Repo audit, reuse map & master 25-style architecture (`f199d97` baseline). | — |
| **ZE-1.1** | 🟢 | Declarative Style Registry & Compatibility Resolver (`style_registry.py`, `GET /api/v1/styles`, all 25 styles, subtitles OFF by default). | **Medium** |
| **ZE-1.2** | 🟢 | Unified `EditingPlan` → `TimelineRecord` Compiler (`editing_plan_compiler.py`, renders via existing `TimelineRenderer`, real FFmpeg + `OutputValidator` verified). | **Extra High** |
| **ZE-1.3** | 🟢 | Reusable multi-style analysis cache & project link (LF migration `0052_creative_editing_plans.sql`, `POST /api/v1/styles/plans/compile`, `GET /api/v1/projects/{id}/creative-plans`). | **Medium** |
| **ZE-2.1** | 🟢 | Expanded universal taxonomy (`narrative_taxonomy.py`: 14 emotions, 14 actions, 12 genres) & searchable moment index (`GET /api/v1/styles/taxonomy`, `POST /api/v1/styles/moments/search`). | **Medium** |
| **ZE-2.2** | 🟢 | Lightweight CPU OpenCV optical-flow, HSV palette & framing match-cut analyzer (`motion_continuity.py`) + multi-source moment pooling. | **High** |
| **ZE-2.3** | 🟢 | Character/entity appearance timeline & manual overrides (`rename`, `merge`, `exclude`, `restore`) in `universal_moment_index.py` (no schema migration required). | **Medium** |
| **ZE-3.1** | 🟢 | Audio/music import & library (`music_import_service.py`, `api/v1/music.py`: upload `.mp3/.wav/.m4a/.flac/.ogg/.aac`, library reuse, FFmpeg video-to-MP3 extract, permitted URL import + explicit rights disclaimer). | **Medium** |
| **ZE-3.2** | 🟢 | CPU full-track beat, drop & section analyzer (`music_analyzer.py`: FFmpeg PCM + `numpy` STFT spectral flux, DP beat tracking, 4/4 downbeats, drops, sections, best-segment recommender, cached via LF migration `0053_music_intelligence.sql`). | **Extra High** |
| **ZE-3.3** | 🟢 | Music-to-visual matcher & selective beat-grid snapper (`beat_sync_planner.py`: matches clip energy/motion to sections, snaps cuts selectively to beats/drops, compiles synced `TimelineRecord` with `sidechaincompress` ducking). | **High** |
| **ZE-4.1** | 🟢 | **Styles 1 & 2 (`multi_clip_storytelling`, `moment_highlight`)** — Story themes (10) & highlight subcategories (8) compiled to editable `TimelineRecord` (`creative_style_planner.py`). | **Medium** |
| **ZE-4.2** | 🟢 | **Styles 3, 4 & 8 (`action_music_sync`, `anime_cartoon_action`, `action_compilation`)** — Diverse multi-source action ranking, series-agnostic animated profile, drop-aligned beat matching. | **High** |
| **ZE-4.3** | 🟢 | **Style 5 (`character_edit`)** — Entity-filtered selection respecting manual overrides (`rename`/`merge`/`exclude`), 9 character themes, optional `vs_opponent`. | **Medium** |
| **ZE-4.4** | 🟢 | **Styles 9 & 18 (`beat_sync`, `music_driven_montage`)** — Selective beat-grid cutting & full song-arc (`intro→buildup→drop→outro`) visual montage via `POST /api/v1/styles/generate`. | **Medium** |
| **ZE-5.1** | 🟢 | **Style 6 (`velocity_edit`)** — Beat-synchronized piecewise `SpeedSegment` acceleration/deceleration ramps (`advanced_visual_planner.py`, real FFmpeg A/V sync verified). | **High** |
| **ZE-5.2** | 🟢 | **Styles 7 & 10 (`cinematic_mood`, `emotional_montage`)** — 15 FFmpeg color-grading mood presets (`eq`, `colorbalance`, `vignette`, `blur`/`sharpen`) & 14 emotional progression themes. | **Medium** |
| **ZE-5.3** | 🟢 | **Style 16 (`transition_based`)** — Optical-flow match-cut pairing + selective `zoomin`/`smoothleft`/`smoothright`/`slideleft`/`slideright`/`radial`/`fadewhite` transitions (`models/timeline.py`, `timeline_renderer.py`). | **High** |
| **ZE-5.4** | 🟢 | **Styles 11, 15, 17 & 19 (`typography_based`, `parallel_comparison`, `sound_design`, `trailer_teaser`)** — Optional hook/closing text overlays (subtitles OFF default), synthesized/user WAV SFX track mixer, bounded `box:W:H:X:Y` split-screen/PiP compositor, and spoiler-guarded trailer arc + **live browser verification** (`f01_landscape_16_9.mp4`). | **Extra High** |
| **ZE-6.1** | 🟢 | **Styles 12 & 21 (`transcript_based`, `educational_explainer`)** — Complete-sentence grouping & word-safe silence trim (`content_style_planner.py`), subtitles OFF by default, zero mid-word cuts. | **Medium** |
| **ZE-6.2** | 🟢 | **Styles 20, 22, 23 & 24 (`comedy_meme`, `sports_highlight`, `gaming_montage`, `travel_aesthetic`)** — Setup-to-punchline preservation, sport/game-agnostic ranking + peak slow-mo, warm-graded scenic dissolves + **live browser verification** (`f05_landscape_dialogue.mp4`). | **Medium** |
| **ZE-7.1** | 🟢 | **Style 13 (`ai_voice_commentary`) — Modular TTS & Script Generator (`voice_studio/tts_service.py`, `api/v1/voice_studio.py`)** — Natural beat-synced script generation, offline `windows_sapi` & `ffmpeg_flite` synthesis + capability-gated `edge_tts`/`kokoro_onnx` slots, `VOICEOVER` track + `sidechaincompress` BGM ducking + waveform audio thumbnail preview. | **High** |
| **ZE-7.2** | 🟢 | **Style 14 (`ai_avatar_presenter`) — Optional CPU-Feasible Synthetic 2D Presenter (`voice_studio/avatar_presenter.py`)** — Amplitude-driven lip-sync avatars (`alex_studio`, `maya_creator`, `nova_cyber`) with `pip_br`/`pip_bl`/`side_by_side`/`fullscreen` compositing, subtitles OFF default + **live browser verification** (`f01_landscape_16_9.mp4`, `25` backend regression tests pass, `0` console/HTTP errors). | **Extra High** |
| **ZE-8.1** | 🟢 | **Style 25 (`custom_prompt_edit`) — Custom Prompt-Driven Edit & Saved Presets (`custom_prompt_planner.py`, migration `0054_creative_style_presets.sql`)** — NL prompt-to-style interpreter (`POST /api/v1/styles/prompt/preview`), subtitles strictly OFF unless explicitly requested, SQLite preset CRUD & one-click apply (`POST /api/v1/styles/presets/{id}/apply`), real FFmpeg render + `OutputValidator` & **live browser verification** (`f01_landscape_16_9.mp4`, `16` backend regression tests pass). | **High** |
| **ZE-9.1–ZE-9.2** | 🟢 | **Unified Creative Studio UX, Pre-Render Preview, Project Persistence & Job Recovery (`CreativeStudioView.tsx`, `creativeStudio.ts`, `apiClient.ts`, `App.tsx`, `TimelineEditor.tsx`, `jobs.py`)** — 25-style selector + modifier stacking + `"Subtitles: OFF (default)"` toggle, Custom Prompt interpreter & saved presets UX, HTML5 segment pre-render preview, persisted project/plan/render state across reload, `timeline_render` interrupted-job recovery via `/api/v1/jobs/{id}/retry`, cold `/timeline` & `/videos/:id` 404/layout fixes + **live E2E browser verification** (`72` frontend files / `348` tests + `vite build`, `31` backend tests pass, `0` console/HTTP errors). | **Medium–Extra High** |
| **ZE-10.1–ZE-10.2** | 🟢 | **Safe Dead-Code Cleanup, Docs Sync & Multi-Category CPU Acceptance Benchmark (`test_phase10_acceptance_benchmark.py`, `docs/*.md`, `App.tsx`)** — Removed verified unused imports/dead nav branches (including fixing `/exports` route rendering), synced all 6 `docs/` guides with `<ZEZEDIT_ROOT>` placeholders, verified multi-category CPU acceptance benchmark across heterogeneous videos/audio + full regression suites (`72` frontend files / `348` tests + `vite build`, `43` backend tests pass) + **final live browser verification** (`f05_landscape_dialogue.mp4`, `0` console/HTTP errors). | **Medium–High** |
| **ZE-11.1** | 🟢 | **Full-Repository Test & Real-Video Browser Diagnostics** — Ran all `139` backend pytest files + `72` frontend Vitest files (`348` tests) + live real-media browser audit across every route at `1440x900` and `1024x768`, logging every UI bug, slow uncached `/api/v1/setup/*` endpoint, `1%` job progress mismatch, category mismatch, and duplicate mount request. | **High** |
| **ZE-11.2** | 🟢 | **Fault Fixes & Performance Optimization (`main.py`, `setup_service.py`, `media_pipeline.py`, `avatar_presenter.py`, `App.tsx`, `CreativeStudioView.tsx`, `VideoEditDashboard.tsx`, `DashboardView.tsx`, `DocumentationView.tsx`, `WorkingQueueView.tsx`, `ShortVideoGeneratorLibrary.tsx`)** — Moved Swagger off `/docs` to `/api/docs`, added 60s TTL caching for `/setup/*`, normalized `media_pipeline.py` progress to `0–100`, populated presenter `role` strings, fixed sidebar `pushState` URL syncing, aligned all 10 `StyleCategory` tabs across 25 styles, fixed `9:16`/`1:1`/`16:9` pre-render framing, added safe `<MarkdownView />`, deduplicated `VideoEditDashboard` mount fetches, added `360p` resolution filter & fixed `test_permanent_novelty_on_multiple_batches` scene fixture (`test_session23_real_media_ai_quality.py` `64/64` pass). | **High** |
| **ZE-11.3** | 🟢 | **Code Deduplication & Dead-Code Cleanup (`utils/formatters.ts`, `DashboardView.tsx`, `ShortVideoGeneratorLibrary.tsx`, `VideoEditDashboard.tsx`, `ExportInspectionDrawer.tsx`, `AIProviderManager.tsx`, `SettingsManager.tsx`, `SetupDiagnosticsView.tsx`)** — Consolidated duplicated byte & clock duration formatters into `frontend/src/utils/formatters.ts`, extracted shared `<MarkdownView />`, verified zero unused locals/parameters via `tsc --noEmit --noUnusedLocals --noUnusedParameters`, and preserved all user options and test suites (`72/72` files). | **High** |
| **ZE-11.4** | 🟢 | **Modern Web Studio UI Redesign (`index.css`, `Button.tsx`, `Card.tsx`, `App.tsx`, `DashboardView.tsx`, `ShortVideoGeneratorLibrary.tsx`, `WorkingQueueView.tsx`, `TimelineEditor.tsx`)** — Unified `TimelineEditor` and app chrome onto the obsidian/graphite + studio indigo palette with tactile button highlights, `tabular-nums`, explicit property transitions, `unslop` craft alignment across all options intact, verified via `vite build` (`3.50s`), `vitest` (`72/72` files, `348/348` tests pass), backend tests (`15/15` setup/voice/security tests pass), and live browser verification across both `1440x900` and `1024x768` (`0` console errors, `0` HTTP `>=400` errors on follow-up). | **Extra High** |
| **ZE-12.1** | 🟢 | **Unified Studio UX & High-Energy Library Hub (`ShortVideoGeneratorLibrary.tsx`, `styles/index.css`, `App.tsx`)** — Upgraded `.dark` palette contrast (`#0c0d10` canvas, `#14161c` surface, `#f8fafc` primary ink, `#cbd5e1` secondary, `#94a3b8` muted), redesigned the Short Video Generator header with live library KPI metrics and `"25 Styles & Batch AI Ready"` indicator, energized the ingestion dropzone with pipeline pills, added card hover-preview & multi-select `"Combine Selected (N)"` handoff to multi-video Studio (`vite build` `5.40s`, `72/72` Vitest files / `348/348` tests pass). | **High** |
| **ZE-12.2** | 🟢 | **Unified `Generate Shorts` Mode Switcher (`GenerateShortModal.tsx`, `VideoEditDashboard.tsx`, `constants/creativeStyles.ts`, `CreativeStudioView.tsx`, `generateShortModalUnified.test.tsx`)** — Extracted shared Creative Studio constants/helpers, added 4-mode switcher (`Discovery Batch`, `25 Creative Styles`, `Custom Prompt`, `Saved Presets`) inside `GenerateShortModal` with lazy ref-guarded API loading (fixed `catalogLoaded` cleanup race that stalled `finally()`), inline auto-analysis banner, subtitles OFF default, `Auto-Render MP4` / `Compile Timeline Only` toggle, collapsible Music/Narration/Avatar controls, and wired `VideoEditDashboard` handlers while keeping `Discovery Batch` default (`vite build` `3.67s`, `73/73` Vitest files / `350/350` tests pass). | **Extra High** |
| **ZE-12.3** | 🟢 | **Integrated Creative Studio Workspace Tab & Pre-Render Stage (`VideoEditDashboard.tsx`, `CreativeStudioView.tsx`, `videoDashboardCreativeStudioTab.test.tsx`)** — Embedded the full Creative Studio (25 styles, Custom Prompt, Saved Presets, Music beat-sync upload/extract, narration + presenter presets, character cluster overrides, sticky `9:16`/`1:1`/`16:9` storyboard & preview player, job recovery) directly as a `Creative Studio` tab inside `VideoEditDashboard` with per-video plan & `localStorage` isolation (`proj.asset`), `Active` source badge, inline analysis prompt, direct `Generated Videos` refresh/handoff callbacks, and distinct `Multi-Video Studio` standalone link (`vite build` `3.18s`, `74/74` Vitest files / `351/351` tests pass). | **Extra High** |
| **ZE-12.4** | 🟢 | **Persistent Outputs Hub & Video Edit Dashboard Polish (`VideoEditDashboard.tsx`, `DashboardView.tsx`, `TimelineEditor.tsx`, `videoDashboardCreativeStudioTab.test.tsx`)** — Confirmed Creative Studio timeline exports persist `media_asset_id` + `timeline_id` into `exports`, added `All Sources` / `Studio Sequences` / `Batch Shorts` filter pills, `Studio Sequence` vs `Batch Short` badges, and direct `Edit sequence in Timeline Editor` handoff in `Generated Videos`, updated `DashboardView` to `11-tab studio dashboard`, and unified 50 remaining legacy amber/dim accents, sliders, icons, and transition controls in `TimelineEditor.tsx` onto studio indigo + graphite (`vite build` `3.18s`, `74/74` Vitest files / `352/352` tests pass). | **High** |
| **ZE-12.5** | 🟢 | **Full Regression Tests & Live Real-Video Browser E2E Audit (`vitest`, `pytest`, isolated `:8025` real-MP4 browser pass)** — Passed `tsc && vite build` (`3.32s`), `74/74` Vitest files (`352/352` tests), `24/24` backend regression tests (`phase1/4/6/7/8/9/10`, `setup`, `hardware`, `voice_studio` in `76.58s`), and live browser E2E audit at `1440×900` and `1024×768` (`0` console errors, `0` HTTP `>=400` responses). Applied 3 `1024×768` polish fixes (`xl:grid-cols-6` filter grid, visible multi-select checkbox border, `xl:grid-cols-2` / `whitespace-nowrap` in embedded Creative Studio) and cleaned up temp server/storage cleanly. | **Medium** |

---

## 3. Known External Limitations (Host / Platform Side)

1. **YouTube API Default Quota:** Unextended Google Cloud projects get `10,000` units/day (~6 uploads/day); ZEZEdit's Quota Guard automatically spaces larger batches across daily reset windows.
2. **Meta (Instagram & Facebook) Live Publishing:** Requires your own Meta Developer App ID/Secret (entered in UI), a Business/Creator Instagram account linked to a Facebook Page, Meta App Review for external users, and a public HTTPS URL (`ZEZEDIT_SOCIAL_PUBLIC_BASE_URL`) for Instagram Reels media pull.
3. **Hardware:** Host laptop has Intel Core i3-1220P with Intel UHD integrated graphics (supports CPU & Intel QSV encoding; no NVIDIA CUDA GPU).
