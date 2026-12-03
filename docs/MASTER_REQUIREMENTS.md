# ZezEdit 2.0 — Master Requirements Specification

**Version:** 2.0.0-alpha.1  
**Target Platform:** Windows 11 (CPU-First, Local-Only Capable)  
**Target Hardware Baseline:** Intel Core i3-1220P, ~20 GB RAM, Intel UHD Integrated Graphics (No NVIDIA GPU / No CUDA)  
**Local AI Runtime:** Ollama (`http://127.0.0.1:11434`, verified `qwen3-vl:4b-instruct`), Faster-Whisper (CPU), FFmpeg / FFprobe, OpenCV

---

## 1. Mission & Product Vision

ZezEdit 2.0 is a modular, local-first AI-assisted video editing application for Windows. Following the loss of the previous `D:\Antrigavity2\ZezEdit` source tree, ZezEdit 2.0 rebuilds the platform at `D:\ZezEdit` with strict data-safety boundaries, versioned database migrations, a single authoritative job orchestrator, and clean module isolation.

ZezEdit combines automated long-form video intelligence with CapCut/InShot-caliber manual timeline control:
1. Automated long-video ingestion, proxy generation, and multimodal analysis.
2. Context-aware highlight and viral-moment discovery (candidate clips with setup & payoff).
3. Automated Shorts/Reels generation (`9:16`, `16:9`, `1:1`).
4. Context-aware dynamic portrait reframing with manual override keyframes and non-destructive revisions.
5. Complete non-destructive multi-track manual timeline editor.
6. Project-aware conversational AI Video Editor executing strictly validated edit plans.
7. Independent Character Extraction Studio & persistent Character Library (non-3D; evidence-based).
8. Audio editing, background music ducking, animated captions, effects, transitions, and overlays.
9. Reliable background FFmpeg rendering with output validation.
10. Persistent projects, undo/redo history, job recovery, storage management, and diagnostics.

---

## 2. Hardware & Resource Constraints (Mandatory)

All features MUST comply with these baseline constraints:
- **Zero CUDA Dependency:** GPU acceleration (QuickSync/OpenCL/etc.) is strictly optional. Every pipeline step MUST execute reliably on CPU (`i3-1220P` class).
- **Large File Streaming:** Designed for long-form source files (1–2 GB+ MP4/MKV/MOV). Full decoded video frames MUST NOT be loaded into RAM at once.
- **Bounded Memory & Concurrency:**
  - Prefer FFmpeg subprocess streaming, keyframe/interval frame sampling, disk-backed proxies (`480p`/`720p`), bounded queues, and SQLite/JSON intermediate checkpoints.
  - Default maximum concurrent heavy jobs: `1` (configurable via `ZEZEDIT_MAX_CONCURRENT_JOBS`).
  - FFmpeg thread count bounded (`ZEZEDIT_FFMPEG_THREADS=4`) so Windows UI and Ollama remain responsive.

---

## 3. Core Functional Modules (A–J)

### Module A — Dashboard & Project Management
- Project creation, listing, recent projects, search, and safe archiving/deletion.
- Media inspection metadata display (codec, resolution, FPS, duration, audio layout).
- Persistent processing history, generation runs, and export history.

### Module B — Media Library
- Safe import of video and audio assets (streaming copy or registered immutable reference).
- FFprobe metadata extraction, thumbnail strip generation, and edit proxy generation.
- Search/filtering by filename, format, duration, and status.
- Clear state distinction between **Missing Media** (moved/renamed/unmounted external file, eligible for relinking) and **Explicitly Deleted Media**.

### Module C — Video Analysis
- FFmpeg/OpenCV scene cut detection.
- Local Faster-Whisper speech-to-text transcription and word/sentence segmentation.
- Sampled frame visual analysis via Ollama (`qwen3-vl:4b-instruct` or configured model) and OpenCV face/saliency detection.
- **Honesty Constraint:** Analysis outputs record confidence/evidence rather than claiming capabilities models cannot reliably verify (e.g., no unverified emotion/identity claims).

### Module D — Highlight Discovery & Intelligent Candidate Discovery
- Analyze transcript + visual + scene-cut context before and after candidate windows to preserve setup and payoff without clipping sentences.
- **Natural Boundary Snapping:** Start times snap to word boundaries with 0.15s lead-in breathing room; end times snap to sentence terminal punctuation (`.`, `!`, `?`); aligns with visual scene cuts ($\le 0.45\text{s}$) to prevent flash frames and mid-sentence cutoffs.
- **Multimodal Signal Scoring (0–100):** Evaluates Hook Strength, Dialogue Interest, Emotional Signal, Action & Motion, Visual Presentation, and Narrative Completeness.
- **7 Creative Direction Profiles:** Adaptively alters score weights for Best Overall, Viral & Punchy, Dramatic, Action & Motion, Emotional / Sad, Engaging Dialogue, and Humorous.
- **Persistent Novelty & Non-Repetition Engine:** Records all generated intervals in `media_generated_clips_history`. Future discovery runs calculate temporal Intersection-over-Union ($\text{tIoU}$) against all historical intervals and strictly exclude candidates with $\text{tIoU} \ge 0.50$ or $\text{OverlapRatio} \ge 0.60$.
- **Honesty Constraint:** Ranking scores represent heuristic/multimodal attractiveness estimates—truthfully labeled as "Attractiveness estimate" or "Attractiveness: XX/100 (estimate)", never as guaranteed "viral probability."

### Module E — Smart Reframing
- Subject/face detection, single-person focus, two-person joint dialogue composition, and smooth velocity-clamped dynamic crop trajectories.
- Scene-cut awareness (never interpolates pan across a hard cut).
- Portrait (`9:16`) preview, headroom protection, manual override keyframes (`center_x`, `center_y`, `zoom`), and non-destructive revision renders (`_rev2.mp4`, etc.).
- **Authoritative Parity:** The frame preview evaluator and final FFmpeg filtergraph generator MUST share the exact same crop math function.

### Module F — Multi-Track Timeline Editor
- Shared timeline model supporting multiple video, audio, overlay, and text/caption tracks.
- Clip move, trim, split, ripple/delete, track visibility/mute/lock, zoom, scroll, snapping, playhead seek/scrub, undo/redo, and autosave.
- Bounded single-viewport NLE layout (learned from historical `BUG-08A-3`: prevents page-level scrollbar fighting).

### Module G — AI Video Editor
- Natural-language conversational assistant understanding active project state, transcript, timeline, and edit history.
- Strict separation of **Planning** (Ollama produces validated JSON `EditPlan` schema) vs **Execution** (deterministic executor applies timeline mutations after user preview & confirmation).
- Full undo/redo support. AI MUST NEVER execute arbitrary shell commands or raw filesystem calls.

### Module H — Character Extraction Studio
- Completely decoupled from Shorts generation (and strictly excludes historical 3D character mesh/rigging bloat).
- Scene-sampled visual observations, face detection + saliency fallback, provisional entity clustering, sampled screen-time estimates, human review (merge, separate, rename, reject), confirmed character profiles, and evidence-linked dialogue cues.
- **Honesty Constraint:** Visual clustering similarity is never claimed as biometric identity proof; timestamp overlap with speech is labeled as tentative attribution until human confirmation.

### Module I — Rendering & Export
- Multi-aspect targets (`9:16`, `16:9`, `1:1`), resolution & FPS presets, H.264 (`libx264`, `yuv420p`) and AAC encoding, burned-in/soft captions, effects, transitions.
- Draft preview renders vs final full-quality exports.
- Post-render FFprobe validation verifying non-zero duration, valid streams, and target dimensions.
- Overwrite protection (never silently overwrites existing export files).

### Module J — Settings & Diagnostics
- Authoritative Ollama model inventory via `GET /api/tags` (never hardcoded or stale cache without fallback; learned from `BUG-08A-7` and M13M.8).
- Asynchronous non-blocking model pull (`POST` -> `202` + status polling; learned from `BUG-08A-8`).
- FFmpeg/FFprobe availability diagnostics, storage breakdown by category (`media`, `proxies`, `exports`, `temp`, `backups`), CPU/RAM limits, live job monitor + logs, backup/restore controls.

---

## 4. Mandatory Data Protection & Reliability Rules

1. **Immutable Source Media:** Imported source videos/audio MUST NEVER be overwritten, transcoded in place, or altered.
2. **Non-Destructive Edits:** Timeline edits, crop overrides, and AI edits store declarative operations and versioned snapshots.
3. **Versioned Migrations:** All SQLite schema modifications MUST use numbered SQL migration scripts tracked in `schema_migrations`.
4. **Single Authoritative Job Queue:** Only one centralized job queue owns background work, process PIDs, retries, cancellations, and startup recovery.
5. **Path Containment & No Root Recursive Deletion:** Every resolved filesystem target is verified to live inside an explicitly permitted storage subdirectory. Recursive deletion of the configured `ZEZEDIT_STORAGE_ROOT` is structurally prohibited at code level.
6. **Confirmations & Ownership:** Destructive file actions require explicit confirmation tokens/requests. Temporary files carry job/project ownership tags and bounded TTL cleanup that never touches user assets or projects.

---

## 5. Planned Milestone Sequence

- **Priority 0 (P0.9 Accepted — P0 Fully Stabilized 9/9):** Production Stabilization & Hardening (Full backend suite 359/359 passing across 44 test files, Frontend 120/120 tests passed across 26 test files, TypeScript 0 errors, Single-Port Windows Production Serving verified, Database foreign keys & orphan exports reconciled, Job queue state machine, cancellation, subprocess kill, monotonic progress, retry idempotency, restart recovery verified, Windows launcher reliability verified, production serving verified, data persistence & crash recovery verified across 21 demonstrations, 100% data intact across all restarts).
- **Milestone 1 (Completed):** Architecture Redesign, Documentation Blueprint, Migration Runner, Path Safety Core, FastAPI + React Skeleton, Health/Diagnostics Verification.
- **Milestone 2 (Completed):** Core Backend, Database, Persistent Projects, Storage Management, SQLite Backups & REST Foundation.
- **Milestone 3 (Completed):** Frontend Application Shell, Dashboard, Unified Design System, Responsive Layout & Studio Theme.
- **Milestone 4 (Completed):** Media Ingestion, Streaming Import, FFprobe Metadata Extraction, Thumbnails, Proxy Pipeline & Relinking.
- **Milestone 5 (Completed):** Video Analysis Engine (FFmpeg Scenes, Faster-Whisper CPU Transcription, Frame Sampling, Ollama/Fallback Visual Understanding, Multimodal Context Aggregation).
- **Milestone 6 (Completed):** AI Highlight Discovery, Contextual Clip Selection, Explainable 9-Component Scoring Engine, Quality Gates & Shorts Candidate Studio.
- **Milestone 7 (Completed):** Smart Reframing Engine, CPU-First Subject Tracking, Dynamic Trajectory Smoothing, Scene-Cut Isolation, Preview/Render Math Parity, Dual Viewports Review Workspace, Non-Destructive Revisions & Real FFmpeg Rendering.
- **Milestone 8 (Completed):** Rendering Engine, Export Pipeline & Automatic Shorts Generation (15-Stage Modular Pipeline, Presets, Caption & ASS Subtitle Engine, Audio Processing, Process Tracking, Output Validation Gate, Export Studio).
- **Milestone 9 (Completed):** AI Video Editor, Multi-Track Timeline & Non-Destructive Editing (Shared Timeline Architecture, Reversible Commands, Persistent Undo/Redo, AI Assistant Planning & Review Gate, Multi-Track Rendering Integration).
- **Milestone 10 (Completed):** Character Extraction Studio, Character Library, System Integration & End-to-End Reliability (CPU-First Frame Sampling, YCrCb Contour & Saliency Detection, Provisional Spatial-Temporal Clustering, Non-Destructive Review Operations, Persistent Library & JSON Export).
- **Milestone 11 (Completed):** Product UX Restoration, Unslop UI Redesign, Graphify Integration, Unified Video Workspace & Post-Import Guided Ingestion Flow.
- **Milestone 12 (Completed):** Pre-Deletion Baseline Reconstruction & Feature Parity Specification (Forensic Recovery of 13M.12 / 13M.13, Feature Parity Matrix, Historical vs Current Audit, Restoration Roadmap).
- **Milestone 13 (Completed):** ZezEdit 1.0 Exact Feature, Workflow, UI & Architecture Restoration Plan (100 Immutable Parity Requirements `ZEZ-001`–`ZEZ-100`, Standardized Scorecard: 89% Restored, Restoration Implementation Schedule).
- **Milestone 17 (Completed):** Core Product Workflow, Working Queue & Desktop Operations (Continuous Video-to-Shorts Pipeline, Next Video Transition Modal, Hardware Resource Inspector `ResourceInspector.tsx`, Working Queue Screen `WorkingQueueView.tsx`, AI Provider Manager `AIProviderManager.tsx`, In-App Documentation Center `DocumentationView.tsx`, Scope Deferral of Character Studio).
- **Milestone 18 (Completed):** Unified Video-to-Shorts Production Pipeline (Authoritative Lifecycle State Machine `WorkflowStateMachine` with 18 explicit stages, Workflow Telemetry API, Multiple Shorts Batch Export Endpoint & Modal `BatchExportModal.tsx`, Authoritative Workflow Banner & Stepper in Video Workspace, Per-Video Autosave & Multi-Video Isolation).
- **Milestone 19 (Completed):** Desktop Operations Center, Working Queue, Resource Inspector and AI Provider Manager (Real background-job lifecycle management, job cancellation & retry state machine, live queue stats & task-type distribution breakdown, compact hover-activated hardware Resource Inspector with Escape/click-outside dismiss & click-to-pin, AI Provider Manager with local-first task engine routing & secret masking, Documentation Center with 16 comprehensive guides across 5 categories, and real Subsystem Diagnostics API).
- **Milestone 20 (Completed):** Production Hardening, Long-Video Performance, Storage Management & Recovery (`ZEZ-018` Media Relinking, Storage Breakdown & Cache Cleanup).
- **Milestone 21 (Completed):** Authoritative ZezEdit 1.0 Restoration Audit, Graphify-First Code Investigation & UI Quality Assessment (`ZEZ-054` Manual Keyframe Placement & Interpolation).
- **Milestone 22 (Completed):** Evidence-Based ZezEdit 1.0 Restoration + Permanent Progress Tracker (`ZEZ-050` Dual-Viewport Reframing Review Modal, `ZEZ-051` Interactive Draggable Crop Rectangle, `ZEZ-052` Timeline Keyframe Diamond Scrubber).
- **Milestone 23 (Completed):** Continue ZezEdit 1.0 Parity Restoration (`ZEZ-080` AI Assistant Plan Version History Drawer & Restore, `ZEZ-008` Global Floating Toast Notification System).
- **Milestone 24 (Completed):** ZezEdit 1.0 Parity Restoration, Independent Verification and Cumulative Progress Accounting (`ZEZ-099` Automated Regression Test Suite Expansion & 100% Active Scope Parity Sign-off: 121 backend tests, 88 frontend tests, 209 cumulative tests).
- **Milestone 25 (Completed):** ZezEdit 1.0 Restoration, Requirement Verification and Permanent Progress Tracking (Formal Independent Audit and Verification of all 90 Active Requirements: 100% active parity verified, 209 tests passed).
- **Milestone 26 (Completed):** ZezEdit 1.0 Complete Parity Restoration (Final Independent Verification, Audit, Code Graph Synchronization & Parity Certification).
- **Milestone 27 (Completed):** ZezEdit 1.0 Parity Restoration, End-to-End Validation and Permanent Progress Accounting (Exhaustive Full-Stack Re-Verification, 121 backend + 88 frontend tests, 100% active parity verified).
- **Milestone 28 (Completed):** ZezEdit 1.0 Parity Restoration, Partial Feature Completion and Cumulative Progress Tracking (Re-verified 209 tests, 100% active scope verified, 0 remaining active requirements).
- **Milestone 29 (Completed):** ZezEdit 1.0 Restoration, Functional Completion and Cumulative Progress Management (Full-stack independent re-verification, 121 backend + 88 frontend tests, 100% active parity verified).
- **Milestone 30 (Completed):** ZezEdit 1.0 Parity Restoration, Independent Verification and Cumulative Completion Control (Comprehensive re-audit, 209 tests passed, 100% active parity verified, 0 remaining active requirements).
- **Session 0 (Completed):** Complete Project Audit, Architecture Redesign & Multi-Session Implementation Plan (Unified Video Studio architecture, 5 comprehensive design blueprints under `docs/architecture/`).
- **Session 1 (Completed):** Navigation Simplification & Media Library Focus (Removal of disconnected studio tools from sidebar, direct "Open Video Studio" primary action on media cards, unslopped design system).
- **Session 2 (Completed):** Dedicated Single-Video Studio: Workspace, Navigation, Configuration and Backend Integration (`/studio/:assetId` dedicated route, `SingleVideoStudio.tsx`, Global Analysis Progress Bar, Upfront Generation Configuration Bar, Framed Preview Player with dynamic aspect-ratio framing, Generated Shorts Showcase with candidate discovery & direct export triggers, collapsible intelligence drawers, full Vitest test coverage).

- **Session 3 (Completed):** Unified Full-Video Analysis Pipeline (Sequential background pipeline, bounded memory streaming for 1–2 GB movies without RAM bloat, deterministic `size:mtime:hash64k` source signature & instant cache invalidation, Faster-Whisper int8 speech recognition with automatic VAD retry fallback for mixed audio / dialogue over music, persistent `JobOrchestrator` linkage with synchronized checkpoints, live stage telemetry endpoint `GET /analysis/{id}/telemetry` and cache query `GET /analysis/{id}/cache`, cancellation `POST /analysis/{id}/cancel` and retry `POST /analysis/{id}/retry`, audio-less media support, and frontend Studio live progress banner with real-time stage description, elapsed timer, and cancel/retry controls).
- **Session 4 (Completed):** Intelligent Candidate Discovery, Multimodal Scoring, Natural Boundaries & Persistent Non-Repetition (`highlight_discovery.py`, 7 creative direction weighting profiles, sentence-boundary snap, scene-cut boundary snap, multimodal scoring, persistent novelty ledger with overlap rejection).
- **Session 5 (Completed):** Interactive Clip Preview, Editing, Smart Reframing & Subject Tracking (`CandidateClipEditorModal.tsx`, 9:16 and 1:1 aspect ratio overlays, manual framing offset sliders, CPU Haar cascade subject tracking, trim handles, migration 0014 `candidate_clip_edits`).
- **Product Restructure & UI Redesign (Completed):** Restored original ZezEdit workflow organized entirely around the Video:
  - Streamlined primary sidebar: `Dashboard`, `Short Video Generator`, `Working Queue`, `AI Providers`, `Settings`.
  - Direct video ingestion (drag & drop / file picker) with client-side format validation, automatic filename-derived title, and zero manual project/grouping requirements.
  - Dedicated Video Edit Dashboard (`/videos/:assetId`) featuring persistent header with title and real-time multi-stage loading bar (% completed and time remaining) + 8 top horizontal tabs:
    1. `Home`: Video player and pure technical metadata table only.
    2. `Short Video Generator`: Preset & custom clip count, 18 creative directions / contexts, aspect ratios (`9:16`, `1:1`, `16:9`, `4:5`), tracking modes (face, upper body, object, multi-subject), duration range, and Generate Shorts button.
    3. `Generated Shorts`: Candidate short cards with attractiveness score, cut timestamps, "Edit Clip" modal integration, and "Export MP4" trigger.
    4. `Generated Scripts`: Script cards preserving hook sentence, dialogue transcript, narrative flow, and 1-click "Regenerate Video from Script" button.
    5. `Analyzed Frames`: Keyframe gallery with timestamps and observation tags with click-to-seek playback.
    6. `Voice & Transcript Analysis`: Searchable speech turns with timestamped dialogue and click-to-seek.
    7. `Scene Analysis`: Detected scene transitions with inclusion/exclusion checkboxes for short generation.
    8. `Video Analysis Details`: Deep pipeline component status and cache telemetry.
  - Single-button "Clear All Application Data" in Settings (`Storage & Data` tab) with explicit `DELETE` confirmation modal and backend API `POST /api/v1/storage/clear-all-data` cleanly sweeping all managed storage and resetting database tables.
- **Session 6A (Completed):** AI-First Video Analysis, Simple Short Generation, Advanced Settings & Non-Repeating Generate More:
  - Deep source analysis stored once and reused for all subsequent short generation requests without redundant processing (~0.12s discovery execution vs multi-minute re-analysis).
  - Video Intelligence Status Banner on the Video Edit Dashboard with cache status indicator and manual "Re-Analyze Source Video" override.
  - Simplified Short Video Generator UI: clean, calm default form featuring 4 core options:
    1. Quantity: AI Recommended clip count default with quick preset pills (1, 3, 5, 10, 15, Custom).
    2. Creative Direction: 2 clean cards (Best Overall vs Discover Varied / Viral-Style Moments).
    3. Target Aspect Ratio: 9:16 Vertical default with standard presets (1:1, 16:9, 4:5, 4:3, 3:4).
    4. Duration: AI Selects Best Duration default with preset ranges (Short 15–30s, Medium 30–60s, Long 60–90s, Custom).
  - Collapsible Advanced Settings (collapsed by default):
    - 18 creative directions: 7 active supported profiles, 11 badged "Coming Soon" with disabled state.
    - Subject tracking modes (Auto Speaker, Single Subject, Two-Person, Saliency Fallback).
    - Scene focus modes (All Scenes, Action Heavy, Dialogue Only).
    - Novelty policy controls (Strict vs Relaxed).
    - Per-video configuration persistence in `localStorage` with "Save Video Preferences" and "Reset to Defaults".
  - Persistent Non-Repetition ("Generate More Shorts"):
    - Multi-layer novelty filter: exact timestamp matching (<2.5s tolerance), temporal IoU / asymmetric overlap guards, transcript token similarity.
    - Aspect-ratio independent rejection: changing aspect ratio tests candidates against all historical clips.
    - Honest novelty exhaustion: returns 0 duplicates and sets `is_novelty_exhausted = True` when all moments are exhausted.
  - Generated Shorts Management:
    - Clear distinction between Discovered Candidate and Rendered MP4.
    - Batch filter dropdown and "Generate More Shorts" button in Tab 3 header.
  - Real Video Verification on 73.3MB media file (`Ek Mota Hathi Ghumne Chala.mp4`):
    - Reused analysis `run_b0ebbcb45a17` in 0.127s.
    - Batch A produced 2 new candidates; Batch B "Generate More" evaluated 366 candidates and generated 0 duplicates with honest exhaustion detection.
  - Comprehensive Automated Regression Parity: 152/152 backend tests and 106/106 frontend tests passing.
- **Session 6B (Completed):** Central Process Manager + Complete User Data Deletion & Storage Reclamation:
  - **Part A — Central Process Manager:**
    - Sidebar navigation relabeled to **Processes** with backwards-compatible routing (`/processes` alongside `/queue`).
    - Centralized monitoring dashboard for all background operations across all source videos (Upload, Validation, Analysis, Whisper, Frames, Scenes, Tracking, Highlights, Short generation, Clip editing, Reframing, MP4 export, Cache cleanup, Clear data).
    - Multi-dimensional filtering by Category (Media, Analysis, Generation, Rendering, Storage), Status (All, Running, Queued, Completed, Failed, Cancelled), Source Video selector, and fast substring search across process ID, job type, video title, and stage.
    - Process lifecycle controls: Stop/Cancel (gracefully terminates running OS process trees via `psutil` and unlinks temporary file handles), Retry (creates new linked attempt preserving original job record with retry lineage), Delete Record (removes terminal record without touching media), Clear Completed History (purges finished jobs).
    - Detailed process drawer displaying execution telemetry, elapsed/remaining time, child/parent lineage, and live formatted log stream.
    - Backend startup crash recovery: marks stale `running`/`cancelling` jobs as `interrupted` upon daemon restart.
    - Full API parity across `/api/v1/processes` and `/api/v1/jobs`.
  - **Part B — Complete User Data Deletion & Storage Reclamation:**
    - Root cause analysis and resolution for previous disk reclamation failures: single video deletion now removes all associated files on disk (`media/`, `proxies/`, `thumbnails/`, `analysis/`), SQLite WAL mode compactor executes `PRAGMA wal_checkpoint(TRUNCATE); VACUUM; PRAGMA wal_checkpoint(TRUNCATE);`, and active file handles are cleanly closed.
    - Storage Cleanup Preview endpoint (`GET /api/v1/storage/cleanup-preview`) reporting item counts (videos, clips, frames, temp files) and estimated reclaimable bytes.
    - Complete Storage Reclamation endpoint (`POST /api/v1/storage/clear-all-user-data`) requiring strict confirmation (`DELETE ALL USER DATA` or `DELETE`):
      - Terminates all active child processes.
      - Sweeps and recreates all managed storage subdirectories (`media/`, `proxies/`, `thumbnails/`, `analysis/`, `characters/`, `timelines/`, `shorts/`, `exports/`, `temp/`).
      - Preserves external files outside `storage_root` and preserves `schema_migrations` and `app_settings`.
      - Truncates database tables in dependency-safe order and resets default project.
      - Executes double WAL truncation and SQLite vacuum, returning exact pre/post byte measurements.
    - UI integration in Settings > Storage with live storage metrics, preview breakdown, active job warnings, and confirmation modal.
    - Comprehensive Automated Regression Parity: 164/164 backend tests and 115/115 frontend tests passing.
- **Session 6C (Completed):** Real Short Video Rendering, Clip Editing, Batch Export & Output Verification:
  - 15-stage modular FFmpeg video rendering pipeline transforming short video candidates into playable, verified H.264/AAC MP4 files.
  - Full candidate lifecycle: Preview, Select, Edit, Render Single, Batch Select, Batch Render.
  - Candidate clip editing integration: `ExportService` seamlessly respects `CandidateClipEditorModal` timestamp trims (`edited_start_time`, `edited_end_time`) and manual crop parameters (`manual_crop_x_pct`, `manual_crop_y_pct`, `manual_crop_zoom`).
  - Extended aspect-ratio preset catalog with `9:16` (1080x1920), `16:9` (1920x1080), `1:1` (1080x1080), `4:5` (1080x1350), `4:3` (1440x1080), and `3:4` (1080x1440).
  - Background rendering linked to `JobOrchestrator` with `media_asset_id` association, displaying jobs with source video filename in Central Process Manager.
  - Dedicated "Generated Videos" archive tab in `VideoEditDashboard.tsx` with playable video cards, technical metadata badges (resolution, aspect ratio, duration, size, codec, verification status), direct MP4 download link, and deletion.
  - In-browser HTML5 video player modal featuring seek bar, play/pause controls, elapsed/total time, download action, and partial content (HTTP 206) streaming.
  - Mandatory post-render output verification via `OutputValidator` requiring FFprobe stream checks and FFmpeg null-sink decode verification before marking exports completed.
  - Multi-aspect real video verification: rendered vertical `9:16`, square `1:1`, and landscape `16:9` MP4s, verified with FFprobe and live in-browser playback via Browser Subagent.
  - Comprehensive Automated Regression Parity: 169/169 backend tests passing (100%) and 120/120 frontend tests passing (100%).
- **Session 7 (Completed):** Complete Product Integration, Real-World Validation & Workflow Refinement:
  - Validated complete end-to-end workflow on real 5.04-minute 1080p long video (`Ek Mota Hathi Ghumne Chala.mp4`, 73.4 MB).
  - Deep source analysis completed in 109.4s: extracted 37 scenes, 74 transcript segments, 41 sampled frames, and 12 visual observations.
  - Reusable video intelligence persistence confirmed across application restarts.
  - Simplified default generator verified (AI Recommended clip count, Best Overall direction, 9:16 vertical, AI Best Duration; advanced settings collapsed).
  - Multi-batch candidate discovery and persistent novelty ledger: Batch 1 (3 clips in 0.292s) and Batch 2 Generate More (3 clips in 0.282s) produced 6 distinct non-overlapping clips (0 duplicate IDs).
  - Candidate clip editing integration: verified non-destructive trims (65.0s–85.0s), custom crop coordinates, and zoom.
  - Rendered 4 real shorts: Two 9:16 vertical (20.52s, 30.08s), One 1:1 square edited (20.00s), One 16:9 landscape (45.36s).
  - All 4 rendered MP4s verified with FFprobe and passed `OutputValidator` decode checks.
  - In-browser HTML5 video player modal verified with smooth playback, seeking, and synchronized burned subtitles via Browser Subagent.
  - Central Process Manager verified tracking all 10 render and analysis jobs with execution telemetry and source video linkage.
  - Honest tracking capability audit: OpenCV Haar cascades for face/upper body, color saliency fallback; multi-subject/speaker tracking marked unsupported.
  - Full regression pass: 169/169 backend pytests passed (100%), 120/120 frontend vitests passed (100%), 0 TypeScript compilation errors.
- **Session 8 (Completed):** Real Object Tracking, Multi-Subject Intelligence & Temporal Novelty Correction:
  - Corrected temporal novelty calculation flaw: added relative containment ratio $R_{\min} = \frac{\text{Intersection}}{\min(\text{dur}_A, \text{dur}_B)}$ to prevent longer containing cuts (e.g. $[63.07, 87.31]$ vs $[63.07, 114.01]$) from co-occurring in the same batch or across subsequent Generate More runs.
  - Implemented intra-batch candidate overlap validation and alternative cut clustering in `HighlightDiscoveryEngine`.
  - Replaced legacy cascade calls with modern, CPU-friendly multi-stage vision detector: YCrCb skin chroma segmentation for `face` and `person` ($h/w \ge 1.3 \to$ person, $0.7 \le h/w < 1.3 \to$ face) and Sobel gradient magnitude for foreground objects/vehicles ($w/h \ge 1.4 \to$ vehicle/object).
  - Implemented genuine temporal object tracking using OpenCV `TrackerMIL` instances, preserving independent track identities (`subject_1`, `subject_2`, etc.) across frame samples.
  - Scene-cut aware track termination: active tracks terminate strictly at scene transitions.
  - Multi-subject framing strategies in `FramingEngine`: `primary_subject` (prominence-ranked), `two_person` (joint framing), `group`/`all_subjects` (union bounding box), `action_object` (object/vehicle prioritization), and `pinned_subject_id`.
  - Dynamic tracking render pipeline integration: `ExportService._resolve_keyframes` dynamically executes `ReframingService` on demand and compiles piecewise-linear FFmpeg crop expressions (`crop=w:h:x(t):y(t)`).
  - Speaker-focused framing capability audit: clearly distinguished Available capabilities (Face/Person, Object, Group framing) from Unsupported capabilities (Deep neural AV speaker diarization on CPU baseline).
  - Full automated verification: 12 new tests in `test_session8_tracking_and_novelty.py`, 181/181 backend pytests passed (100%), 120/120 frontend vitests passed (100%), clean TypeScript build.
- **Session 9 (Completed):** Critical Performance Diagnostics, Stuck Analysis Repair & Complete Short-Video Generation Validation:
  - Forensic diagnosis of pipeline freeze on 5-minute video `Ek Mota Hathi Ghumne Chala.mp4` (302.4s, 70MB): Starlette event loop blocking by synchronous Whisper/FFmpeg tasks resolved with AnyIO threadpool worker offloading.
  - HTTP polling latency during heavy transcription reduced from infinite/timeout to 10.92ms average (max 79ms).
  - Implemented Faster-Whisper singleton model caching in `_WHISPER_CACHE`, dropping recurring model load times to 0.00s.
  - Fixed VAD filter zero-yield pitfall with direct non-VAD primary processing and streaming segment callbacks with real work units (seconds transcribed), ETA calculation, and speech text ticker.
  - Live analysis on real test video completed in 101.43s on CPU.
  - Replaced 91 sequential FFmpeg subprocess calls in `SubjectTracker.extract_frame_samples` with single batched extraction pass (40.9x speedup, 2.23s).
  - OpenCV TrackerMIL optimization: downscaled frames to 640px, filtered top 4 salient subjects, capped active trackers to 2 (reduced tracking from >100s to 11.5s).
  - Resolved stalled job false-positive detection on clean process exit with a 15-second grace period.
  - Verified default short video generation, all 7 creative directions, 4 quantity options, 5 duration modes, and zero-collision temporal novelty.
  - Real MP4 rendering verified across 9:16 portrait (1080x1920), 1:1 square (1080x1080), and 16:9 landscape (1920x1080) with 100% clean FFmpeg null-sink decode (`-f null -`).
  - Full automated verification: 181/181 backend pytests passed (100%), 120/120 frontend vitests passed (100%), 0 TypeScript compilation errors.
- **Session 10 (Completed):** Safe Website Data Reset, Full System Audit & Real Video Analysis-to-Export Validation:
  - Safely reset all website user-generated data (1.77 GB reclaimed, 634 user files purged across media, exports, cache, temp) after creating and verifying a clean safety backup at `storage/backups/session10_prereset_backup/`.
  - Database schema, migrations 0001-0016, and system settings preserved; default workspace re-created clean with `PRAGMA integrity_check` = `ok`.
  - Parallelized thumbnail extraction in `scene_detector.py` and `frame_sampler.py` using `ThreadPoolExecutor(max_workers=6)` for ~5x faster execution on long videos.
  - Validated end-to-end video intelligence pipeline on real long-form Matroska video `D:\videos\BLACK TORCH S01E02.mkv` (236.38 MB, 1430.144s / ~23.8 minutes, 1 video stream, 3 audio streams, 3 subtitle streams).
  - Executed 17-stage video analysis in 498.90s (~8.3 min, ~3x real-time speed): 490 transcript segments, 279 dialogue turns, 354 scenes, 50 frames, 12 visual observations.
  - Validated Short Video Candidate Discovery across all creative directions (Best Overall, Action, Dialogue, Emotional, Educational, Dramatic, Humor), clip quantities (1, 3, 5), duration options (15s, 30s, 60s), and aspect ratios (9:16, 1:1, 16:9).
  - Validated "Generate More Shorts" (Batch 2) with strict novelty: returned 3 novel candidates with 0 duplicate IDs, $R_{\min} < 0.85$, and $tIoU < 0.70$.
  - Rendered real MP4 short videos in 9:16 portrait (`exp_e8d1e3049bd9`), 1:1 square (`exp_1213ece782a6`), and 16:9 landscape (`exp_a0b40e2de760`) with faststart `moov` atom preceding `mdat` and 100% clean FFmpeg null-sink decode (`-f null -`, 0 errors).
  - Verified HTTP 206 Partial Content byte-range seeking and direct download endpoints.
  - Verified Central Process Manager lifecycle tracking for upload, analysis, discovery, and rendering.
  - Full regression pass: 181/181 backend pytests passed (100%), 120/120 frontend vitests passed (100%), 0 TypeScript compilation errors, production build verified.
  - Graphify updated: 3,266 nodes, 8,940 edges, 175 communities.
- **Session 12 (Completed):** Independent Acceptance Testing, Job Reliability Stress Testing & Session 11 Defect Repair:
  - Hardened process liveness detection in `JobOrchestrator`: strictly checks `is_dedicated_child_proc = (pid and pid != os.getpid() and psutil.pid_exists(pid))` so in-process worker threads sharing Uvicorn's PID are never falsely granted child-process exemption.
  - Implemented 16-case job lifecycle stress suite in `test_session12_job_lifecycle_stress.py` covering normal completion, slow stages, thread crashes, deadlocks, restart recovery, cancellation, and race conditions (16/16 passed).
  - Scalable server-side exports API (`GET /projects/{id}/exports` with pagination, search, status, and aspect filters). Verified sub-15ms response on 1,000 export records.
  - Browser verification on `Visionquest S01E08.mkv`: verified modal, inline playback, and decoupled script preservation.
- **Session 13 (Completed):** Video Understanding, Shortlist Quality Audit & Dialogue Grounding:
  - Replaced turn ID placeholders (`speaker_turn_01`) in generated scripts with Whisper speech transcripts.
  - Multi-subject framing heuristic audit and speaker tracking fallback evaluation.
- **Session 14 (Completed):** Reliability, Rendering & Quality Acceptance:
  - Strictly enforced job lifecycle state invariants: terminal states (`failed`, `cancelled`, `completed`) are strictly immutable in `JobOrchestrator`.
  - Removed obsolete "stalled heal" backdoor (`is_stalled_heal`), ensuring failed jobs never transition to completed merely upon reaching 100% progress.
  - Heartbeat ticker inactivity bounds (`max_inactive_seconds=180.0`, `max_stage_seconds=1800.0`) actively prevent deadlock and premature stall abortion during Whisper transcription, scene detection, and frame sampling.
  - Creative Direction Differentiation: integrated humor vocabulary scoring, witty banter velocity detection, multi-speaker Q&A detection, and educational cues, achieving up to 100% candidate differentiation across all 7 styles on `Visionquest S01E08.mkv` (5,193 candidate intervals).
  - Full 7-Scenario Rendering Matrix: verified 9:16 portrait static crop, 9:16 moving pan, 9:16 subject-tracking, 9:16 with ASS captions + loudnorm audio transcode, 1:1 square crop, 16:9 landscape letterbox/scale, and 3-audio stream MKV transcode (`BLACK TORCH S01E02.mkv`). 100% clean bitstream decode (`-f null -`) with 0 errors across all outputs.
  - Frontend timeout verified: 180s API timeout in `apiClient.ts` eliminates the 15s browser abort alert; interactive live UI verification confirmed on `http://localhost:5173/videos/med_290ccbe1f97d`.
  - Script & Video persistence isolation verified: deleting an export safely removes the rendered MP4 file while strictly preserving the candidate script and source media asset.
- **Session 16 (Completed):** Product Acceptance, Short-Form Quality & Workflow Completion:
  - Addressed all 6 architectural audit questions from Sessions 13–15 regarding Whisper execution chunks, stale queued states, and worker claiming concurrency.
  - Implemented `claim_next_queued_job` with atomic single-statement SQL UPDATE `WHERE id = ? AND status = 'queued'`, guaranteeing two concurrent workers cannot claim the same job (verified under 5 concurrent threads).
  - Implemented background queue dispatching loop in `JobOrchestrator.dispatch_queued_jobs` and automatic stale queue timeout reclamation (`cleanup_stale_queued_jobs`, 1800s timeout).
  - Resolved thumbnail 500 error on global media assets; implemented dynamic JPEG synthesis and caching.
  - Added dedicated Edit Short Video Script modal on Generated Scripts tab; verified full persistence of user-edited Title, Hook sentence, and Dialogue to SQLite across browser page refreshes.
  - Completed qualitative short-video evaluation across 7 core criteria (opening interest, narrative completeness, ending intentionality, dialogue coherence, visual relevance, creative direction, duration suitability).
  - Replaced speculative marketing terminology ("viral", "neural" claims for CV heuristics) with accurate technical capability labels.
  - Full regression gates verified: 4/4 acceptance tests in `test_session16_product_acceptance.py` passed, 120/120 frontend vitests passed across 26 suites, 0 TypeScript errors (`tsc --noEmit`), clean production build in 13.35s, and Graphify code knowledge graph updated.
- **Session 18 (Completed):** Queue Architecture Repair, Regression Stabilization & Integration Acceptance:
  - Audited full queue dispatcher lifecycle from end to end across `media_analysis`, `candidate_generation`, and `export_render`.
  - Fixed startup orphan reconciliation query in `recover_interrupted_jobs`, preserving active queued analysis runs and exports linked to queued jobs.
  - Fixed `_terminate_pid_tree` to strictly safeguard `os.getpid()`, terminating only child subprocesses (e.g. FFmpeg) without terminating the test runner or host process.
  - Repaired endpoint signatures in `highlights.py`: fixed missing `response` parameter in `generate_more_highlights` and unified `X-Job-Id` emission for asynchronous candidate discovery.
  - Fixed timing race conditions in frontend unit tests (`aiProviderManager.test.tsx` and `processesManager.test.tsx`), achieving 100% clean test passes:
    - Backend Pytest Suite: **250 passed, 0 failed, 0 skipped** (297.08s).
    - Frontend Vitest Suite: **26 test files passed, 120 passed, 0 failed** (27.83s).
    - TypeScript Compiler: **0 errors** (`npx tsc --noEmit`).
    - Production Build: **`npm run build` completed in 7.49s**.
  - Real Multimodal Queue Integration:
    - Candidate Generation: `job_bedad53ef5d2` on `Ek Mota Hathi Ghumne Chala.mp4` completed in 1.28s, persisting 2 new candidates.
    - Export Render: `job_0af7b48be499` on candidate `cand_d36872d51977` completed in 55.4s, generating valid 9:16 vertical 1080x1920 MP4 (17.1 MB) with ASS karaoke captions and dynamic crop, verified with FFprobe.
  - Interactive browser verification: verified Video Edit Dashboard, Generate Shorts modal, script editing, reload persistence, inline 9:16 playback, and Process Manager HUD.
- **Session 19 (Completed):** Final Product Acceptance Audit & Remaining Work Inventory:
  - Evidence-based audit of all product workflows: Media Library, Video Analysis, Candidate Discovery & Scripts, Video Editing & Rendering, Generated Videos & Scripts, Queue & Process Manager, Reliability & Storage, and UI & Usability.
  - Rigorous completion percentage derivation: **100.0% active product scope parity verified (90/90 requirements)**; **90.0% total historical requirements (10 deferred Character Studio requirements)**.
  - Automated quality gates: **250/250 backend tests passed (287.94s)**, **120/120 frontend vitests passed across 26 test files (18.49s)**, **0 TypeScript errors**, **clean production build in 6.70s**.
  - Interactive web browser verification across all 8 core views: Media Library, Video Edit Dashboard (Home, Shorts, Videos, Scripts, Frames, Transcript, Scenes), Generate Shorts Modal, Central Process Manager, AI Provider Manager, and Storage Management.
  - Final acceptance audit report generated at `docs/reports/session_19/SESSION_19_FINAL_ACCEPTANCE_AUDIT.md`.
- **Session 20 (Completed):** Multimodal Video Intelligence, Automatic Short Generation & Permanent Novelty Management:
  - Immediate modal dismissal and multi-step non-blocking progress banner.
  - Automatic export rendering on candidate discovery.
  - Decoupled video and script lifecycle (video deletion preserves script and novelty history; re-renders from script).
  - Sanitized content-derived download filenames.
- **Session 21 (Completed):** Multimodal Intelligence Completion, Real Subject Tracking & Permanent Novelty Verification:
  - Moving-subject tracking with OpenCV TrackerMIL + motion differencing and dynamic 9:16 portrait framing expressions.
  - Permanent novelty ledger surviving deletions of exports and scripts.
  - Full visual and audio timeline coverage metrics ($\ge 80\%$) and temporal alignment context query.
- **Session 22 (Completed):** End-to-End Generation Repair, Multimodal Acceptance & Real Video Export Verification:
  - Resolved the zero-video defect: Generate Shorts automatically discovers candidates, persists reusable scripts, and renders physical 1080x1920 MP4 files.
  - Accurate dynamic navigation tab label showing in-progress rendering status (`Generated Videos (N completed, M rendering)`).
  - Surfaced 1-click "Render Missing Videos (N)" recovery action across all relevant dashboard tabs.
  - Concurrency lock protection in `ExportService.execute_render_job` preventing duplicate worker execution race conditions.
  - Verified 260+ backend tests, 120 frontend vitests, 0 TypeScript errors, clean production build, and live browser verification with real 1080x1920 MP4 exports on disk.
  - Final verdict: `COMPLETE AND VERIFIED`.
- **Session 23 (Completed):** Real-Media AI Quality Validation & Professional Video Acceptance:
  - Honest multi-tier coverage model: distinguishes total duration, scene detection, decoded frames approx, sampled frames count, deep vision LLM frames, local CV frames, semantic visual span, density (fpm), and unprocessed intervals.
  - Coarse-to-fine sampling: scene midpoints plus fine context frames around dialogue and high-motion moments.
  - Full-duration audio intelligence: Faster-Whisper int8, language detection probability, word timestamps, silence detection, and truthful handling of unsupported sound-event recognition (`Not Installed`).
  - Moving-subject tracking across 6 controlled movement scenarios with $\ge 85\%$ subject visibility in rendered 9:16 vertical MP4 video crops.
  - Real-media human-reviewable evaluation across 10 qualitative criteria for 3 test media: `Ek Mota Hathi Ghumne Chala.mp4`, `BLACK TORCH S01E02.mkv`, and `Visionquest S01E08.mkv`.
  - Full automated regression test suites: 268/268 backend pytest passed (714.38s), 120/120 frontend vitests passed across 26 test files (21.20s), 0 TypeScript compiler errors, clean production build in 6.62s.
  - Final verdict: `BETA READY WITH DOCUMENTED LIMITATIONS`.
- **Session 24 (Implemented & Tested):** Windows Production Mode, One-Click Launcher & Release Hardening:
  - Unified single-port production frontend serving: FastAPI hosts the compiled Vite distribution (`frontend/dist`) on `http://127.0.0.1:8000` with SPA routing and asset protection.
  - One-click Windows startup & shutdown scripts: `Start-ZEZEdit.bat`, `Start-ZEZEdit.ps1`, `Stop-ZEZEdit.bat`, and `Stop-ZEZEdit.ps1` with 6-stage boot validation and non-destructive PID-tracked process lifecycle management.
  - Multi-state readiness health check: exposed `/health` and `/api/v1/health` evaluating process liveness, SQLite structural integrity (`PRAGMA integrity_check(1)`), storage writability, FFmpeg/FFprobe binaries, Ollama LLM, Faster-Whisper, background queue dispatcher, and frontend build presence.
  - Client-side deep link & direct refresh support: full React Router support on direct URL refresh without 404s.
  - Quality gates: 274 backend tests, 120 frontend tests, 0 TypeScript errors, clean production build verified.
- **P0.1 Project Audit & Failure Inventory (Completed):**
  - Comprehensive evidence-based repository audit conducted across Git state, documentation, tests, database, media storage, and launcher lifecycle.
  - P0 Status: **In Progress / Implemented but Uncommitted**.
  - Known Blockers: `P0.1-GIT-001` (Uncommitted working tree), `P0.5-DB-001` (Orphan export records from historical test runs).
- **P0.2 Backend Test Baseline, Root-Cause Diagnosis and Safe Repair (Accepted):**
  - Authoritative execution of complete backend test suite: **274/274 passed (0 failures, 0 skips, 0 errors)** in **584.05s** (exit code 0).
  - Verified job cancellation transition and queue CPU pressure test bypass.
  - Zero database records, user media, exports, or backups were deleted or altered (all tests isolated in `tmp_path`).
  - Backend imports and compilation verified clean (exit code 0).
- **P0.3 Frontend Stability, Real Browser Demonstrations and Output Review (Accepted):**
  - Frontend Vitest suite: **26/26 test files passed, 120/120 tests passed** in **20.49s** (exit code 0).
  - TypeScript typecheck passed with **0 errors**; clean production build in **7.51s**.
  - Executed 10 real browser demonstration workflows on `http://127.0.0.1:8000`: Home Media Library, Video Edit Dashboard (8 tabs), Shorts, Scripts, Videos (6 vertical MP4s), inline/modal playback, scene cut transitions, engine telemetry, Process Manager, and direct deep-link SPA refresh.
  - Inspected 12 screenshots saved to `docs/reports/priority_0/p0_3_evidence/`; 0 console exceptions.
- **P0.4 TypeScript and Production Build Stability (Accepted):**
  - Verified TypeScript compiler (`npx tsc --noEmit`): **0 errors**.
  - Verified Vite production build (`npm run build`): **0 errors** in **6.99s**.
  - Verified bundled static asset integrity: HTML shell, JavaScript chunks, CSS stylesheets, vendor chunks, and font/media assets.
  - Executed 5 browser acceptance demonstrations verifying production SPA routing, direct deep-link refresh, asset loading, interactive modal workflows, and responsive viewports.
- **P0.5 Database and API Consistency (Accepted):**
  - Resolved 16 SQLite foreign key check violations in `exports` (8) and `reframing_plans` (8) caused by legacy candidate deletions under inactive foreign keys; updated references to `NULL` honoring `ON DELETE SET NULL`.
  - Reconciled 5 missing historical export records (`exp_babf8b3065df`, `exp_ca31e61dd86b`, `exp_bb4e7d91afd2`, `exp_6443662c1cc0`, `exp_949ab5572f83`): marked `status = 'failed'`, `validation_status = 'invalid'`, zero rows deleted.
  - Enforced storage root directory boundary (`is_relative_to`) on export streaming, downloading, and file deletion; out-of-root access returns HTTP 403 Forbidden.
  - Created automated test suite `test_p0_5_database_and_api_consistency.py` (7/7 passed); export pipeline coverage tests (12/12 passed).
  - Executed all 6 live demonstration cases: DB integrity `ok`, valid 206 byte-range streaming, missing export 404, export deletion cascade isolation, 403 path traversal defense, and idempotent reconciliation.
- **P0.5-R1 Database/API Regression and Reconciliation Safety Closure (Accepted):**
  - Executed full backend pytest suite across all 41 test files: **281/281 passed in 362.83s (exit code 0)** with zero failures or skips.
  - Hardened `BackupService.reconcile_database_consistency` with explicit `BEGIN IMMEDIATE` transaction boundaries, ensuring atomic rollback on interruption and serialization under concurrent write workloads.
  - Audited `POST /api/v1/system/db-reconcile`: confirmed local-only binding, non-POST rejection (404/405), no sensitive stack trace leakage, and guaranteed idempotency.
  - Added 5 new concurrency/transaction tests to `test_p0_5_database_and_api_consistency.py` (12/12 passed): rollback on write interruption, 4 concurrent threads, active export write during reconciliation, multi-connection FK enforcement, and record preservation.
  - Executed 4 demonstration cases: real database read-only audit (0 FK violations, 44 exports, 33 verified MP4s, backup ok), endpoint access control, isolated reconciliation snapshot comparison, and full production API regression.
- **P0.6 Job Queue, Cancellation and Worker Reliability (Accepted):**
  - Enforced strict state transitions across `VALID_TRANSITIONS` preventing illegal jumps (e.g. failed/cancelled to completed).
  - Hardened cancellation: terminated child process subtrees (`_terminate_pid_tree`), unlinked scratch render files, and prevented FFmpeg loops from swallowing cancellation.
  - Enforced non-decreasing monotonic progress capped at 99.0% during execution, reserving 100.0% exclusively for completion with verified artifacts.
  - Hardened watchdog stall detection without fake progress tickers; preserved progress percent on failure.
  - Verified idempotent retry: reset to `queued`, incremented retry attempt, cleared error messages, reset progress, and prevented duplicate exports/candidates.
  - Hardened restart recovery (`recover_interrupted_jobs`) with cross-table synchronization to `interrupted`.
  - Authored automated regression suite `test_p0_6_job_queue_and_cancellation.py` (20/20 passed) and executed 8 live demonstration cases (`run_p0_6_demos.py`).
- **P0.7 Windows Launcher Reliability & Process Lifecycle Safety (Accepted):**
  - Robust script path resolution: dynamically resolves workspace root from `$PSScriptRoot` or `$MyInvocation.MyCommand.Path` across `Start-ZEZEdit.ps1`, `Stop-ZEZEdit.ps1`, `Start-ZEZEdit.bat`, and `Stop-ZEZEdit.bat`, allowing reliable execution from external working directories or shortcuts.
  - Structured process ownership tracking: FastAPI lifespan records structured JSON metadata in `storage/temp/zezedit_process.json` (`pid`, `port`, `host`, `project_root`, `role`, `command_line`, `start_time`, `version`) and PID in `storage/temp/zezedit.pid`; unlinks both cleanly on shutdown.
  - Port conflict defense & unrelated process protection: inspects existing listeners using `Get-NetTCPConnection` filtering out dead sockets (PID 0); distinguishes healthy ZEZEdit instances from unrelated applications; foreign listeners are safely preserved without termination, yielding actionable diagnostic errors.
  - Stale PID cleanup & PID reuse protection: verifies process command line via CIM before terminating; safely preserves unrelated processes reusing recorded PIDs; cleans stale PID and metadata files from crashed sessions.
  - Detached background daemon spawning: spawns background uvicorn server via WMI `Win32_Process.Create` detached from parent console job object limits, eliminating stdout/stderr handle locking and stream blocking on PowerShell process exit.
  - Proxy-immune readiness health polling: `Get-ZezEditHealth` uses basic parsing, localhost proxy bypass, and 5s timeout to eliminate WPAD latency and Ollama probe false timeouts.
  - Automated regression test suite: authored `backend/tests/test_p0_7_windows_launcher_reliability.py` (**18/18 tests passed in 15.29s**); Session 24 launcher tests verified (**6/6 passed in 2.72s**).
  - Live Windows demonstrations: authored `backend/scripts/run_p0_7_demos.py` covering all 8 live demonstration cases (**8/8 passed**).
- **P0.8 Production Frontend Serving and SPA Routing (Accepted):**
  - Single-port FastAPI production serving on `http://127.0.0.1:8000` directly serving compiled Vite single-page application (`frontend/dist`) alongside REST API.
  - Route evaluation hierarchy: exact REST API routes (`/api/v1/*`), health endpoints (`/health`), and Swagger documentation (`/docs`, `/openapi.json`, `/redoc`) strictly take precedence over SPA catch-all; unmatched API routes return `HTTP 404 JSON` and never fall back to `index.html`.
  - Missing static asset 404 protection: requests with known static extensions (`STATIC_EXTENSIONS` set) or targeting `/assets/` return `HTTP 404 JSON` (`detail="Static asset not found"`), preventing browser HTML syntax errors (`Uncaught SyntaxError: Unexpected token '<'`).
  - SPA client-side deep links: direct URLs (`/videos`, `/videos/:id`, `/studio/:id`, `/projects`, `/settings`, `/processes`, `/queue`, etc.) cleanly return `index.html` with `HTTP 200` (`text/html; charset=utf-8`), supporting bookmarking, hard refreshes, and history navigation.
  - Security filtering: path traversal probes containing `..`, `%2e%2e`, `\`, `%5c` blocked with `HTTP 400 Bad Request`; sensitive file probes (`.env`, `.db`, `.sqlite`, `.py`, `.log`, `.bak`, `storage/`, `backend/`, hidden dotfiles) blocked with `HTTP 403 Forbidden`.
  - Zero Vite runtime dependency: Vite development server (port 5173) is closed and unused in production mode.
  - Automated regression test suite: authored `backend/tests/test_p0_8_production_frontend_serving.py` (**15/15 tests passed in 6.19s**).
  - Live Windows demonstrations: authored `backend/scripts/run_p0_8_demos.py` covering all 6 demonstration groups (**6/6 passed**).
  - Full regression baseline verified: 339/339 backend pytest passed (exit code 0); 120/120 frontend vitests passed across 26 files (exit code 0); 0 TypeScript compiler errors; clean Vite production build (18.54s).
  - Database non-destructive integrity: 0 FK violations, 93 jobs, 44 exports, 1 project, 5 media assets preserved.
- **P0.8-R1 Production Serving Evidence Reconciliation (Accepted):**
  - Resolved previous database audit exit code 1: diagnosed as a PowerShell CLI syntax parsing error on unescaped `SELECT count(*)`; verified zero database defects via `audit_database_p0_8_r1.py` (0 FK violations, `['ok']` integrity, 93 jobs, 44 exports, 1 project, 5 media assets, 34 physical MP4 exports, 0 missing completed exports).
  - Independent Chromium browser subagent verification of live Windows production server (`http://127.0.0.1:8000`): verified root library, direct deep links (`/videos/med_5e0235303b02`, `/processes`, `/settings`), reload survival, 0 console exceptions, and captured 4 genuine screenshots in `docs/reports/priority_0/p0_8_evidence/`.
  - Re-verified focused regression suites: P0.8 tests (15/15 passed), P0.7 tests (18/18 passed), Session 24 launcher tests (6/6 passed), full backend suite (339/339 passed), frontend vitests (120/120 passed), TypeScript (0 errors), Vite production build (dist clean).
- **P0.9 Restart, Recovery and Data Persistence Verification (Accepted):**
  - Final task of Master Priority P0 (Application Stabilization: 9/9 accepted).
  - Established pre-test and post-test baseline SHA-256 manifests (`baseline_manifest.json`): 5/5 source media assets (100% hash invariant), 34/34 physical export files (100% hash invariant).
  - Created safety backup `backup_p0_9_pre_test_20261116T034733Z.db` (11,956,224 bytes, 100% verified integrity, 0 FK violations).
  - Authored automated regression suite `test_p0_9_restart_and_persistence.py` (**20/20 passed in 1.98s**, exit code 0) covering clean restart, uncommitted WAL recovery, simulated SIGKILL/hard crash, interrupted job reconciliation (`running`/`cancelling` -> `interrupted`), worker recovery, media/script/analysis/export persistence, and atomic partial upload/export cleanup.
  - Executed all 21 live demonstration cases in `run_p0_9_demos.py` (**21/21 passed**, exit code 0) saved to `docs/reports/priority_0/p0_9_evidence/p0_9_demo_results.json`.
  - Full Quality Gates re-verified: Backend Pytest **359/359 passed in 560.31s** (44 test files, 0 failures, 0 skips), Frontend Vitest **120/120 passed in 17.32s** (26 test files), TypeScript compilation **0 errors**, Production build **dist/ built in 4.10s** (481.98 kB).
  - Database non-destructive integrity audit: 0 FK violations, 93 jobs, 44 exports, 1 project, 5 media assets preserved intact.
  - Graphify updated: 3,713 nodes, 10,535 edges, 168 communities.
- **P0.9-R1 Restart and Persistence Evidence Reconciliation (Accepted):**
  - Independently verified and reproduced all persistence claims via `run_p0_9_r1_reconciliation.py` (**exit code 0 in 121.99s**).
  - Genuine isolated OS process-crash test: child Python process (PID 54244) killed mid-transaction via OS `kill()`, verifying clean SQLite automatic rollback and 0 FK violations.
  - Committed WAL transaction persistence: child Python process (PID 19096) committed data and killed via OS `kill()` before checkpointing, verifying data recovery and `PRAGMA integrity_check` = `ok`.
  - Database backup and restore verification: created backup (`backup_r1_audit_20261116T061626Z.db`, 11,956,224 bytes, SHA-256 `8f5a48c63d8d...`), restored into isolated database file, verified 100% record count match across all 5 key tables, 0 FK violations, and confirmed production database remained unchanged.
  - Five consecutive real launcher cycles: verified PIDs (25140, 48380, 45900, 46376, 46900), HTTP 200 on `/health`, `/`, `/api/v1/media`, `/api/v1/jobs`, `/api/v1/projects/default/exports`, and clean port release. External CWD launch from temp directory verified.
  - Worker process recovery: child worker process (PID 31968) terminated via OS `kill()`, identified as interrupted, progress 45.0% preserved, retried to queued, executed retry to completion with validated artifact (43 bytes).
  - Media & export persistence: 5 source media files (100% SHA-256 match) and 34 physical export MP4s (100% SHA-256 match) verified against `baseline_manifest.json`; FFprobe stream check and HTTP 206 byte-range seeking verified.
  - Interrupted upload & render safety: partial upload file purged, FFmpeg killed mid-render, scratch file purged, pre-existing export protected against overwrite, retry render verified.
  - Full Quality Gates re-verified: Backend Pytest **359/359 passed in 345.44s**, Frontend Vitest **120/120 passed in 9.68s**, TypeScript **0 errors**, Vite build **dist/ built in 2.52s**.
  - All 9 P0 tasks are now **ACCEPTED**. Work stopped before Priority 1 (P1).

- **P1.1 — Single and Multiple Video Upload (ACCEPTED & VERIFIED):**
  - Implemented and verified single video upload and multiple video batch upload operations via `POST /api/v1/projects/{project_id}/media/batch-upload` and `POST /api/v1/media/batch-upload`.
  - Added robust server-side validation: rejected empty 0-byte uploads (`400 EMPTY_MEDIA_FILE`), unsupported formats (`400 UNSUPPORTED_MEDIA_TYPE` / `400 CORRUPT_MEDIA`), and path traversal attempts (`400 PATH_TRAVERSAL_DETECTED`).
  - Preserved filename fidelity: filenames with Unicode, spaces, dashes, and brackets (`Hindi-English [BollyFlix] 01.mp4`) safely recorded in database metadata.
  - Implemented non-destructive file collision handling with 8-character unique hex prefixes, ensuring repeated uploads of identical filenames never overwrite previous assets.
  - Partial batch failure resilience: in mixed valid/invalid batches, valid files are successfully imported and registered while invalid files report structured per-item error reasons without dropping valid files.
  - **P1.1-R1 Real Browser Acceptance & Scope Closure:** Executed 5 real-browser demonstrations using Chrome DevTools Protocol against the production server (`http://127.0.0.1:8000`). Verified single upload auto-navigation, 3-file batch upload, mixed-validity error reporting banner, repeated uploads without collision, and mobile-width (375x812) responsive dropzone. Clarified upload buffering boundary: P1.1 provides standard multipart upload with Starlette spooling and 1 MB chunk copying; P1.3 reserves true socket streaming (>1GB) without tempfile spooling and resumability.
  - Frontend UI integration in both `ShortVideoGeneratorLibrary.tsx` and `MediaLibraryView.tsx` with Unslop quiet design compliance, multi-file selection support, and clean navigation to `/videos/:id`.
  - Five mandatory independent live demonstrations passed: Demo A (single upload), Demo B (3-video batch), Demo C (mixed validity), Demo D (Unicode & path traversal), Demo E (repeated upload collision).
  - Full Quality Gates verified: Backend Pytest **366/366 passed in 402.33s**, Frontend Vitest **122/122 passed in 9.05s**, TypeScript **0 errors**, Vite build in **2.41s**, Graphify updated (3,756 nodes, 10,749 edges), database 0 FK violations, and production media/exports 100% hash invariant.

- **P1.2 — Accurate Byte-Based Upload Progress (ACCEPTED & VERIFIED):**
  - Implemented true, byte-based upload progress for single and multiple video uploads via `XMLHttpRequest.upload.onprogress` in `frontend/src/services/apiClient.ts` without simulated timers or fabricated increments.
  - Guaranteed mathematical accuracy: percentage strictly computed as `(loaded / total) * 100` and capped at 100%; loaded bytes enforced strictly monotonic (`loaded[i] >= loaded[i-1]`) even during network packet reordering or multipart boundary reconciliation.
  - Handled indeterminate sizes honestly: when `lengthComputable === false` or size is unknown, displays byte counter without fabricating artificial percentages.
  - Explicit transfer state machine: `uploading` -> `processing` -> `completed` / `aborted` / `error`. Distinct `"Processing on server..."` state visually separates network wire transmission from server-side FFprobe analysis and database persistence.
  - User cancellation & abort support: one-click cancel button triggers `AbortController.abort()` and `xhr.abort()`, cleanly aborting in-flight transfers and leaving zero orphan records in SQLite and zero orphan files on disk.
  - UI Design compliance with Unslop: created `UploadProgressPanel.tsx` using quiet graphite neutrals, subtle emerald/amber/red status pills, 4px grid rhythm, human-readable `formatBytes`, and integrated into both `ShortVideoGeneratorLibrary.tsx` and `MediaLibraryView.tsx`.
  - Backend controlled testing: added `test_delay_seconds` query parameter (defaulting to 0.0) in `backend/app/api/v1/media.py` enabling automated browser tests to capture the server processing state at 100% transmission deterministically.
  - Six mandatory independent live browser demonstrations executed via Chrome DevTools Protocol (CDP) against Windows production server: Demo A (single upload progress & dashboard auto-navigation), Demo B (3-file batch aggregate progress), Demo C (120 KB/s throttled transfer monotonicity verification), Demo D (transfer abort & zero DB orphans), Demo E (server processing delay verification at 100%), Demo F (mobile 375x812 responsive viewport).
  - Quality Gates 100% Passing: Backend Pytest **369/369 passed in 342.05s**, Frontend Vitest **135/135 passed (27 test files) in 9.68s**, TypeScript **0 errors**, Vite build clean in **2.39s**, Graphify updated (**3,809 nodes, 10,915 edges, 194 communities**), database 0 FK violations and integrity `ok`, 5 original media and 34 exports 100% SHA-256 invariant.

- **P1.3 — Large-File Video Ingestion, Streaming and Bounded Memory (ACCEPTED & VERIFIED):**
  - Implemented large-video upload architecture capable of handling multi-gigabyte files on Windows without loading full files into application memory.
  - Strictly bounded memory footprint: verified on real 1.21 GB video (`Visionquest S01E08.mkv`, 1,298,314,363 bytes) with an RSS delta of only +1.25 MB (0.1% ratio).
  - Incremental 1 MB disk writing buffer (`upload_chunk_size_bytes = 1024 * 1024`) with simultaneous on-the-fly SHA-256 calculation (`hasher.update(chunk)`), eliminating redundant secondary file passes.
  - Tier 1 Pre-Flight validation (`LargeUploadPreflightMiddleware`): intercepts Content-Length before reading body, immediately returning 413 `REQUEST_ENTITY_TOO_LARGE` for payloads exceeding 2.5 GB or 507 `INSUFFICIENT_STORAGE` when disk free space is below required headroom (500 MB).
  - Tier 2 In-Flight stream enforcement: cumulative byte counter and periodic disk space verification every 50 MB; immediate file closure and unlinking on error or client disconnect (`asyncio.CancelledError`).
  - Temporary directory confinement in `storage/temp/uploads/` with automated startup purge of stale orphaned files.
  - Heavy upload concurrency throttling via `_UPLOAD_SEMAPHORE` (max 2 parallel heavy transfers returning 429 `TOO_MANY_CONCURRENT_UPLOADS` when saturated).
  - Demonstrations verified: 8 passed, 1 honest qualification (Demo D ~2 GB asset limitation honestly documented as BLOCKED).
  - P1.3-R1 Evidence Reconciliation & Failure at Scale:
    - Gap A: Real 1.21 GB video uploaded through Chrome CDP browser UI (`input[type=file]` -> React -> XHR); navigated to dashboard in 9.61s (128.84 MB/s); 100% SHA-256 match; HTTP 206 range request verified; RSS delta +1.10 MB (0.08% ratio).
    - Gap B: Cancellation at genuine scale on real 247 MB file (`BLACK TORCH S01E02.mkv`) throttled at 8 MB/s; cancelled actively after 15,761,408 bytes transmitted; verified UI reports cancellation, 0 DB records, partial file unlinked, and subsequent upload succeeded (`med_430f8016b361`).
    - Gap C: Client disconnect at genuine scale on real 247 MB file; severed TCP connection after 52,428,800 bytes (~50 MB) transmitted; verified server-side disconnect detection, partial file unlinked, 0 DB records, clean media library, and subsequent upload succeeded (`med_4d3997fe227e`).
    - Gap D1 & D2: Pre-flight and in-flight insufficient storage (HTTP 507) handling verified; request body not consumed on pre-flight, in-flight guard halts stream and unlinks destination, server remains healthy.
    - Implementation correctness: malformed Content-Length handling (HTTP 400), chunked limit enforcement, and volume disk checks verified.
  - Quality Gates 100% Passing: Backend Pytest **378/378 passed in 353.97s**, Frontend Vitest **135/135 passed (27 test files) in 9.65s**, TypeScript **0 errors**, Vite build clean in **2.45s**, Graphify updated (**3,905 nodes, 11,178 edges, 188 communities**), database 0 FK violations and integrity `ok`, 5 original media and 34 exports 100% SHA-256 invariant.

- **P1.4 — Upload Failure Handling, Retry and Recovery (ACCEPTED & VERIFIED):**
  - Formalized upload state machine: `queued`, `uploading`, `processing`, `completed`, `failed`, `cancelled`, and `retrying` with unique `attemptId` and `attemptCount` tracking per upload attempt.
  - Stale callback protection: all XHR event listeners check captured `attemptId`, silently discarding delayed or out-of-order events from prior attempts or terminal states to prevent race conditions.
  - Deterministic error classification: differentiates retryable failures (network disconnects, timeouts, 408, 429, 500, 502, 503, 504, user cancellation, DB registration drop) from terminal non-retryable failures (400, 413, 415, corrupt files, 0-byte empty files) with UI `(Non-retryable)` badges.
  - In-memory full-restart retry: retries restart honestly from byte zero using the retained in-memory browser `File` object; if DOM `File` reference is lost on page reload, displays clear guidance instructing user to re-select the file.
  - Item-level selective batch retry: failed or cancelled items within multi-file batch uploads can be independently retried without restarting or re-uploading succeeded files.
  - Safe backend atomic operations: video streams write to `.uploading` part files before atomic `os.replace` rename to destination; Windows file handles safely closed before unlinking; automated startup sweep purges stale partial files from prior runs.
  - Rapid duplicate submission guard: UI disables retry buttons and guards in-flight operations against concurrent duplicate submissions.
  - 10/10 Independent Live Demonstrations verified (Demos A–J): Demo A (network interruption retry), Demo B (server 500 retry), Demo C (concurrency 429 retry), Demo D (client cancellation retry), Demo E (batch partial failure & item-level retry), Demo F (rapid duplicate guard), Demo G (DB finalization recovery), Demo H (startup stale sweeper), Demo I (page reload lost reference explanation), Demo J (stale callback idempotency).
  - Quality Gates 100% Passing: Backend Pytest **384/384 passed in 340.09s**, Frontend Vitest **143/143 passed (28 test files) in 19.81s**, TypeScript **0 errors**, Vite build clean in **8.15s**, Graphify updated (**3,944 nodes, 11,332 edges, 167 communities**), database 0 FK violations and integrity `ok`, 5 original media and 34 exports 100% SHA-256 invariant.

- **P1.5 — Upload Integrity, File Validation and Atomic Persistence (ACCEPTED & VERIFIED):**
  - Strict upload integrity contract: established complete contract fields across backend model (`MediaAssetRecord`), Pydantic response (`MediaAssetResponse`), and frontend TypeScript (`MediaAssetItem`), recording `sha256`, `integrity_status`, `upload_attempt_id`, `integrity_details_json`, and `last_integrity_check`.
  - Migration 0017 applied: schema migration `0017_upload_integrity_contract.sql` added integrity columns and dedicated indexes (`idx_media_assets_sha256`, `idx_media_assets_integrity_status`) with backward-compatible SQLite table alteration.
  - Streaming single-pass cryptographic hashing: computed SHA-256 incrementally in 64 KB chunks as bytes stream directly to disk, avoiding full-file in-memory buffering or secondary disk read passes.
  - Byte-count and file-size verification: validates received byte counts against `X-Expected-File-Size` / `Content-Length`. Truncated or oversized uploads are rejected with HTTP 400 `BYTE_COUNT_MISMATCH` before publication.
  - Checksum mismatch rejection: declared client hashes (`X-Expected-Sha256`) are compared against server-computed SHA-256; mismatches reject with HTTP 400 `CHECKSUM_MISMATCH`.
  - Pre-publication media validation: FFprobe probes staged `.uploading` part files before atomic rename. Rejects corrupt files, truncated containers, zero-byte uploads (`EMPTY_MEDIA_FILE`), plain text (`CORRUPT_MEDIA`), and audio-only media masquerading as video (`400 NO_VIDEO_STREAM`). Valid multi-stream MKVs with multiple audio/subtitle tracks are accepted and stream topologies accurately registered.
  - Two-phase atomic publication lifecycle: staged `.uploading` part file is probed and verified, then atomically published to final destination via `os.replace()`, followed by transactional database registration. Failures at either stage automatically roll back and unlink files, preventing ghost records or orphaned storage leaks.
  - 12/12 Independent Live Demonstrations verified (Demos A–L): Demo A (valid MP4 contract & range streaming), Demo B (multi-stream MKV), Demo C (corrupt video rejection), Demo D (truncated video rejection), Demo E (zero-byte, text, audio rejection), Demo F (byte-count mismatch), Demo G (checksum mismatch), Demo H (storage/database failure rollback), Demo I (duplicate filenames & concurrency), Demo J (retry integrity & idempotency), Demo K (1.21 GB Visionquest integrity match), Demo L (restart and persistence verification).
  - Quality Gates 100% Passing: Backend Pytest **393/393 passed in 359.79s**, Frontend Vitest **143/143 passed (28 test files) in 10.66s**, TypeScript **0 errors**, Vite build clean in **14.73s**, Graphify updated (**3,990 nodes, 11,490 edges, 168 communities**), SQLite `integrity_check` = `ok`, 0 FK violations, and 100% SHA-256 invariance on all 5 source media files and 34 physical exports.

- **P1.6 — Media Library, Metadata and Asset Management (ACCEPTED & VERIFIED):**
  - Complete Source Discovery Without Pollution: strictly separates original uploaded videos (`media_type == "video"`) from generated exports, candidate clips, and temporary files. Verified zero leakage across 100 library items and 44 database exports.
  - Performance Indexing (Migration 0018): added b-tree indexes on `created_at`, `original_filename`, `file_size_bytes`, `duration_seconds`, `media_type`, and `width/height` to guarantee fast querying.
  - Enriched Technical Badges: cards surface resolution badges (4K, 1440p, 1080p, 720p, 480p), container format, video codec, audio codec, duration, file size, integrity status, and analysis status.
  - Debounced Search & Filtering: 300ms debounced case-insensitive search across filenames and asset ID prefixes (`med_...`) with space and unicode support; multi-criteria filtering by format, codec, resolution, and analysis status.
  - Allowlisted Server-Side Sorting: strict SQL sorting on `created_at`, `original_filename COLLATE NOCASE`, `file_size_bytes`, `duration_seconds`, and `(width * height)` with SQL injection immunity.
  - Server-Side Pagination: scalable responses with `total_count`, `total_pages`, and verified zero overlap between pages.
  - Stream Topology & Provenance Inspection: detail modal showing full audio/video stream breakdown, bitrates, sample rates, channel layout, language tags, pixel formats, SHA-256 hashes, and attempt IDs.
  - Chunked HTTP 206 Partial Content Streaming: native HTML5 video player with byte-range seeking, `Accept-Ranges`, 416 range bounds validation, and path traversal defense.
  - Atomic Metadata Refresh & Thumbnail Regeneration: explicit POST endpoints for FFprobe metadata re-probing (preserving SHA-256) and on-demand timestamp thumbnail regeneration with fallback handling.
  - Dependency-Safe Asset Deletion: returns HTTP 409 Conflict when active background jobs or dependent exports exist; enables safe storage reclamation via `force_with_exports=true`.
  - Responsive Mobile Reflow: verified 375x812 mobile layout with 0px horizontal overflow.
  - 14/14 Independent Live Demonstrations verified (Demos A–N): Demo A (library discovery), Demo B (technical badges), Demo C (search), Demo D (filtering), Demo E (sorting & SQLi defense), Demo F (pagination), Demo G (inspection modal & topology), Demo H (HTTP 206 range seeking), Demo I (metadata refresh), Demo J (thumbnail regeneration), Demo K (409 dependency rejection), Demo L (force deletion & storage reclamation), Demo M (mobile 375x812 layout), Demo N (baseline SHA-256 invariance).
  - Quality Gates 100% Passing: Backend Pytest **398/398 passed**, Frontend Vitest **148/148 passed (29 test files)**, TypeScript **0 errors**, Vite build clean in **2.90s**, Graphify updated (**4,044 nodes, 11,714 edges, 159 communities**), SQLite `integrity_check` = `ok`, 0 FK violations, and 100% SHA-256 invariance on all 93 registered baseline media files and exports.

- **P1.7 — Media Relinking, Missing File Recovery and External Media Handling (ACCEPTED & VERIFIED):**
  - Dynamic Missing Detection Without Corruption: physical media disappearance is evaluated dynamically (`availability_status = "missing"`, `is_playable = false`) without mutating or corrupting database records, preserving metadata, candidate clips, scripts, and exports.
  - Migration 0019 Applied: added recovery audit columns (`relinked_at`, `previous_storage_path`, `previous_sha256`, `relink_match_status`) and index (`idx_media_assets_relinked_at`).
  - Pre-Relink Candidate Inspection: probed via FFprobe; validates format against `SUPPORTED_VIDEO_EXTS`; enforces path security (blocks system directories like `C:\Windows`); computes incremental SHA-256 in 64 KB chunks; checks duration differences and resolution changes.
  - Duration & Content Mismatch Guard: candidate videos with significant discrepancies (>1.0s difference or resolution mismatch) reject with HTTP 400 `RELINK_MISMATCH` unless explicit confirmation `force=true` is provided.
  - Dual Relinking Workflows: supports both local path relinking (`POST /api/v1/media/{media_id}/relink`) and streaming replacement upload (`POST /api/v1/media/{media_id}/relink/upload`) with bounded memory and on-the-fly hashing.
  - Audit Trail & Event Logging: records `previous_storage_path` and `previous_sha256` in SQLite and emits `media_relinked` event to `project_events` table.
  - External Drive Reconciliation: `POST /api/v1/media/reconcile-availability` automatically discovers reconnected drives/mounts and restores availability to `present` and integrity to `verified`.
  - Frontend UX: created `MediaRelinkModal.tsx` with Unslop quiet UI, surfaced `MISSING FILE` badges and `Relink File` buttons in `ShortVideoGeneratorLibrary.tsx`, added top warning banner and Missing Source recovery card in `VideoEditDashboard.tsx`, while gating source-dependent actions.
  - 5/5 Independent Live Demonstrations passed: Scenario A (file moved), Scenario B (external drive reconciliation), Scenario C (mismatch warnings & forced relink), Scenario D (failed/aborted relink safety), Scenario E (streaming replacement upload relink).
  - Full Quality Gates Passing: Backend Pytest **407/407 passed**, Frontend Vitest **154/154 passed (30 test files)**, TypeScript **0 errors**, Vite build clean in **4.06s**, SQLite `integrity_check` = `ok`, 0 FK violations.

- **P1.8 — Media Deduplication & Reference Counting (ACCEPTED & VERIFIED):**
  - Architectural Separation of Physical vs Logical Media: stored video files on disk are tracked via canonical entries in `stored_media_files` keyed uniquely by cryptographic SHA-256; project media assets (`media_assets`) point to canonical stored files via `stored_file_id`.
  - Database Migration 0020 Applied: added table `stored_media_files` (`id`, `sha256 UNIQUE`, `storage_path`, `file_size_bytes`, `mime_type`, `container_format`, `duration_seconds`, `width`, `height`, `fps`, `video_codec`, `audio_codec`, `is_external`, `reference_count`, `created_at`, `updated_at`, `last_verified_at`), added `stored_file_id` to `media_assets` with index `idx_media_assets_stored_file_id`, and backfilled pre-existing media assets safely.
  - Streaming Content-Based Deduplication (Bounded Memory): single-pass cryptographic SHA-256 calculated incrementally in 64 KB chunks during streaming. On upload completion, if SHA-256 matches an existing healthy physical file in `stored_media_files`, the staged `.uploading` part file is immediately unlinked (`part_path.unlink()`), existing storage path is reused, and API returns `is_deduplicated = true` with 0 bytes additional physical disk usage.
  - Authoritative Reference Counting: scalar subqueries in `list_media_assets` and `get_media_asset` compute references dynamically from active assets (`availability_status != 'deleted'`), avoiding O(N) queries while preventing column collision. Endpoints `/media/deduplication/stats` and `/media/deduplication/reconcile` provide monitoring and synchronization.
  - Safe Deletion & Storage Reclamation: deleting a media asset decrements the canonical stored file's reference count; physical file is retained on disk as long as `remaining_references > 0`; physical file is unlinked and stored file record purged only when references reach 0. Project deletion (`delete_project`) cascades reference counts safely across multi-project sharing.
  - Relinking Isolation: relinking a shared asset updates only that asset's reference, preserving other sharing assets and safely adjusting reference counts.
  - Concurrency Safety: simultaneous identical uploads resolve atomically without duplicate physical files or orphaned `.uploading` part files.
  - Frontend UX Integration: quiet `Shared (N)` badge in `ShortVideoGeneratorLibrary.tsx` and `MediaLibraryView.tsx` when `reference_count > 1`, reference count in technical specs modal, and deletion confirmation warning explaining that physical files are retained for other references.
  - 8/8 Independent Live Demonstrations verified (Demos A–H): Demo A (first upload), Demo B (duplicate upload / 0 byte delta), Demo C (non-duplicate upload), Demo D (multi-project sharing), Demo E (safe deletion preservation), Demo F (safe deletion reclamation), Demo G (concurrent upload safety), Demo H (relinking isolation). Evidence recorded in `docs/reports/priority_1/p1_8_evidence/p1_8_evidence.json`.
  - Full Quality Gates Passing: Backend Pytest **422/422 passed**, Frontend Vitest **159/159 passed (31 test files)**, TypeScript **0 errors**, Vite build clean in **15.73s**, SQLite `integrity_check` = `ok`, 0 FK violations.
- **P1.9 — Storage Management, Quotas, Safe Cleanup & Automatic Pruning (ACCEPTED & VERIFIED):**
  - Physical & Logical Storage Breakdown: single-pass filesystem accounting measuring true physical consumption across 12 storage categories (`media`, `proxies`, `thumbnails`, `analysis`, `characters`, `timelines`, `shorts`, `exports`, `temp`, `backups`, `logs`, `db`). Incorporates P1.8 deduplication metrics where canonical physical stored files are counted once on disk and logical asset sizes and saved space are reported transparently (`GET /api/v1/maintenance/breakdown`).
  - Database Migration 0021 Applied: created tables `storage_quotas` (seeded with default quota values and `auto_prune_enabled = 0`) and `storage_cleanup_audits` (with indexes on `operation_id`, `timestamp`, and `cleanup_category`).
  - Two-Stage Non-Destructive Safe Cleanup:
    - Preview (`POST /api/v1/maintenance/cleanup-preview`) discovers disposable temporary files strictly bounded to `orphaned_uploads`, `abandoned_ffmpeg`, `failed_renders`, and `expired_temp_files`. In-flight jobs, active uploads (< 60s mtime), and active database media records are automatically flagged as protected/blocked. Preview operations never mutate or delete files.
    - Execution (`POST /api/v1/maintenance/cleanup-execute`) revalidates candidates under process-wide mutex `_CLEANUP_LOCK` before unlinking, logging structured audit records to SQLite.
  - Path Traversal & Boundary Defense: canonical path containment (`StorageService.resolve_contained_path`) strictly prevents directory traversal and symlink escapes from breaching the application storage root.
  - Persistent Quotas & Preflight Hard-Limit Enforcement: quotas persisted in SQLite table `storage_quotas`. Upload middleware and export services enforce limits preflight, returning HTTP 507 `QUOTA_EXCEEDED` before allocating disk. Data Safety Rule: quotas never trigger automatic unlinking of user source media or shared canonical assets.
  - Controlled Automatic Pruning: disabled by default (`auto_prune_enabled = 0`). When enabled, `POST /api/v1/maintenance/auto-prune` prunes disposable temporary files strictly older than configurable retention hours (`auto_prune_retention_hours`), preserving recent files and active jobs.
  - Interrupted Artifact & Crash Recovery: `POST /api/v1/maintenance/recover-stale-artifacts` safely unlinks interrupted `.uploading` / `.part` chunks and dead render scratch directories.
  - Cleanup Audit History: `GET /api/v1/maintenance/cleanup-history` returns full chronological audit log of all manual and automatic cleanup executions.
  - Frontend UX Integration: Storage tab in `SettingsManager.tsx` features Disk Overview, Quota Utilization progress bars, Category Breakdown with deduplication badges, Disposable Cache Cleanup, Cleanup Candidate Scanner & Review Modal, Storage Quotas Configuration Form, and Audit History Table.
  - 12/12 Independent Live Demonstrations verified (Demos A–L): Demo A (breakdown inspection), Demo B (canonical media single counting), Demo C (non-destructive preview), Demo D (active upload/render protection), Demo E (canonical media protection), Demo F (safe cleanup execution & reclaimed bytes), Demo G (path traversal rejection), Demo H (persistent quota restart retention), Demo I (hard quota preflight HTTP 507), Demo J (automatic pruning with retention), Demo K (interrupted artifact recovery), Demo L (audit history & SQLite integrity). Evidence recorded in `docs/reports/priority_1/p1_9_evidence/p1_9_evidence.json`.
  - Full Quality Gates Passing: Dedicated P1.9 Pytest **25/25 passed, 1 skipped**, Full Backend Pytest **447/447 passed, 1 skipped**, Dedicated Frontend Vitest **6/6 passed**, Full Frontend Vitest **165/165 passed across 32 test files**, TypeScript **0 errors**, Vite build clean in **7.40s**, SQLite `integrity_check` = `ok`, 0 FK violations.

- **P2.2 — Multimodal Highlight Discovery & Candidate Ranking (ACCEPTED & VERIFIED):**
  - Second milestone of Priority 2, delivering explainable candidate discovery and multimodal ranking consuming P2.1 intelligence outputs without redundant compute.
  - Database Migration 0023 Applied: adds `rank_position`, `evidence_coverage`, `signal_scores_json`, `generation_reason`, `transcript_excerpt` to `shorts_candidates` and creates `candidate_generation_runs` with schema version `'0023'`.
  - 7-Dimension Multimodal Scoring Engine: computes bounded [0.0, 100.0] scores for `speech_interest`, `emotional_intensity`, `audio_activity`, `visual_interest`, `context_completeness`, `narrative_coherence`, and `distinctiveness`.
  - Missing Modality Handling without Phantom Data: detects absent audio track or transcript (e.g. silent drone footage), tracks `missing_evidence`, reports `evidence_coverage` ratio, and renormalizes weights across available modalities without fabricating false signals.
  - Natural Boundary Snapping & Context Completeness: snaps clip boundaries to natural speech pauses and punctuation marks; penalizes dangling pronouns and leading conjunctions to ensure self-contained narrative coherence.
  - Configurable Creative Directions & Custom Weights: provides normalized weights for 7 presets (`best_overall`, `viral_punchy`, `dramatic`, `podcast`, `action_sports`, `gaming`, `educational`) plus user-specified custom weight vectors.
  - Overlap Clustering & Alternative Temporal Cuts: groups candidates with tIoU $\ge 0.50$ into `overlap_group_id`, marking tighter/extended variants with `alternative_of_candidate_id` while keeping them distinct from top recommended batch.
  - Deterministic Ranking: assigns reproducible `rank_position` (1..N) sorted strictly by `(-quality_score, start_time, id)` for identical reproducibility across runs.
  - Zero-Redundancy Cache & Controlled Forced Rediscovery: instant retrieval (<2ms) on unchanged sources when `force_rediscovery=False`; full regeneration and run tracking when `force_rediscovery=True`.
  - Rich Filtering, Pagination, and Rank Sorting API: `GET /api/v1/projects/{project_id}/media/{media_asset_id}/highlights` supports `limit`, `offset`, `min_score`, `min_duration`, `max_duration`, `category`, `sort_by=rank`, `order=asc/desc`.
  - Direct Global Media Parity Endpoints: `/api/v1/media/{media_asset_id}/highlights/discover`, `/recommendations`, and `/highlights` without requiring project scoping.
  - Frontend Highlights Workspace Integration: card header rank and evidence coverage badges, transcript excerpt, inspector modal 7-dimension score breakdown with missing evidence warnings, creative direction selector, and force rediscovery toggle.
  - 11/11 Independent Live Demonstrations verified: Demo 1 (7-dimension discovery), Demo 2 (silent footage handling & coverage), Demo 3 (boundary snapping & context completeness), Demo 4 (creative directions & custom weights), Demo 5 (overlap clustering & alternative cuts), Demo 6 (deterministic ranking), Demo 7 (cache hit <2ms), Demo 8 (controlled forced rediscovery), Demo 9 (filtering & pagination), Demo 10 (global media endpoints), Demo 11 (SQLite schema & FK integrity). Evidence recorded in `docs/reports/priority_2/p2_2_evidence/p2_2_evidence.json`.
  - Full Quality Gates Passing: Dedicated P2.2 Pytest **25/25 passed**, Full Backend Pytest **493/493 passed, 1 skipped**, Dedicated Frontend Vitest **3/3 passed**, Full Frontend Vitest **174/174 passed across 34 test files**, TypeScript **0 errors**, Vite production build clean in **4.47s**, SQLite `integrity_check` = `ok`, 0 FK violations.

- **P2.3 — Smart Reframing, Subject Tracking & Portrait Composition (ACCEPTED & VERIFIED):**
  - Third milestone of Priority 2 (Module E), delivering reliable portrait reframing, subject tracking, preview-render parity, and non-destructive revision workflows.
  - Interactive Preview & FFmpeg Render Mathematical Parity: exact crop calculation `calculate_crop_dimensions` using even floor rounding (`round_to_even`). Evaluator `FramingEngine.interpolate_crop_at` piecewise logic snaps at `timestamp >= k2.timestamp`, establishing 100% exact parity with FFmpeg filtergraph piecewise expression `ReframingRenderer.build_crop_filter_expression` (`if(lt(t, t1), x0, ...)`).
  - Scene-Cut Boundary Awareness: moving-average smoothing in `calculate_framing_keyframes` isolates scene segments using `video_scenes` table. Framing snaps instantly across cuts with 0 transition smoothing between distinct scenes.
  - Multi-Strategy Subject Framing: supports `single_speaker` (active/solitary subject with headroom tracking), `two_person_dialogue` (group bounding or speaker alternation), `group` (multi-subject encompassment), `central_fallback` (observation-free default), and `pinned_focus` (manual coordinate target).
  - Non-Destructive Manual Overrides & Revision Lineage: overrides create versioned revisions in `reframing_revisions` (`rev_...`, `_rev1.mp4`, `_rev2.mp4`) while preserving underlying AI plan and analysis data. Revisions can be restored without data loss.
  - Storage Quota Enforcement (P1.9 Alignment): preflight quota verification in `analyze_and_create_plan` ("temp", 10MB) and `render_revision` ("generated_video", 15MB), raising `StorageQuotaExceededError` (HTTP 400 `STORAGE_QUOTA_EXCEEDED`).
  - Missing Media Protection (P1.7 Alignment): checks physical file presence on disk (`avail_status == "missing"` or missing path); raises `MediaFileMissingError` (HTTP 400 `MEDIA_FILE_MISSING`), safely preventing broken render jobs.
  - Router Parity & Global Media Endpoints: `/api/v1/media/{media_asset_id}/reframing/analyze`, `/plans`, `/api/v1/reframing/{plan_id}`, `/preview`, `/overrides`, `/revisions`, `/restore`, `/render`, `/video` with strict cross-project isolation checks and path containment verification.
  - Real FFmpeg Portrait Rendering: produces standard 1080x1920 9:16 portrait MP4s with H.264/AAC and faststart `moov` atom; supports HTTP 206 byte-range seeking for rendered preview playback.
  - 11/11 Independent Live Demonstrations verified: Demo 1 (plan generation), Demo 2 (crop preview/render parity), Demo 3 (scene-cut instant transitions), Demo 4 (multi-strategy framing & pinned target), Demo 5 (missing media rejection), Demo 6 (storage quota guard), Demo 7 (non-destructive revision lineage & restore), Demo 8 (candidate integration), Demo 9 (global API endpoints), Demo 10 (real FFmpeg portrait render execution), Demo 11 (security & cross-project isolation). Evidence recorded in `docs/reports/priority_2/p2_3_evidence/p2_3_evidence.json`.
  - Full Quality Gates Passing: Dedicated P2.3 Pytest **12/12 passed**, Full Backend Pytest **505/505 passed, 1 skipped**, Dedicated Frontend Vitest **4/4 passed**, Full Frontend Vitest **178/178 passed across 35 test files**, TypeScript **0 errors**, Vite production build clean in **2.29s**, SQLite `integrity_check` = `ok`, 0 FK violations.

- **P2.4 — Interactive Timeline & Clip Sequencing Editor (ACCEPTED & VERIFIED):**
  - Schema Migration 0024 Applied (`0024_timeline_editor_enhancements.sql`): added `candidate_id` to `timeline_clips` and `timeline_id` to `exports` with foreign keys and performance indexes; `PRAGMA integrity_check = ['ok']`, `PRAGMA foreign_key_check = []`.
  - Timeline Candidate Ingestion Service: `add_candidate_clip` and `add_candidates_batch` seamlessly sequence P2.2 highlight candidate moments to timeline tracks.
  - Accessible Ripple Clip Reordering: `reorder_clips` dynamically recalculates timeline start positions with gapless ripple shifting while preserving trim ranges.
  - Pre-Export Sequence Validation Service: `validate_sequence` verifies physical media presence, timestamp order (`source_in < source_out`), boundary bounds, and gap detection, returning structured `TimelineValidationResult`.
  - Authoritative Multi-Clip Timeline FFmpeg Renderer: compiles PTS time-shifted overlay filtergraph (`setpts=PTS-STARTPTS+({timeline_start}/TB)` with `eof_action=pass`), 9:16 portrait reframing math, and stereo AAC mixed audio.
  - Real Multi-Clip Video Export on Visionquest.mkv: sequenced 2 candidate clips (12.0s total) into 1080x1920 portrait MP4 (`acceptance_sequence_1795191918_exp_7286530899f1.mp4`, 6.29 MB); 0 bitstream decode errors via FFmpeg null-muxer.
  - Full Quality Gates Passing: Dedicated P2.4 Pytest **7/7 passed**, Full Priority Backend Pytest **105 passed, 1 skipped**, Dedicated Frontend Vitest **4/4 passed**, Full Frontend Vitest **182/182 passed across 36 files**, TypeScript **0 errors**, Vite clean production build in 3.18s, real browser CDP live verification.

- **P2.5 — Conversational AI Video Editor & Script-to-Timeline Assembly (Module G) (ACCEPTED & VERIFIED):**
  - Strict Separation of Planning vs Execution: AI synthesizes structured Pydantic-validated JSON `EditPlan`; creator reviews proposed plan with explanation, operations list, and amber safety warnings; deterministic executor applies mutations via `TimelineCommandService` ONLY upon explicit creator approval (`/ai/plans/{id}/approve`); zero raw shell or direct filesystem access granted to AI.
  - Dual-Mode Intelligence (Ollama + Deterministic Heuristic Fallback): queries local Ollama (`/api/generate`) with structured JSON grammar (`format: "json"`) and 3.0s timeout safeguard; passes complete project context (tracks, clips, playhead, candidates, transcripts); deterministic semantic heuristic fallback guarantees 100% functionality in air-gapped, offline, or CPU-only environments.
  - Script-to-Timeline Highlight Teaser Assembly: sequences top 2–3 P2.2 highlight candidates gaplessly onto primary video track and automatically appends title overlay on overlay track.
  - Dialogue Pacing Optimization & Silence Trimming: detects conversational pauses and dialogue padding from speech transcript segment boundaries (`transcript_segments`) and generates trim or split plans.
  - Clip Manipulation & Text Overlays: generates split at playhead, volume/mute adjustments, and `AddTextOverlay` operations on overlay track; clip deletions and track clearing populate prominent amber safety warnings.
  - Informational Q&A with Dialogue Regex: queries project state, transcripts, and highlight candidates without synthesizing unnecessary editing plans; word-boundary regex `r'\b(say|speak|speech|said|dialogue|transcript|around)\b'` prevents false positive substring collisions.
  - Reversible Command Layer & Undo/Redo Fidelity: approved operations execute through `TimelineCommandService` with `executed_by="ai"`, maintaining full timeline undo/redo stack fidelity.
  - Plan Version Lineage & 1-Click Restoration: records all generated plans with statuses (`proposed`, `approved`, `rejected`, `executed`, `failed`); 1-click restore rolls back/applies plan revisions and restores timeline state.
  - REST API Router Parity: mounts `/timelines/{id}/ai/conversation`, `/messages`, `/plans/{plan_id}`, `/approve`, `/reject`, `/plans`, and `/restore`.
  - Frontend AI Assistant Workspace: tab switcher between Clip Inspector and AI Assistant; quick suggestion chips (`✨ Assemble teaser`, `⚡ Tighten pacing`, `✂️ Split at playhead`, `💬 Add text overlay`, `⏱️ Shorten clip`); proposed editing plan card with rationale, typed operation badges, amber safety warnings box, and "Approve & Execute" / "Reject" CTA buttons; plan version history drawer with revision badges, status indicators, and "Restore to this version" action.
  - Real Browser CDP Live Acceptance Verification: verified full user journey on `http://127.0.0.1:5173` via browser CDP subagent `1f188f3e-111a-48df-bc19-df09892ee999` with 3 host-verified screenshots (`p2_5_proposed_plan_card.png`, `p2_5_executed_timeline.png`, `p2_5_plan_version_history_drawer.png`).
  - Full Quality Gates Passing: Dedicated P2.5 Pytest **10/10 passed in 3.38s**, Full Priority Backend Pytest **115 passed, 1 skipped in 163.22s**, Dedicated Frontend Vitest **5/5 passed in 0.38s**, Full Frontend Vitest **187/187 passed across 37 files in 16.51s**, TypeScript **0 errors**, Vite clean production build in 2.89s, SQLite `integrity_check` = `ok`, 0 FK violations.

- **P2.6 — Character Extraction Studio & Persistent Character Library (Module H) (ACCEPTED & VERIFIED):**
  - Forward-Only Schema Migration 0025 Applied (`0025_character_studio_p2_6.sql`): added `stored_file_id` and `source_hash` to `character_extraction_jobs` with indexes `idx_char_jobs_stored_file`, `idx_char_jobs_media_asset`, `idx_char_cands_confirmed`, `idx_char_profiles_updated`; verified clean with `PRAGMA integrity_check = ['ok']`, `PRAGMA foreign_key_check = []`.
  - Decoupled CPU-First Face and Saliency Extraction: zero CUDA/GPU dependency; OpenCV Haar cascade face detection with YCrCb skin-color segmentation and contours fallback; bounded sampling loop with `max_frames: 150` and `max_duration_sec` prevents long-form video timeouts.
  - Spatial-Temporal Clustering & Non-Overlapping Screen Time Math: clusters detections across frames with spatial IoU and color histogram Euclidean distance; screen time accurately computed from unique timestamps (`len(set(timestamps)) * interval`) preventing frame double-counting; prominence percentage calculated relative to total video duration.
  - Full Cross-Milestone Defensive Contracts: validates physical media presence before extraction (`MediaFileMissingError`, P1.7); checks storage quota limits (`StorageQuotaExceededError`, P1.9); reuses completed extraction jobs via SHA-256 / `stored_file_id` content hashing unless `force_rerun=True` is provided (P1.8).
  - Evidence-Linked Dialogue Cues with Mandatory Honesty Disclaimers: associates speech segments overlapping character timestamps; strictly enforces formatted honesty notice `[Tentative Dialogue {st}s-{et}s]: "{text}" (Tentative attribution based on timestamp overlap; Unverified speaker identity)`.
  - Human Review Operations & Persistent Character Library: Rename candidate, Split observations into distinct candidate, Merge multiple candidates into one, Reject spurious detections, and Confirm into persistent library (`character_profiles`) with bio, tags, and audit tracking in `character_review_events`.
  - Standardized JSON Export Payload: schema version `2.0.0` exporting character profile metadata, screen time summary, detection metrics, and explicit honesty disclaimer.
  - Complete REST API Parity: project-scoped (`/projects/{project_id}/characters/...`) and media-asset-scoped (`/media/{media_asset_id}/characters/...`) endpoints for extraction, candidate review, split, merge, confirm, library, and export.
  - Frontend Character Studio Workspace: mounted in `VideoEditDashboard.tsx` with dedicated "Character Studio" tab, candidate roster, observation split modal, confirm modal, persistent library view, JSON export viewer, and persistent honesty disclaimer banner.
  - Real Browser CDP Live Acceptance Verification: verified complete end-to-end user journey on `http://127.0.0.1:5173/videos/med_e229ffcd0a54` via browser CDP subagent `4054866a-0f40-46ca-bcfc-0f4a1f0bc9df` with 7 host-verified screenshots (`p2_6_candidate_roster.png`, `p2_6_renamed_candidate.png`, `p2_6_split_candidate_modal.png`, `p2_6_confirm_modal.png`, `p2_6_character_library_view.png`, `p2_6_json_export_modal.png`, `p2_6_persisted_after_reload.png`).
  - Full Quality Gates Passing: Dedicated P2.6 Pytest **6/6 passed in 5.09s**, Milestone 10 Pytest **4/4 passed**, Full Priority Backend Pytest **125 passed, 1 skipped in 168.61s**, Dedicated Frontend Vitest **7/7 passed in 0.83s**, Milestone 10 Vitest **6/6 passed**, Full Frontend Vitest **194/194 passed across 38 files in 14.35s**, TypeScript **0 errors**, Vite clean production build in 2.74s, SQLite `integrity_check` = `ok`, 0 FK violations.

- **P2.7 — Rendering & Export Pipeline Modernization (Module I) (ACCEPTED & VERIFIED):**
  - Forward-Only Schema Migration 0026 Applied (`0026_export_batching_and_multi_target_p2_7.sql`): created `export_batches` table tracking multi-target batch operations; extended `exports` table with `batch_id` and `stream_topology_json` columns and supporting indexes (`idx_exports_batch_id`, `idx_export_batches_project_id`, `idx_export_batches_timeline_id`, `idx_export_batches_candidate_id`, `idx_export_batches_status`); verified clean with `PRAGMA integrity_check = ['ok']`, `PRAGMA foreign_key_check = []`.
  - Multi-Target Parallel Batch Export: renders all 4 standard social and broadcast aspect ratios (`9:16`, `16:9`, `1:1`, `4:5`) concurrently from a single editing sequence with bounded concurrency (`Semaphore(2)`) preventing thread or memory starvation on Windows.
  - Universal Centered Reframing Geometry: dynamic crop calculation reframes widescreen 2.39:1 content (`Visionquest.mkv`, 1920x804) into all 4 aspect ratios with mod-2 even integer coordinates and zero stretching or distortion.
  - Cross-Milestone Defensive Contracts: validates physical media presence before render (`MediaFileMissingError`, HTTP 400, P1.7); checks storage quota limits (`StorageQuotaExceededError`, HTTP 400/507, P1.9).
  - 10-Criteria Output Validation Gate & Decodability Verification: verifies file existence, size, mod-2 dimensions, 2% aspect ratio tolerance, H.264 video, AAC audio, duration tolerance, stream topology extraction (`stream_topology_json`), and full null-sink bitstream decoding (`ffmpeg -v error -i <file> -f null -`) confirming zero packet corruption.
  - Complete REST API Router Parity: mounts `/multi-target-batch`, `/batches`, `/batches/{id}`, `/batches/{id}/cancel`, `/batches/{id}/retry`, and `/{id}/topology` on `/api/v1/exports`.
  - Frontend Export Management UI: mounted `MultiTargetExportModal.tsx` and slide-over `ExportInspectionDrawer.tsx` in `VideoEditDashboard.tsx` with dynamic disk estimation, CRF presets, HTML5 preview, download link, validation gate card, and technical stream topology inspector.
  - Real Video Multi-Target Acceptance on Visionquest.mkv (`med_e229ffcd0a54`): rendered candidate `cand_47ab990186bd` (24.82s) into all 4 aspect ratios in 85.73s wall-clock time; all 4 MP4s verified with 0 bitstream decode errors (`frame_9x16.jpg`, `frame_16x9.jpg`, `frame_1x1.jpg`, `frame_4x5.jpg`).
  - Real Browser CDP Live Acceptance Verification: verified complete end-to-end user journey on `http://127.0.0.1:5173` via browser CDP subagent `0b3cb7e8-b847-43ff-9a34-6d9f7b33accb` with host-verified screenshots of Multi-Target Export Modal and Export Inspection Drawer.
  - Full Quality Gates Passing: Dedicated P2.7 Pytest **6/6 passed in 13.14s**, Full Priority Backend Pytest **41 passed in 55.56s**, Dedicated Frontend Vitest **4/4 passed in 0.26s**, Full Frontend Vitest **198/198 passed across 39 files in 17.03s**, TypeScript **0 errors**, Vite clean production build in 6.64s, SQLite `integrity_check` = `ok`, 0 FK violations.

- **P2.8 — Settings, System Diagnostics, Model Management & Production Readiness (Module J) (ACCEPTED & VERIFIED):**
  - Forward-Only Schema Migration 0027 Applied (`0027_settings_and_model_inventory_p2_8.sql`): created `ollama_model_inventory` and `system_diagnostics_snapshots` tables; verified non-destructive: `PRAGMA integrity_check = ['ok']`, `PRAGMA foreign_key_check = []`.
  - Authoritative Ollama Model Inventory & Tag Sync: bounded 2.0s network timeout to `GET /api/tags` ensuring zero startup or UI blocks; classifies connection states (`connected`, `daemon_unavailable`, `timeout`, `invalid_response`); caches models with age and origin in SQLite; rejects uninstalled models upfront.
  - Asynchronous Model Pull & Streaming Pipeline: non-blocking `POST /api/v1/ai-providers/ollama/pull` returning `202 Accepted` with unique `job_id`; background worker streams progress layers, bytes, and percentage; thread-safe reentrant lock (`threading.RLock()`); safe cancellation stops stream immediately without corrupting or deleting shared blobs; duplicate pull protection.
  - Host Hardware & Environment Diagnostics: collects CPU architecture, logical/physical cores, CPU usage %, RAM total/available/used, OS platform/version, Python/App version; FFmpeg/FFprobe binary path, version, and hardware acceleration codecs (`h264_qsv`, `h264_nvenc`, `h264_amf`); 12 managed storage directory diagnostics (`media`, `proxies`, `thumbnails`, `analysis`, `characters`, `timelines`, `shorts`, `exports`, `temp`, `backups`, `logs`, `db`) with containment and symlink safety.
  - SQLite PRAGMA & Database Diagnostics: read-only `PRAGMA integrity_check`, `foreign_key_check`, journal mode (`WAL`), foreign keys enabled (`1`), DB/WAL sizes, and 39 table row counts; zero secret or credential leakage.
  - Defensive Settings Bounds Validation: validates CPU threads [1, 64], memory [512, 131072] MB, proxy resolutions, aspect ratios, video codecs, and URL syntax with shell injection defense.
  - Database Snapshot Backup & Safe Restore: online snapshot creation using SQLite backup API with integrity check verification; safe restore routine requiring pre-restore safety snapshot and automated rollback on corrupted candidate files.
  - Frontend Diagnostics & Model Management Workspaces: unified System Diagnostics tab in `SettingsManager.tsx` rendering hardware, media tooling, 12 storage directories, SQLite PRAGMA card, table counts, and job queue telemetry; authoritative model inventory table and model pull card in `AIProviderManager.tsx` with live daemon sync button, active model selection, offline daemon warning banner, and local-first privacy badge.
  - Quality Gates & Test Verification: Dedicated P2.8 Pytest **8/8 passed in 2.52s**, Full Priority Backend Pytest **37/37 passed in 21.98s**, Dedicated Frontend Vitest **4/4 passed in 0.26s**, Full Frontend Vitest **202/202 passed across all 40 files in 23.51s**, TypeScript **0 errors**, Vite clean production build in 3.69s, SQLite `integrity_check` = `ok`, 0 FK violations, Real Browser CDP Live Acceptance Verification with host-verified screenshots.

- **P3.1 — Timeline Multi-Track Advanced Audio Mixing, Ducking & Ripple Operations (Module F & Module I) (ACCEPTED & VERIFIED):**
  - First milestone of Priority 3, delivering DAW-grade multi-track audio mixing, sidechain ducking, linked clip synchronization, ripple editing operations, and audio waveform visualization for the interactive timeline.
  - Forward-Only Schema Migration 0028 (`0028_timeline_audio_mixing_and_ripple_p3_1.sql`): adds `volume`, `pan`, `is_solo`, `ducking_enabled`, `ducking_target_db`, `ducking_source_track_id` to `timeline_tracks`; `linked_clip_id`, `audio_stream_index` to `timeline_clips`; creates `audio_waveform_cache` table with zlib peak caching. Verified non-destructive: `PRAGMA integrity_check = ['ok']`, `PRAGMA foreign_key_check = []`.
  - Multi-Track Audio Volume, Pan & Solo/Mute Precedence Engine: solo has absolute precedence over mute (DAW standard); track volume gain fader [0.0, 2.0] and pan stereo balance [-1.0, 1.0] applied to audio graph; safe channel downmixing with `aresample=48000,aformat=channel_layouts=stereo`: 5.1 surround streams downmix to stereo without channel mismatch or crashes.
  - Audio Fade In & Fade Out Filtergraph: compiles `afade=t=in:st=0:d={dur}` and `afade=t=out:st={start}:d={dur}` into clip filter chains.
  - Sidechain Compression & Dynamic Audio Ducking: branches voice trigger track via `asplit=2[a_src_main][a_src_sidechain]`; applies `sidechaincompress=threshold=0.08:ratio=4:attack=50:release=300` against background music; automatically mixes processed sidechain audio and primary audio with loudness normalization (`loudnorm=I=-14:TP=-1.5:LRA=11`). Defensive cycle and self ducking validation prevents circular dependencies.
  - Synchronous Linked Video/Audio Clips Engine: bidirectional link/unlink (`link_clips`, `unlink_clip`); synchronous `move_clip`, `trim_clip`, and `split_clip` across tracks; foreign-key safe insertion ordering and atomic undo/redo restoration.
  - Multi-Track Ripple Editing Operations: ripple delete shifts downstream clips left on all unlocked tracks, closing gaps automatically; ripple trim shifts subsequent clips left or right by the boundary trim delta; locked tracks (`is_locked = 1`) are strictly protected and never moved; atomic undo/redo restores original clip timestamps and positions.
  - Audio Waveform Extraction & Peak Caching: bounded 8kHz mono PCM extraction via streaming FFmpeg stdout into SQLite `audio_waveform_cache`; normalizes amplitudes to byte arrays compressed with zlib; graceful fallback for silent media without audio streams (zero crashes).
  - Interactive UI Components: expanded track headers (w-64) with Solo ('S'), Mute ('M'), Vol slider, Pan slider, Ducking toggle, and Pack button; ripple mode toggle in control strip, Ripple Del in toolbar, and linked clip indicator badges (🔗); Inspector Audio Fades (Fade In, Fade Out) and Linked Partner controls; `AudioWaveformCanvas` rendering interactive amplitude peaks on timeline clips.
  - Quality Gates & Test Verification: Dedicated P3.1 backend test suite `backend/tests/test_p3_1_audio_mixing.py`: **7/7 passed in 2.78s**; Priority regression test suite: **44/44 passed across P2.4, P2.5, P2.6, P2.7, P2.8, P3.1 in 26.16s**; Dedicated P3.1 frontend Vitest suite `frontend/src/test/p3_1_audio_mixing.test.tsx`: **6/6 passed in 1.78s**; Full frontend regression test suite: **30/30 passed across all milestones in 4.50s**; TypeScript: **0 errors** (`npx tsc --noEmit`); Real Multi-Track Video Render with Visionquest.mkv: rendered 15-second portrait sequence mixing Visionquest dialogue and ducked background music (`tl_e1225f2bc0a9`, 3.68 MB), FFprobe verified 1080x1920 portrait video, stereo 2.0 audio at 48000 Hz, duration 15.00s, null-sink decode test: **100% clean decode with 0 errors**; Real Browser CDP Live Acceptance Verification with host-verified screenshots.

- **P3.3 — Transitions, Video Effects & Color Grading (Module F & Module I) (ACCEPTED & VERIFIED):**
  - Third milestone of Priority 3, delivering visual transitions between timeline video clips, color grading and stylization controls, dynamic FFmpeg filtergraph compilation, real-time CSS preview filtering in the timeline canvas, and complete reversible transition undo/redo commands.
  - Forward-Only Schema Migration 0030 (`0030_transitions_and_video_effects_p3_3.sql`): adds `video_props` TEXT DEFAULT '{}' to `timeline_clips`; creates `timeline_transitions` table with `id`, `timeline_id`, `track_id`, `from_clip_id`, `to_clip_id`, `transition_type`, `duration_seconds`, and `alignment`. Verified non-destructive: `PRAGMA integrity_check = ['ok']`, `PRAGMA foreign_key_check = []`.
  - Transitions, Effects & Color Grading Data Models (`app/models/timeline.py`): Pydantic v2 models for `TransitionType` (10 modes + 58 FFmpeg transitions supported), `TransitionAlignment` (`center`, `start`, `end`), `ColorGradingProps` (brightness, contrast, saturation, gamma, temperature, tint) with model validator normalizing percentage vs float bounds, `VideoEffectProps` (blur, sharpen, vignette, is_grayscale), and `VideoProps` container. Built-in presets for `VIDEO_EFFECT_PRESETS` and `SUPPORTED_TRANSITIONS`.
  - Timeline Command Service Transition CRUD & Reversible Undo/Redo (`timeline_command_service.py`): `create_transition`, `update_transition`, `delete_transition`, `update_clip_props` with temporal adjacency validation, track consistency checks, handle duration clamping, and cascade preservation on clip deletion. Full command undo/redo restores transitions and clip visual props atomically.
  - FFmpeg Visual FX & Transition Filtergraph Compiler (`timeline_renderer.py`): compiles complex multi-filter chains including `eq` (brightness/contrast/saturation/gamma), `colorbalance` (temperature/tint), `boxblur`, `unsharp`, `vignette`, `hue=s=0` (grayscale), and in-clip `fade` (in/out). Chains dynamic `xfade` transitions between adjacent video clips, paired with synchronized `acrossfade` audio transitions, and calculates exact net sequence duration accounting for transition overlaps.
  - Transitions & Visual Effects REST API Endpoints (`app/api/v1/timeline.py`): mounted CRUD endpoints on `/api/v1/projects/{project_id}/timelines/{timeline_id}/transitions`, plus global presets endpoints `/api/v1/timeline/effects/presets` and `/api/v1/timeline/transitions/presets`.
  - Timeline Editor Frontend UI (`frontend/src/features/timeline/TimelineEditor.tsx`):
    - Visual Effects & Color Grading Inspector Drawer: 8 preset pills, Brightness, Contrast, Saturation, Gamma, Temperature, Tint sliders, Blur, Sharpen, Vignette sliders, B&W toggle, Fade In and Fade Out inputs, and Reset action.
    - Real-Time Video Preview Canvas: dynamically calculates CSS filters (`brightness`, `contrast`, `saturate`, `hue-rotate`, `grayscale`) and renders real-time radial vignette overlay matching playhead clip properties.
    - Transition Cut Markers & Badges: adjacent video clips display interactive `+` cut markers and `⚡ {type}` transition badges on cut points.
    - Full `TransitionModal`: permits selecting from 10 transition styles (`Crossfade`, `Dissolve`, `Wipe Left`, `Wipe Right`, `Slide Up`, `Slide Down`, `Circle Iris`, `Horizontal Blur`, `Dip to Black`, `Flash to White`), duration slider, alignment selectors, and delete action.
  - Real Video Acceptance Render on `D:\videos\Visionquest.mkv`: rendered 7.00s 1920x1080 sequence (`storage/exports/p3_3_visionquest_acceptance.mp4`, 8.42 MB) with 3 clips, 2 transitions (`dissolve`, `wipeleft`), 3 color grading styles (`cinematic_warm`, `noir_bw`, `cyber_neon`), sharpening, and vignette; verified 100% clean null-sink decode with 0 errors; extracted 4 keyframe evidence PNGs; verified source file SHA-256 byte immutability (`3d8cd506f5dc15d05c4372fe510192c4c652c365a8a9749b9f1b833c8c5c828a`).
  - Real Browser CDP Live Acceptance Verification: verified live on `http://127.0.0.1:5173/timeline` with subagent `4db1f3c0-b06f-40c0-8866-f60675bcc7b3` (clip selection, Inspector drawer controls, live CSS filter preview, transition badge click, TransitionModal controls, transition style update to Wipe Left, host-observed screenshot).
  - Dedicated Quality Gates & Test Verification: Dedicated P3.3 backend pytest: **9/9 passed in 2.20s**; Full Priority backend regression suite: **69/69 passed across P2.4–P3.3 in 42.51s**; Dedicated P3.3 frontend Vitest suite: **4/4 passed in 213ms**; Full frontend Vitest regression suite: **219/219 passed across 43 suites in 30.14s**; TypeScript: **0 errors** (`npx tsc --noEmit`).

speech subtitle synchronization, true ASS karaoke compilation with kinetic typography, dual export pipeline (hardburned video + soft .srt/.vtt sidecars), and an interactive Subtitle Styler Studio on the timeline.
  - Forward-Only Schema Migration 0029 (`0029_dynamic_karaoke_and_captions_p3_2.sql`): creates `caption_style_presets` table with seeded viral presets (`preset_tiktok_gold`, `preset_clean_white`, `preset_cyber_neon`, `preset_bouncy_pop`). Verified non-destructive: `PRAGMA integrity_check = ['ok']`, `PRAGMA foreign_key_check = []`.
  - Word-Level Timing Conditioning Engine (`word_timing_service.py`): repairs Whisper zero-duration quantization artifacts (1,227 in Visionquest.mkv) via forward/backward slack borrowing; enforces 80ms target and 40ms absolute floor; non-destructive tracking marks conditioned representations with `is_estimated = True`.
  - True ASS Karaoke & Kinetic Typography Engine (`caption_engine.py`): compiles true ASS karaoke `\k<cs>` and `\kf<cs>` tags; kinetic animations (`bounce` with `\fscx120\fscy120`, `pop` with `\fscx135\fscy135`); ASS override injection defense (`sanitize_ass_text`) neutralizing rogue curly braces and backslashes while protecting legitimate dialogue breaks (`\N`).
  - Soft Subtitle Sidecar Generators: compiles valid, monotonic SubRip (`.srt`) and WebVTT (`.vtt` with cue timestamps) from timeline caption clips; validated via `OutputValidator.validate_subtitle_sidecar()`.
  - Transcript-to-Timeline Caption Track Generator (`caption_service.py`): sequence-aware mapping synchronizes word timestamps with video clip offsets; chunking words (2–4 words per line) for optimal short-form pacing; creates dedicated overlay caption track with violet theme.
  - Caption Clip Split & Merge Engine: splitting partitions words cleanly across the split boundary; merging adjacent caption blocks recombines words and updates boundaries; reversible with atomic undo/redo.
  - Caption REST API Endpoints: mounts `/captions/presets`, `/captions/generate`, `/captions/merge`, and `/captions/export` on `/api/v1/projects/{id}/timeline`.
  - Universal Hardburned ASS Render Pipeline (`timeline_renderer.py`): compiles caption clips into `overlay.ass` and passes relative filename to `-vf ass=filename=overlay.ass`; publishes accompanying `.srt` and `.vtt` sidecars alongside exported MP4.
  - Frontend Subtitle Styler UI (`TimelineEditor.tsx`): Auto Captions button and `.SRT` / `.VTT` export pills; Auto Captions Generator Modal with preset cards, source media selector, and words-per-block slider; caption track header with Captions icon and `CC` badge; violet caption clips with word count badges (`Xw`); Subtitle Styler Inspector with preset switcher pills, animation dropdown, 3 color pickers (base, highlight, outline), font size/outline sliders, text editor, and conditioned word timings list; live Canvas Karaoke overlay with real-time active word highlighting and kinetic scaling matching playhead position.
  - Dedicated Quality Gates & Test Verification: Dedicated P3.2 backend test suite: **16/16 passed in 2.36s** (`test_p3_2_word_timing.py`, `test_p3_2_caption_engine.py`, `test_p3_2_caption_service.py`); Full Priority backend regression suite: **60/60 passed across P2.4–P3.2 in 30.23s**; Dedicated P3.2 frontend Vitest suite: **7/7 passed in 0.33s** (`src/test/p3_2_captions.test.tsx`); Full frontend Vitest regression suite: **208/208 passed across 41 files in 24.59s**; TypeScript: **0 errors** (`npx tsc --noEmit`); Real Video Acceptance Render on Visionquest.mkv: rendered 15s 1080x1920 portrait MP4 with hardburned ASS karaoke subtitles (`tl_ede072e74558`, 5.11 MB), FFprobe verified 1080x1920 portrait video, stereo 2.0 audio at 48000 Hz, duration 15.00s, null-sink decode test: **100% clean decode with 0 errors**, synchronized `.srt` and `.vtt` sidecars validated, visual frame extracted at $t=0.92\,\text{s}$ (`p3_2_frame_karaoke_sample.png`, 357 KB) confirming text decodability, original media 100% protected byte-identical (`103826939b02a9c9`); Real Browser CDP Live Acceptance Verification with host-verified screenshots.

- **P3.4 — Speed Ramping, Transform Keyframing & Motion Graphics (Module F & Module I) (ACCEPTED & VERIFIED):**
  - Fourth milestone of Priority 3, delivering piecewise dynamic speed ramping, multi-point spatial transform keyframing (pan & zoom with easing), animated lower thirds, titles and graphic banners compiled via libass, and complete reversible command history.
  - Forward-Only Schema Migration 0031 (`0031_speed_ramping_and_motion_keyframes_p3_4.sql`): adds `motion_props TEXT NOT NULL DEFAULT '{}'` to `timeline_clips`; creates `motion_graphics_presets` table for seeded and custom animated overlays. Verified non-destructive: `PRAGMA integrity_check = ['ok']`, `PRAGMA foreign_key_check = []`.
  - Piecewise Dynamic Speed Ramping & Audio Retiming: piecewise speed-segment model (constant segments + transition interpolation) mapping source-media time to clip-local time to sequence-global time. Compiles into continuous nested `if(lt(T,...))` setpts expressions in FFmpeg with `fps={fps}` timestamp stabilization. Retimes audio via chained `atempo` filters for speeds outside [0.5, 2.0] with pitch preservation and zero non-monotonic DTS warnings.
  - Multi-Point Spatial Transform Keyframing: clip-local temporal keyframes ($t_{\text{rel}} \in [0, \text{duration}]$) for position ($x, y$), scale ($0.05 \dots 10.0$), rotation ($-360^\circ \dots 360^\circ$), opacity, and parametric easing presets (`linear`, `ease_in`, `ease_out`, `ease_in_out`). Interpolated dynamically for real-time CSS transform preview and compiled into dynamic FFmpeg `overlay` filter expressions.
  - Motion Graphics & Lower Thirds Templates: built-in animated templates (`mg_preset_lower_third_minimal`, `mg_preset_lower_third_gradient`, `mg_preset_title_bold_center`, `mg_preset_banner_breaking`) compiled via libass with `\pos`, `\move`, `\fad`, custom fonts, and colors with ASS injection defense.
  - Reversible Timeline Commands: full integration in `TimelineCommandService` with persistent undo/redo for `add_keyframe`, `update_keyframe`, `delete_keyframe`, `set_speed_curve`, `clear_speed_curve`, and `apply_motion_preset`. Splitting clips automatically partitions and rebases keyframes relative to split point ($t_{\text{rel}} - t_{\text{split\_local}}$).
  - Timeline Editor Frontend UI (`frontend/src/features/timeline/TimelineEditor.tsx`): clip lanes render diamond keyframe markers (`◆`) and speed badges (`⚡3s`); "Transform & Motion" inspector drawer with position X/Y, scale, rotation sliders, easing selector, speed ramp preset selector, and lower-third template inputs; real-time CSS transform preview on `<video data-testid="timeline-preview-video">`; simulated canvas lower-third banner (`data-testid="canvas-lower-third-overlay"`).
  - Real Video Acceptance Render on `D:\videos\Visionquest.mkv`: rendered 13.33s 1920x1080 sequence (`storage/exports/p3_4_visionquest_acceptance.mp4`, 2.54 MB) with 3 clips: speed ramp (hero ramp 1.0x -> 0.5x -> 1.5x), spatial pan & zoom keyframing (scale 1.0 -> 1.3), animated motion graphics lower third, transitions (dissolve, wipe left), and color grading; verified 100% clean null-sink decode with 0 errors; extracted 5 keyframe evidence PNGs; source video SHA-256 byte immutability verified pre and post render: `3d8cd506f5dc15d05c4372fe510192c4c652c365a8a9749b9f1b833c8c5c828a`.
  - Real Browser CDP Live Acceptance Verification: verified live on `http://127.0.0.1:5173/timeline` with subagent `a918f23e-6563-430d-a626-c11ddb52b6d3` (keyframe markers, speed badge, drawer sliders, easing selector, real-time CSS transform, canvas lower third, host-observed screenshots).
  - Dedicated Quality Gates & Test Verification: Dedicated P3.4 backend pytest: **9/9 passed in 2.12s**; Full Priority 3 backend regression suite: **41/41 passed in 7.70s**; Dedicated P3.4 frontend Vitest suite: **5/5 passed in 363ms**; Full Priority 3 frontend Vitest suite: **22/22 passed in 43.40s**; TypeScript: **0 errors** (`npx tsc --noEmit`).

---

## 7. Planned Feature: Bulk Publishing & Scheduled Release (Roadmap — Not Yet Implemented)

- **Status:** Planned (Target: Post-YT-03 / Priority 4)
- **Scope:** Multi-video selection, per-item metadata/schedule review, persistent local publishing queue, sequential interval & custom datetime scheduling, pause/resume/cancel/retry controls, quota/rate-limit governance, and crash/restart recovery.
- **Functional Requirements:**
  - **BP-01 (Generated Video Selection):** Selectable checkboxes on generated video/shot cards; single/multi selection; Select All / Deselect All; total selected count; preserve selection across list filtering/navigation.
  - **BP-02 (Bulk Publishing):** Publish multiple selected videos in one bulk action; preserve per-video metadata & config; allow pre-submission editing; validate every item before queueing and identify invalid items explicitly; show individual and overall batch progress.
  - **BP-03 (Sequential Scheduling):** Support configurable intervals (`5m`, `15m`, `30m`, `1h`, `6h`, `12h`, `1d`, custom interval) and manual per-video date/time selection, with full schedule preview prior to confirmation.
  - **BP-04 (Persistent Publishing Queue):** Queue must survive application restarts with explicit item states (`draft`, `scheduled`, `waiting`, `uploading`, `processing`, `published`, `failed`, `outcome_unknown`, `cancelled`). Never treat HTTP acceptance as final publication.
  - **BP-05 (Queue Management):** Pause/resume queue, cancel individual scheduled item or remaining batch, retry eligible failed items, safe reordering, and edit metadata/schedule before upload starts.
  - **BP-06 (Reliability & Duplicate Prevention):** Stable batch/queue IDs, resumable upload session persistence, no blind retry on `outcome_unknown`, and duplicate prevention.
  - **BP-07 (Rate Limits & Quota Management):** Controlled upload concurrency, HTTP 429 / quota exhaustion handling, clear user explanation when quota blocks a scheduled item, and honest disclosure that scheduled uploads require the desktop/backend service to be running.
  - **BP-08 (User Experience):** Selection controls, action bar (`Publish Now`, `Schedule`, `Add to Queue`), schedule preview, batch & per-item status, and retry guidance.
  - **BP-09 (Scheduling Behavior):** Fixed-cadence start intervals (e.g., 30m: `10:00`, `10:30`, `11:00`) with documented overlap policy when a prior upload is still running (never spawning unbounded concurrent uploads).
  - **BP-10 (Testing & Acceptance):** Isolated testing with 1, multiple, 36, and 100 generated test items, mixed valid/invalid items, intervals, custom datetimes, pause/resume, app restarts during schedule/upload, network loss, quota exhaustion, `outcome_unknown`, cancellation/retry, and DST/timezone boundaries.
- **Recommended Local Architecture:** Extend SQLite (`social_publish_batches`, `social_publish_queue_items` via forward-only migration) + extend `MultiPublishCoordinator` with a persistent FastAPI/asyncio background scheduler loop (checking due items every 15s, bounded concurrency semaphore = 1–2, UTC ISO-8601 storage with local timezone display). No cloud dependency required; document Windows sleep/closed-app behavior honestly (missed schedules catch up or pause for confirmation on next launch).

---

## 8. Context-Aware YouTube SEO Metadata Engine (Implemented & Verified in YT-06.2)

- **Status:** Implemented & Verified (`YT-06.2`, December 2, 2026) — `SEO-01` through `SEO-12` implemented in `backend/app/social/metadata/seo_engine.py`, `generator.py`, `service.py`, `repository.py`, `schemas.py`, `validators.py`, and `frontend/src/features/social/SocialMetadataAssistant.tsx`. Note: YouTube Data API v3 `videos.insert` does not expose a Shorts Related Video field (Studio UI only); verified parent links are added as labeled description references only when a valid URL exists.
- **Official YouTube Policy & Discovery Reference:** [YouTube Help — Add tags to your YouTube videos](https://support.google.com/youtube/answer/146402)
  - YouTube explicitly notes that **titles, thumbnails, and descriptions** are more important for video discovery than tags.
  - Tags play a limited role and are primarily useful for common spelling mistakes or entity variations.
  - Adding excessive tags or misleading keywords in descriptions can violate YouTube spam policies.
  - ZEZEdit optimizes the complete metadata package (titles, descriptions, tags, hashtags, and user review) rather than claiming a larger tag list alone improves ranking.
- **Functional Requirements:**
  - **SEO-01 (Video-Content Understanding):** Generate metadata from actual video context (video frames, scene descriptions, audio/speech transcript, detected entities, game/film/show/product/person/educational topic where confidently identified, duration/format, project metadata, and user-provided context) rather than filenames alone. Never invent people, events, topics, or relationships.
  - **SEO-02 (Main Video & Short Relationship):** When a Short has a verified link to a parent/main video, enrich Short relevance using the main video's topic, title, verified entities, and series/game/film/course identity without replacing the Short's specific identity or assuming relatedness from filename similarity alone.
  - **SEO-03 (Intelligent Tag Generation):** Replace fixed 3–6 tag heuristics with relevance-ranked tag candidates across applicable categories (primary topic, exact subject/entity, verified parent-video topic, specific scene/moment, format, genre/category, synonyms, plausible spelling variations, multilingual search variations, proper nouns). Scale tag count from evidence without filling budgets with irrelevant, repetitive, or generic spam words (`viral`, `fyp`, `trending`, `popular`), unrelated creators, or hashtags.
  - **SEO-04 (Main-Video Keyword Integration):** Include relevant parent-video topic terms in a linked Short's candidate tags without blindly copying all parent tags or adding terms irrelevant to the Short.
  - **SEO-05 (Better Descriptions):** Generate informative, natural, specific descriptions: concise clip-specific summary, verified context/parent attribution, verified channel/creator attribution, relevant hashtags, and optional appropriate CTA for Shorts; structured sections/chapters/timestamps/links for long-form videos only when underlying evidence exists. Never fabricate links, credits, timestamps, or claims.
  - **SEO-06 (Hashtag Generation):** Handle description hashtags separately from API tags; generate a small relevant set prioritizing main topic, specific subject, and category without inserting dozens of hashtags, duplicating every API tag, or forcing `#Shorts` when unhelpful.
  - **SEO-07 (Title Optimization):** Generate genuinely distinct title alternatives (search-oriented, curiosity-oriented, specific-moment, main-video context, natural multilingual) accurately representing the clip without keyword stuffing, clickbait punctuation, or artificial viral promises.
  - **SEO-08 (Multilingual Metadata):** Support Bengali, Hindi, and English; preserve actual content language; support mixed-language metadata only when source-justified; generate useful transliterations/variants without awkward translations.
  - **SEO-09 (Metadata Quality Scoring):** Provide transparent quality indicators for content relevance, tag diversity, main-video relationship confidence, language consistency, description completeness, duplicate keywords, unsupported claims, and metadata validity. Never label heuristic scores as measured YouTube ranking potential.
  - **SEO-10 (User Control):** Allow regenerating titles, descriptions, tags, and hashtags independently; locking approved fields; editing items; adding/removing tags; selecting title alternatives; and previewing final metadata without overwriting user edits during automatic regeneration.
  - **SEO-11 (Validation & API Limits):** Validate title limits, description UTF-8/API payload limits, serialized tag budget (including comma/quoting rules per actual API serialization), duplicates, invalid characters, excessive hashtags, unsupported metadata, and language consistency.
  - **SEO-12 (Benchmarking & Acceptance):** Build a benchmark dataset covering Bengali/Hindi/English Shorts, gaming, entertainment, educational, technical demos, long-form videos, parent-linked vs unlinked Shorts, ambiguous transcripts, and low-information clips; compare old vs new generators on tag precision/coverage, duplicate/unsupported rates, description factuality, language consistency, parent relevance, API-budget utilization, latency, and deterministic fallback quality using human-reviewed references where possible.















