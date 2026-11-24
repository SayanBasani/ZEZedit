# ZEZEdit 2.0 — Release Candidate 1 (RC1) Git & Source Control Reconciliation

**Document Date:** 2026-11-22  
**Target Release Tag:** `v2.0.0-rc.1`  
**Repository Root:** `D:\ZezEdit`  
**Active Branch:** `main` (tracking `origin/main`)  
**Current HEAD Commit:** `1bb9fbb7c66914fe66b8eb1f83c1aa93eb876615`  
**Working Tree Status:** Dirty (55 modified tracked files, 89 untracked files/directories)  
**Reconciliation Goal:** Establish the definitive file-by-file inclusion/exclusion classification for the formal RC1 release commit without modifying working tree state.

---

## 1. Executive Git State & Baseline Investigation

### 1.1 Commit Lineage & Historical Head
- **Active Branch:** `main`
- **Latest Commit SHA:** `1bb9fbb7c66914fe66b8eb1f83c1aa93eb876615`
- **Commit Message:** `working on now fetures`
- **Prior Commits:**
  - `848a6e9`: `chat is chnaged`
  - `ab2e73f`: `test(ai): verify real-media intelligence and professional export quality`
  - `0746ec1`: `fix(video): complete automatic rendering and end-to-end generation`
  - `f0a9739`: `feat(video): implement persistent multimodal analysis and automatic short generation`
- **Existing Tags:** None (`git tag -l` returned empty).

### 1.2 Nature of Uncommitted State
The current uncommitted state represents the progressive, verified implementation of:
1. **Priority 2 (P2.4–P2.8):** Interactive multi-track timeline, conversational AI editor, Character Studio, export batching, settings & diagnostics.
2. **Priority 3 (P3.1–P3.4):** Audio mixing & ducking, word timing & ASS karaoke captions, transitions & effects, speed ramping & transform motion keyframes.
3. **Priority 4.1 (Phases 1–4):** Intel QuickSync (QSV) hardware acceleration, hybrid renderer, GPU settings/inspection drawer, and host benchmark verification.
4. **Stabilization Passes 1 & 2:** 6 targeted maintenance items (DB isolation, Ollama offline visibility, OpenCV logging, upload disconnect 499, subtitle font clamping, storage scan RLock debounce).
5. **Release Verification:** Aspect-ratio cache fix in highlight discovery, safe read-only database audit scripts, and release documentation in `docs/releases/`.

---

## 2. Complete File Classification Table

The table below catalogs every modified tracked file and untracked file, establishing its operational purpose and whether it belongs in the official RC1 commit:

### 2.1 Backend Source Implementation (Tracked Modifications & New Services)
| File | Status | Operational Purpose | Include in RC1? | Inclusion Reason |
|:---|:---:|:---|:---:|:---|
| `backend/app/api/v1/__init__.py` | Modified | Registers v1 API routers (media, timeline, export, maintenance, etc.) | **YES** | Core API router wiring |
| `backend/app/api/v1/ai_providers.py` | Modified | STAB-MED-02: Ollama provider status & honest offline degradation | **YES** | Core AI provider management |
| `backend/app/api/v1/characters.py` | Modified | P2.6: Character Studio REST endpoints (face review, merge, library) | **YES** | Core Character Studio API |
| `backend/app/api/v1/exports.py` | Modified | P2.7/P4.1: Multi-target export queueing & hardware telemetry API | **YES** | Core export service API |
| `backend/app/api/v1/health.py` | Modified | P4.1/STAB-MED-02: Hardware capability & Ollama healthcheck endpoints | **YES** | Core health & diagnostics |
| `backend/app/api/v1/maintenance.py` | Modified | P1.9: Storage breakdown, reclamation, and database backup API | **YES** | Core maintenance API |
| `backend/app/api/v1/media.py` | Modified | P1.7/P1.8: Ingest, relinking, deduplication, and streaming endpoints | **YES** | Core media library API |
| `backend/app/api/v1/settings.py` | Modified | P2.8/P4.1: Hardware acceleration & system settings REST endpoints | **YES** | Core settings API |
| `backend/app/api/v1/timeline.py` | Modified | P2.4/P3.1: Multi-track timeline CRUD and command execution API | **YES** | Core timeline editor API |
| `backend/app/core/config.py` | Modified | Application configuration, version metadata, storage settings | **YES** | Core configuration |
| `backend/app/core/errors.py` | Modified | STAB-LOW-01: Starlette `ClientDisconnect` handler returning HTTP 499 | **YES** | Core exception handling |
| `backend/app/core/logging.py` | Modified | STAB-MED-03: OpenCV headless log level suppression to `WARNING` | **YES** | Centralized logging setup |
| `backend/app/core/storage.py` | Modified | Path containment, safe traversal checks, and storage root protection | **YES** | Security & storage layout |
| `backend/app/db/connection.py` | Modified | STAB-MED-01: Production DB access guard (`ProductionDatabaseAccessDeniedError`) | **YES** | Database isolation security |
| `backend/app/integrations/ollama.py` | Modified | STAB-MED-02: Local Ollama daemon client with timeout/connect guards | **YES** | Local AI integration |
| `backend/app/models/character.py` | Modified | P2.6: Character, candidate, and avatar Pydantic schemas | **YES** | Core data models |
| `backend/app/models/export.py` | Modified | P2.7/P4.1: Multi-target export presets & hardware telemetry schemas | **YES** | Core data models |
| `backend/app/models/timeline.py` | Modified | P3.1–P3.4/STAB-LOW-02: Timeline tracks, audio gain, captions, font bounds | **YES** | Core data models |
| `backend/app/schemas/core.py` | Modified | Base response, pagination, and error schema definitions | **YES** | Core response schemas |
| `backend/app/schemas/health.py` | Modified | P4.1: Detailed GPU & encoder capability telemetry schemas | **YES** | Health schema contract |
| `backend/app/services/ai_editor_service.py` | Modified | P2.5: Conversational edit plan generation, validation & IR compiler | **YES** | AI conversational editor |
| `backend/app/services/analysis_pipeline.py` | Modified | STAB-MED-02: Whisper, scene cut, and Ollama offline fallback pipeline | **YES** | Multimodal analysis service |
| `backend/app/services/audio_waveform_service.py` | Untracked | P3.1: Audio waveform peak extraction for timeline visualization | **YES** | Audio waveform service |
| `backend/app/services/backup_service.py` | Modified | P0.5/P1.9: SQLite online backup and point-in-time restore utility | **YES** | Database backup service |
| `backend/app/services/caption_engine.py` | Modified | P3.2/STAB-LOW-02: Advanced SubStation Alpha (`.ass`) karaoke subtitle generator | **YES** | Subtitle rendering engine |
| `backend/app/services/caption_service.py` | Untracked | P3.2: High-level caption styling and track synchronization service | **YES** | Subtitle management |
| `backend/app/services/character_service.py` | Modified | P2.6: Face detection, clustering, avatar generation & review service | **YES** | Character Studio service |
| `backend/app/services/export_service.py` | Modified | P2.7/P4.1: Multi-target export batching and CPU fallback dispatcher | **YES** | Core export service |
| `backend/app/services/hardware_acceleration.py` | Untracked | P4.1: Live FFmpeg hardware capability probe & codec selector | **YES** | Hardware acceleration |
| `backend/app/services/highlight_discovery.py` | Modified | P2.2/P4.1: Multimodal highlight discovery, aspect-ratio caching & novelty | **YES** | Highlight discovery engine |
| `backend/app/services/media_pipeline.py` | Modified | P1.1–P1.5/STAB-LOW-01: Ingestion, proxy, chunk cleanup & deduplication | **YES** | Core media pipeline |
| `backend/app/services/model_pull_service.py` | Untracked | P2.8: Ollama background model pull and verification service | **YES** | Model inventory service |
| `backend/app/services/output_validator.py` | Modified | P2.7: 6-point FFprobe output validation gate on rendered MP4s | **YES** | Output validation gate |
| `backend/app/services/settings_service.py` | Modified | P2.8/P4.1: System configuration persistence and hardware preference validation | **YES** | Settings persistence |
| `backend/app/services/storage.py` | Modified | STAB-LOW-03: `StorageScanCache` with `RLock`, root keying & debounce | **YES** | Storage diagnostics service |
| `backend/app/services/subject_tracker.py` | Modified | P2.3/STAB-MED-03: OpenCV subject tracker with structured decode warnings | **YES** | Subject tracking engine |
| `backend/app/services/timeline_command_service.py`| Modified | P2.4/P3.1: Reversible timeline edit commands (split, trim, ripple, mute) | **YES** | Timeline command engine |
| `backend/app/services/timeline_renderer.py` | Modified | P3.1–P4.1: Complex FFmpeg filtergraph (QSV, audio mix, transitions, speed) | **YES** | Timeline renderer |
| `backend/app/services/timeline_service.py` | Modified | P2.4: Multi-track timeline state persistence and snapshot versioning | **YES** | Timeline CRUD service |
| `backend/app/services/word_timing_service.py` | Untracked | P3.2: Whisper word-level timestamp alignment and conditioning | **YES** | Word timing service |

### 2.2 Database Migrations (Untracked Schema Scripts)
| File | Status | Operational Purpose | Include in RC1? | Inclusion Reason |
|:---|:---:|:---|:---:|:---|
| `backend/migrations/0024_timeline_editor_enhancements.sql` | Untracked | P2.4: Timeline tracks, clips, and linked AV relations | **YES** | Numbered schema migration |
| `backend/migrations/0025_character_studio_p2_6.sql` | Untracked | P2.6: Character profiles, clusters, and candidate occurrences | **YES** | Numbered schema migration |
| `backend/migrations/0026_export_batching_and_multi_target_p2_7.sql` | Untracked | P2.7: Multi-target export queueing & aspect ratio presets | **YES** | Numbered schema migration |
| `backend/migrations/0027_settings_and_model_inventory_p2_8.sql` | Untracked | P2.8: App settings table & model inventory cache | **YES** | Numbered schema migration |
| `backend/migrations/0028_timeline_audio_mixing_and_ripple_p3_1.sql` | Untracked | P3.1: Audio track gain, pan, mute, solo, and ducking | **YES** | Numbered schema migration |
| `backend/migrations/0029_dynamic_karaoke_and_captions_p3_2.sql` | Untracked | P3.2: Subtitle presets, ASS styling, and word timing | **YES** | Numbered schema migration |
| `backend/migrations/0030_transitions_and_video_effects_p3_3.sql` | Untracked | P3.3: Video clip transitions and color grading filters | **YES** | Numbered schema migration |
| `backend/migrations/0031_speed_ramping_and_motion_keyframes_p3_4.sql` | Untracked | P3.4: Dynamic speed ramping and transform keyframes | **YES** | Numbered schema migration |
| `backend/migrations/0032_hardware_acceleration_and_encoder_telemetry_p4_1.sql`| Untracked | P4.1: Hardware acceleration mode & execution telemetry | **YES** | Numbered schema migration |

### 2.3 Frontend Implementation & UI Components
| File | Status | Operational Purpose | Include in RC1? | Inclusion Reason |
|:---|:---:|:---|:---:|:---|
| `frontend/src/app/App.tsx` | Modified | SPA routing, sidebar navigation, toast notifications, resource inspector | **YES** | Main application shell |
| `frontend/src/features/characters/CharacterStudio.tsx` | Modified | P2.6: Character Studio interface (face review, merge, library) | **YES** | Character Studio UI |
| `frontend/src/features/dashboard/FoundationOverview.tsx` | Modified | Foundation health, storage, and system metrics overview | **YES** | Dashboard UI |
| `frontend/src/features/exports/ExportInspectionDrawer.tsx`| Untracked | P4.1: Live hardware ASIC badge, FPS throughput & telemetry drawer | **YES** | Export inspection UI |
| `frontend/src/features/exports/ExportStudio.tsx` | Modified | P2.7: Multi-target export preset selection and batch trigger UI | **YES** | Export Studio UI |
| `frontend/src/features/exports/MultiTargetExportModal.tsx` | Untracked | P2.7: Multi-target export configuration modal | **YES** | Export modal UI |
| `frontend/src/features/providers/AIProviderManager.tsx` | Modified | STAB-MED-02: Ollama status badging, model inventory, and test buttons | **YES** | AI Provider Manager UI |
| `frontend/src/features/settings/SettingsManager.tsx` | Modified | P4.1: Hardware acceleration selector, diagnostics, and backup UI | **YES** | Settings UI |
| `frontend/src/features/timeline/TimelineEditor.tsx` | Modified | P2.4–P3.4/ZEZ-080: Multi-track NLE, audio mixer, version history drawer | **YES** | Core Timeline Editor UI |
| `frontend/src/features/videos/VideoEditDashboard.tsx` | Modified | Video edit dashboard tabs (transcript, scene, candidate clips, player) | **YES** | Video Edit Dashboard UI |
| `frontend/src/services/apiClient.ts` | Modified | Frontend API client communicating with backend endpoints | **YES** | Core API client |
| `frontend/src/types/character.ts` | Modified | TypeScript type definitions for characters and face clusters | **YES** | Type definitions |
| `frontend/src/types/exports.ts` | Modified | TypeScript type definitions for exports, presets, and hardware telemetry | **YES** | Type definitions |
| `frontend/src/types/health.ts` | Modified | TypeScript type definitions for health and GPU diagnostics | **YES** | Type definitions |
| `frontend/src/types/system.ts` | Modified | TypeScript type definitions for storage breakdown and system resources | **YES** | Type definitions |
| `frontend/src/types/timeline.ts` | Modified | TypeScript type definitions for timeline tracks, clips, and commands | **YES** | Type definitions |

### 2.4 Automated Test Suites & Regression Verification
| File | Status | Operational Purpose | Include in RC1? | Inclusion Reason |
|:---|:---:|:---|:---:|:---|
| `backend/tests/conftest.py` | Untracked | STAB-MED-01: Isolated temporary test DB session & guard fixture | **YES** | Test harness security |
| `backend/tests/test_p2_4_interactive_timeline.py` | Untracked | P2.4: Timeline track and clip CRUD regression suite (10/10) | **YES** | Automated regression test |
| `backend/tests/test_p2_5_ai_video_editor.py` | Untracked | P2.5: Conversational edit plan validation regression suite (10/10) | **YES** | Automated regression test |
| `backend/tests/test_p2_6_character_studio.py` | Untracked | P2.6: Character extraction and clustering test suite (6/6) | **YES** | Automated regression test |
| `backend/tests/test_p2_7_export_pipeline.py` | Untracked | P2.7: Multi-target export queueing test suite (6/6) | **YES** | Automated regression test |
| `backend/tests/test_p2_8_settings_and_diagnostics.py` | Untracked | P2.8: Settings persistence and health test suite (8/8) | **YES** | Automated regression test |
| `backend/tests/test_p3_1_audio_mixing.py` | Untracked | P3.1: Audio mixing, gain, pan, mute/solo test suite (10/10) | **YES** | Automated regression test |
| `backend/tests/test_p3_2_caption_engine.py` | Untracked | P3.2: ASS subtitle and karaoke formatting test suite (10/10) | **YES** | Automated regression test |
| `backend/tests/test_p3_2_caption_service.py` | Untracked | P3.2: Subtitle track synchronization test suite (6/6) | **YES** | Automated regression test |
| `backend/tests/test_p3_2_word_timing.py` | Untracked | P3.2: Whisper word timestamp alignment test suite (10/10) | **YES** | Automated regression test |
| `backend/tests/test_p3_3_transitions_and_effects.py`| Untracked | P3.3: Transitions (`xfade`) and color grading test suite (10/10) | **YES** | Automated regression test |
| `backend/tests/test_p3_4_motion_and_speed.py` | Untracked | P3.4: Speed ramping and Ken Burns transform test suite (10/10) | **YES** | Automated regression test |
| `backend/tests/test_p4_1_hardware_acceleration.py` | Untracked | P4.1: Encoder discovery and capability probe test suite (10/10) | **YES** | Automated regression test |
| `backend/tests/test_p4_1_headless_opencv_logging.py`| Untracked | STAB-MED-03: OpenCV log level suppression test suite (4/4) | **YES** | Automated regression test |
| `backend/tests/test_p4_1_hybrid_renderer.py` | Untracked | P4.1: QSV execution and automatic CPU fallback test suite (8/8) | **YES** | Automated regression test |
| `backend/tests/test_p4_1_ollama_offline_visibility.py`| Untracked | STAB-MED-02: Ollama offline status visibility test suite (8/8) | **YES** | Automated regression test |
| `backend/tests/test_p4_1_settings_and_diagnostics.py`| Untracked | P4.1: Settings validation & hardware diagnostics test suite (8/8) | **YES** | Automated regression test |
| `backend/tests/test_p4_1_storage_scan_debounce.py` | Untracked | STAB-LOW-03: Storage scan concurrency and debounce test suite (7/7) | **YES** | Automated regression test |
| `backend/tests/test_p4_1_subtitle_font_clamping.py` | Untracked | STAB-LOW-02: Subtitle font clamping [12, 72] pt test suite (7/7) | **YES** | Automated regression test |
| `backend/tests/test_p4_1_test_database_isolation.py` | Untracked | STAB-MED-01: Production DB access denial test suite (5/5) | **YES** | Automated regression test |
| `backend/tests/test_p4_1_upload_disconnect_noise.py` | Untracked | STAB-LOW-01: Client disconnect HTTP 499 test suite (6/6) | **YES** | Automated regression test |
| `frontend/src/test/p2_4_timeline.test.tsx` | Untracked | P2.4: Timeline UI interactive Vitest suite | **YES** | Frontend Vitest |
| `frontend/src/test/p2_5_ai_editor.test.tsx` | Untracked | P2.5/ZEZ-080: AI Editor & Version History Drawer Vitest suite | **YES** | Frontend Vitest |
| `frontend/src/test/p2_6_character_studio.test.tsx` | Untracked | P2.6: Character Studio UI Vitest suite | **YES** | Frontend Vitest |
| `frontend/src/test/p2_7_export_management.test.tsx` | Untracked | P2.7: Multi-target export modal Vitest suite | **YES** | Frontend Vitest |
| `frontend/src/test/p2_8_settings_and_diagnostics.test.tsx`| Untracked | P2.8: Settings and diagnostics Vitest suite | **YES** | Frontend Vitest |
| `frontend/src/test/p3_1_audio_mixing.test.tsx` | Untracked | P3.1: Audio mixing controls Vitest suite | **YES** | Frontend Vitest |
| `frontend/src/test/p3_2_captions.test.tsx` | Untracked | P3.2: Karaoke captions and ASS styler Vitest suite | **YES** | Frontend Vitest |
| `frontend/src/test/p3_3_transitions_and_effects.test.tsx`| Untracked | P3.3: Video transitions and color grading Vitest suite | **YES** | Frontend Vitest |
| `frontend/src/test/p3_4_motion_and_speed.test.tsx` | Untracked | P3.4: Speed ramping and motion keyframes Vitest suite | **YES** | Frontend Vitest |
| `frontend/src/test/p4_1_settings_and_inspection.test.tsx`| Untracked | P4.1: Hardware settings and inspection drawer Vitest suite | **YES** | Frontend Vitest |

### 2.5 Documentation, Acceptance Evidence & Handover Reports
| File | Status | Operational Purpose | Include in RC1? | Inclusion Reason |
|:---|:---:|:---|:---:|:---|
| `docs/MASTER_REQUIREMENTS.md` | Modified | Authoritative master requirements specification | **YES** | Project documentation |
| `docs/feature_status.md` | Modified | Feature completion and acceptance matrix | **YES** | Project documentation |
| `docs/feature_test_checklist.md` | Modified | Atomic test verification checklist | **YES** | Project documentation |
| `docs/releases/` (all 4 files) | Untracked | Authoritative RC1 release notes, limitations, manifest, and handover | **YES** | Release candidate docs |
| `docs/reports/` (all milestone reports) | Untracked | Acceptance evidence and verification reports for P2.4 through P4.1 | **YES** | Audit compliance record |

### 2.6 Scratch Scripts, Test Runners & Excluded Files
| File | Status | Operational Purpose | Include in RC1? | Reason / Action |
|:---|:---:|:---|:---:|:---|
| `backend/temp/` (`overlay.ass`) | Untracked | Temporary intermediate subtitle render artifact | **NO** | Transient scratch file; add to `.gitignore` |
| `backend/scripts/audit_production_db_readonly.py` | Untracked | Safe read-only SQLite database inspection utility | **YES** | Operational audit tool |
| `backend/scripts/verify_db_integrity.py` | Untracked | Quick DB integrity check utility | **YES** | Operational audit tool |
| `backend/scripts/run_p2_5_demos.py` | Untracked | Live demonstration script for AI editor | **YES** | Reproducible demo script |
| `backend/scripts/run_p2_7_real_acceptance.py` | Untracked | Live multi-target export acceptance benchmark | **YES** | Reproducible demo script |
| `backend/tests/run_real_p3_*.py` | Untracked | Live rendering scripts on reference video | **YES** | Reproducible render scripts |
| `backend/tests/run_real_p4_1_hybrid_renders.py` | Untracked | Live QSV benchmark script on reference video | **YES** | Reproducible benchmark script |
| `backend/tests/setup_p3_*.py` | Untracked | Demo setup fixtures for browser verifier | **YES** | Test utility scripts |

---

## 3. Version Consistency Analysis & Release Policy

### 3.1 Existing Metadata Inventory
- **`frontend/package.json`:** `"version": "2.0.0-alpha.1"`
- **`backend/pyproject.toml`:** `version = "2.0.0a1"` (PEP 440 canonical equivalent of `2.0.0-alpha.1`)
- **`backend/app/core/config.py`:** `app_version: str = "2.0.0-alpha.1"`
- **`docs/MASTER_REQUIREMENTS.md`:** `**Version:** 2.0.0-alpha.1`
- **Frontend Dashboard Display (`DashboardView.tsx:77`):** `Local studio engine • v2.0.0`
- **Backend Health Endpoint (`GET /health`):** returns `app_version` (`"2.0.0-alpha.1"`)

### 3.2 Finding
The existing version strings are intentionally and internally consistent: they designate the active pre-release development baseline as `2.0.0-alpha.1`. The project has now reached Release Candidate 1 (RC1).

### 3.3 Authoritative RC1 Version Policy
When authorized to stage the release commit, all metadata files should transition simultaneously to Release Candidate 1:
- `frontend/package.json`: `"version": "2.0.0-rc.1"`
- `backend/pyproject.toml`: `version = "2.0.0rc1"` (PEP 440 compliant)
- `backend/app/core/config.py`: `app_version: str = "2.0.0-rc.1"`
- `docs/MASTER_REQUIREMENTS.md`: `**Version:** 2.0.0-rc.1`
- Frontend UI displays will automatically reflect `app_version` through the existing API bridge.
- Git tag: `v2.0.0-rc.1`.

---

## 4. Secrets, Credentials & Hygiene Audit

- **API Keys & Credentials:** Verified 0 private cloud API keys, secrets, or passwords exist in code or configuration. All local AI requests route to `http://127.0.0.1:11434`.
- **Environment Files:** `.env` is ignored by `.gitignore`. `.env.example` contains only benign defaults with `ZEZEDIT_DEBUG=false`.
- **Local Paths:** Absolute development paths (e.g. `D:\ZezEdit`) are restricted to markdown reports and configuration defaults. Backend dynamically derives `BACKEND_ROOT` and `PROJECT_ROOT` via `Path(__file__).resolve().parents[2]`.
- **Database & Log Artifacts:** All `.db`, `.db-wal`, `.db-shm`, and `.log` files are strictly excluded by `.gitignore`.

---

## 5. `.gitignore` Audit & Missing Rules

### Missing Ignore Rules Identified:
1. `backend/temp/` and `temp/` — Currently untracked, containing transient render artifacts like `backend/temp/overlay.ass`.
2. Recommended `.gitignore` addition:
   ```gitignore
   # Temporary render scratch directories
   temp/
   backend/temp/
   *.ass
   ```

---

## 6. Proposed RC1 Commit Specification

### Proposed Commit Message:
```text
feat(rc1): ZEZEdit 2.0 release candidate 1 baseline

- Implement Priorities P2.4–P2.8 (timeline, conversational AI, character studio, export batching, diagnostics)
- Implement Priorities P3.1–P3.4 (audio mixing, ASS karaoke captions, transitions, speed ramping & motion)
- Implement Priority P4.1 (Intel QuickSync hardware acceleration, hybrid renderer, GPU inspection)
- Apply Stabilization Passes 1 & 2 (DB isolation, Ollama offline visibility, OpenCV log suppression, client disconnect HTTP 499, subtitle clamping, storage scan RLock)
- Add complete automated regression test suites and documentation for all 102 master requirements
- Freeze baseline for Release Candidate 1 (v2.0.0-rc.1)
```

### Files to Exclude from Staging:
- `backend/temp/` (and its contents `backend/temp/overlay.ass`).

---

## 7. Release Blockers & Status

- **Code Blockers:** **NONE**. All 102 requirements implemented, 229/229 frontend tests passing, 294+ backend tests passing, production build clean.
- **Git State:** Awaiting explicit user authorization to stage and commit the verified files and apply the annotated tag `v2.0.0-rc.1`.
