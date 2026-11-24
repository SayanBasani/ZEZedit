# ZEZEdit 2.0 — Release Candidate 1 (RC1) Release Notes

**Release Name:** ZEZEdit 2.0 — Release Candidate 1 (RC1)  
**Baseline Version Metadata:** `2.0.0-alpha.1` (Backend `2.0.0a1` / Frontend `2.0.0-alpha.1`)  
**Target Release Tag:** `v2.0.0-rc.1`  
**Release Date:** 2026-11-22  
**Verification Baseline:** `docs/reports/ZEZEDIT_2_0_FINAL_RELEASE_READINESS_AUDIT.md` (Verdict: READY)

---

## 1. Release Identity & Purpose

ZEZEdit 2.0 is a local-first, AI-assisted video editing desktop platform for Windows. Rebuilt with modular architecture, strict data-safety boundaries, versioned database migrations, and a unified job orchestrator, ZEZEdit 2.0 delivers CapCut/InShot-caliber timeline control alongside multimodal video intelligence.

Release Candidate 1 (RC1) represents the formal feature and stabilization freeze of ZEZEdit 2.0. All original requirements (Modules A through J), Priority 1 through 3 capabilities, Priority 4.1 hardware acceleration phases (Phases 1–4), and all six stabilization maintenance items have been verified.

---

## 2. Major Application Capabilities

ZEZEdit 2.0 combines an automated long-form video intelligence pipeline with precision timeline editing:
- **Local-First Architecture:** Operates entirely on the local machine with no mandatory cloud connection. Local SQLite WAL persistence, local file streaming, and local AI runtimes ensure complete user privacy.
- **Unified Job Orchestration:** Background tasks (ingest, proxy generation, audio extraction, scene detection, transcription, AI highlight discovery, rendering, and export) are managed by a single authoritative state machine preventing task clobbering.
- **Multimodal Video Intelligence:** Combines speech transcription, visual scene cuts, and heuristic/vision-based scoring to discover viral clips and highlight segments.
- **Professional Multi-Track Editing:** Full manual editing environment featuring multi-track video and audio, magnetic ripple editing, linked A/V movement, audio ducking, keyframed motion, and transitions.
- **Hybrid Rendering Pipeline:** Seamlessly blends Intel QuickSync (QSV) hardware video acceleration with automatic, transparent CPU software fallback.

---

## 3. Media Management & Recovery

- **Chunked Media Ingest:** Supports chunked media uploads (1MB chunks) with real-time SHA-256 deduplication and progress tracking.
- **Automated Proxy & Audio Ingest:** Automatically generates 720p/360p lightweight editing proxies and extracts 16kHz mono WAV waveforms for smooth timeline scrubbing.
- **Safe Upload Cancellation:** Implements clean Starlette `ClientDisconnect` handling (HTTP status 499) with automatic cleanup of partial `.uploading` files to eliminate orphaned disk usage.
- **Relink & Media Health:** Automatic detection of missing media assets with relinking tools and SHA-256 verification against the project database.

---

## 4. AI Analysis & Highlight Discovery

- **Multimodal Analysis Foundation:** Faster-Whisper audio transcription, PySceneDetect visual scene-cut segmentation, and frame-level visual observations.
- **Ollama Vision Integration:** Native integration with local Ollama daemon (`127.0.0.1:11434`) running `qwen3-vl:4b-instruct` for visual narrative understanding.
- **Robust Offline Degradation:** If Ollama daemon is offline or the vision model is missing, the engine gracefully falls back to deterministic CPU heuristics (`deterministic_v2`) with honest telemetry reporting.
- **Intelligent Highlight Discovery:** Scores candidate clips based on narrative setup, hook, and payoff, respecting user duration constraints (15s, 30s, 60s).
- **Novelty Ledger & Aspect-Ratio Caching:** Prevents repetitive clip proposals across multiple "Generate More" runs using historical interval overlap penalties, while providing instantaneous (<50ms) cached returns for repeated identical queries.

---

## 5. Character Extraction & Library (Character Studio)

- **Automated Face Detection & Clustering:** Extracts prominent recurring faces across video timelines using OpenCV and face embedding distances.
- **Persistent Character Library:** Stores character identities, avatars, and timeline occurrences per project without requiring 3D rigging or cloud dependencies.
- **Manual Review & Naming:** Full UI workflow to name characters, merge clusters, split false positives, and mark primary protagonists.
- **Subject Tracking Integration:** Correlates character identities with smart reframing crops across `9:16` vertical video conversions.

---

## 6. Timeline & Multi-Track Editing

- **Multi-Track Canvas:** Independent tracks for main video, overlay B-roll, voiceover, background music, sound effects, and text/captions.
- **Precision Clip Manipulation:** Split, trim, ripple delete, slip, slide, and move clips with frame-accurate timeline snapping.
- **Linked A/V Editing:** Automatically maintains video and companion audio synchronization during edits while permitting independent unlinking.
- **Undo / Redo Architecture:** Command-pattern transaction history tracking all timeline operations with instant state restoration.

---

## 7. Conversational AI Video Editor

- **Natural Language Editing:** Chat interface allowing users to describe desired edits (e.g., "Cut out the pauses", "Add a slow zoom to the second clip", "Apply cyber neon filter").
- **Structured Plan Generation:** Translates conversational prompts into validated, reviewable timeline command plans rather than directly mutating the timeline.
- **User Approval & Rollback:** Displays proposed changes in a review drawer for explicit user execution, with full undo capability after execution.

---

## 8. Captions & Subtitles

- **Dynamic Karaoke & Subtitle Engine:** Generates synchronized, word-level highlighted subtitles from Whisper word timestamps.
- **ASS Subtitle Formatting:** Generates production-grade Advanced SubStation Alpha (`.ass`) subtitle files with custom styling, font faces, outlines, and shadow positioning.
- **Font-Size Clamping:** Enforces strict boundary clamping ([12, 72] pt) across backend models, ASS generators, and UI controls to prevent subtitle overflow on vertical canvases.
- **Preset Styles:** Includes built-in subtitle styles: Dynamic Karaoke, Minimalist White, Bold Yellow, Boxed Subtitles, and Top Bar.

---

## 9. Transitions, Effects, Color Grading & Motion

- **Video Transitions:** Cross dissolve, wipe left, wipe right, wipe up, wipe down, fade to black, and dip to white with customizable transition durations.
- **Color Grading & Filters:** Cinematic Warm, Cool Nordic, Cyber Neon, Vintage Film, High Contrast B&W, and Natural Balanced presets implemented via FFmpeg filtergraphs.
- **Speed Ramping:** Smooth slow-motion (0.25x, 0.5x) and fast-forward (1.5x, 2.0x, 4.0x) speed curves with audio pitch correction (`atempo`).
- **Motion Keyframing:** Position, scale, and crop keyframing supporting Ken Burns zoom/pan effects and custom motion graphics overlays.

---

## 10. Export Pipeline & Hardware Acceleration

- **Multi-Target Export Presets:**
  - Standard Vertical (`9:16` — 1080x1920) for TikTok, YouTube Shorts, Instagram Reels.
  - Standard Landscape (`16:9` — 1920x1080) for YouTube and desktop.
  - Square (`1:1` — 1080x1080) for Instagram and LinkedIn feed.
  - Standard Portrait (`4:5` — 1080x1350).
- **Intel QuickSync (QSV) Hardware Acceleration:**
  - Accelerated H.264 (`h264_qsv`) and HEVC/H.265 (`hevc_qsv`) encoding.
  - Support for 10-bit High-Efficiency Video Coding (`p010le` pixel format).
- **Safe CPU Fallback:**
  - Default acceleration mode set to safe `"cpu"` (`libx264` / `libx265`).
  - Automatic hardware failure recovery: if QSV fails during execution, partial outputs are immediately purged and an automatic whole-export CPU fallback is dispatched.
  - Real-time encoding telemetry tracking encoding FPS, execution duration, and fallback diagnostics.

---

## 11. Settings, Diagnostics & Storage Management

- **Hardware Capability Probe:** Live FFmpeg hardware probe detecting host encoders, decoders, and drivers with UI status display.
- **AI Model Inventory:** Real-time Ollama daemon and model availability inspector.
- **Storage Diagnostics & Debounce Cache:** Reentrant locked (`RLock`), root-keyed storage scan cache providing fast (<10ms) category-wise disk breakdown with 5.0-second background debounce.
- **Database Backup & Restoration:** Safe SQLite WAL online backup utility and point-in-time database restoration.

---

## 12. Stabilization & Reliability Improvements

In the release candidate stabilization passes, six targeted reliability corrections were implemented and verified:
1. **STAB-MED-01 (Database Isolation):** Automated tests are strictly prohibited from connecting to or modifying `storage/db/zezedit.db`.
2. **STAB-MED-02 (Ollama Offline Visibility):** Clear UI status indicators distinguish between daemon offline, missing model, timeout, and connected states.
3. **STAB-MED-03 (OpenCV Headless Logging):** Headless GUI warning noise suppressed to `WARNING`, while preserving structured warnings on genuine decode failures.
4. **STAB-LOW-01 (Upload Disconnect Handling):** Starlette `ClientDisconnect` handled cleanly with HTTP status 499, suppressing 500 tracebacks and unlinking partial chunk files.
5. **STAB-LOW-02 (Subtitle Font-Size Clamping):** Subtitle font size bounded to [12, 72] pt in models, renderer, and UI controls.
6. **STAB-LOW-03 (Storage Scan Debounce & Concurrency):** Upgraded `StorageScanCache` to `RLock`, decoupled inspect and breakdown condition variables, and eliminated deadlocks.

---

## 13. Verified Test Results

- **Backend Stabilization Suites:** 37 / 37 passed (100%).
- **Full Frontend Vitest Suite:** 45 test files, 229 / 229 passed (100%).
- **Production Build:** `tsc && vite build` compiled 1,603 modules in 7.76s with 0 errors.
- **Core Workflow Regression Coverage:** 180+ backend tests across Priority 1–4 passed with 0 unhandled failures.
- **Database Integrity:** Production database `storage/db/zezedit.db` verified 100% bit-for-bit invariant before and after audit (`PRAGMA integrity_check`: `ok`, `foreign_key_check`: `[]`).

---

## 14. Known Limitations

- **Hardware-Specific Limitations:**
  - Intel UHD Graphics 620 does not support AV1 hardware encoding (`av1_qsv`). AV1 exports use software encoding (`libsvtav1`).
  - NVIDIA NVENC and AMD AMF encoders are not supported on Intel-only hardware configurations.
- **AI Dependencies:**
  - Visual narrative analysis requires a running local Ollama instance with `qwen3-vl:4b-instruct`. If absent, ZEZEdit operates in deterministic CPU heuristic mode.
- **OS Symlink Policies:**
  - On Windows systems without Developer Mode or administrator privileges, filesystem symlink tests are skipped. Path traversal security checks remain enforced.

---

## 15. Hardware & Software Requirements

### Minimum Requirements:
- **Operating System:** Windows 10/11 (64-bit).
- **Processor:** Intel Core i3 (8th Gen or newer) / AMD Ryzen 3 (4 cores / 8 threads).
- **RAM:** 16 GB system memory.
- **Graphics:** Intel UHD Graphics 620 or equivalent DirectX 12 compatible integrated GPU.
- **Disk Space:** 10 GB free SSD storage for proxies, waveform caches, and temporary renders.
- **Dependencies:** FFmpeg & FFprobe (v6.0 or newer) on system PATH, Python 3.11+, Node.js 18+.

### Recommended Requirements:
- **Processor:** Intel Core i5/i7 (11th Gen or newer) / AMD Ryzen 5/7.
- **RAM:** 20 GB to 32 GB system memory.
- **Graphics:** Intel Iris Xe / Intel Arc / NVIDIA GeForce RTX (optional).
- **Local AI:** Ollama running locally with `qwen3-vl:4b-instruct` model pulled.
- **Storage:** NVMe SSD with 50+ GB available space.
