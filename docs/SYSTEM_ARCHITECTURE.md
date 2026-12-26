# ZEZEdit 2.0 — System Architecture

ZEZEdit 2.0 is a **local-first, CPU-first** desktop web application built with **FastAPI + SQLite (WAL)** on the backend and **React + TypeScript + Vite + Tailwind** on the frontend, using **FFmpeg / FFprobe** for deterministic media processing.

---

## 1. Core Architectural Principles

1. **Loopback & Storage-Root Isolation:** Binds to `127.0.0.1:8000` by default. All file reads/writes are path-validated against `ZEZEDIT_STORAGE_ROOT` (`StorageLayout`), blocking traversal and symlinks.
2. **Database-First Persistence:** SQLite (`storage/db/zezedit.db`) with `WAL` mode, foreign keys, and versioned SQL migrations (`backend/migrations/0001`–`0054`).
3. **Bounded Memory Streaming:** Large uploads (`1 MB` chunks), bounded FFmpeg frame extraction, and single-job default concurrency (`max_concurrent_jobs=1`, `ffmpeg_threads=4`) protect 16–20 GB RAM laptops from OOM or thermal throttling.
4. **Hardware-Adaptive Encoding:** Probes `libx264`, `libx265`, Intel QSV (`h264_qsv`/`hevc_qsv`), NVENC, and AMF, automatically falling back to CPU `libx264` if hardware encoding fails.

---

## 2. Media, Analysis & Timeline Pipelines

### Ingestion & Storage Layout (`backend/app/core/storage.py`)
Managed subdirectories under `storage/`: `media/`, `proxies/`, `thumbnails/`, `analysis/`, `characters/`, `timelines/`, `shorts/`, `exports/`, `backups/`, `temp/`, `logs/`, `db/`, `config/`.

### Multi-Stage Video Analysis (`backend/app/services/analysis_pipeline.py`)
1. **Media Probe (`media_probe.py`):** Streams container/codec/FPS/resolution/duration metadata via FFprobe.
2. **Audio & Speech (`audio_extractor.py`, `transcription.py`, `speech_segmentation.py`):** Extracts 16kHz mono PCM, runs Faster-Whisper CPU ASR with word timestamps, and groups speaker turns.
3. **Scene & Visual Understanding (`scene_detector.py`, `frame_sampler.py`, `visual_understanding.py`):** Detects scene cuts (`change_score`), samples bounded keyframes, and queries Ollama Vision (`qwen3-vl:4b-instruct`) with structured prompts covering **scene setting, subjects & expression (attitude, confidence, sadness), action intensity (fighting, combat, stunts), and artistic lighting style**—falling back deterministically when Ollama is offline.

### Timeline NLE (`timeline_command_service.py`, `timeline_renderer.py`)
Supports multi-track video/audio editing, split/trim/ripple, audio ducking, ASS/SRT/VTT captions, undo/redo command history, and version snapshots.

---

## 3. Shorts Generator: Automated Master Editor (`Phase 5`)

### A. Discovery & Multi-Segment Montage (`backend/app/services/highlight_discovery.py`)
* **Two Editing Modes (`edit_mode`):**
  * **`montage` (Master Edit — default):** Collects `2.5s–18s` atomic beats across the entire video (dialogue turns, rapid scenes, visual peaks), removes silent/boring dead gaps, selects distinct non-overlapping highlights, and sequences them into a **Hook → Buildup → Climax** narrative arc.
  * **`single` (Standard Single Cut):** Selects a single contiguous `[start_time, end_time]` window with natural sentence/scene boundary snapping.
* **Visual-First Scene Intelligence:**
  * **Strategy D2 (Rapid Scene Clustering)** groups consecutive short visual cuts (e.g., 2s–5s fighting/action cuts) into full Shorts candidates even with zero dialogue.
  * Scores `emotional_intensity`, `visual_interest`, `action_motion`, `context_completeness`, and `narrative_coherence` directly from visual cues (`action_intensity`, `mood_expression`, `artistic_style`, `change_score`) when speech is absent.
* **Persistent Novelty Ledger:** `media_generated_clips_history` prevents repeating previously generated single-cut moments across "Generate More" runs.

### B. Multi-Segment FFmpeg Rendering & Artistic Styles (`export_service.py`, `models/export.py`)
* **Artistic Style Presets (`ARTISTIC_STYLE_PRESETS`):** `natural`, `action_fight`, `attitude_sigma`, `emotional_sad`, `cinematic_teal`, and `viral_punch` — each controlling montage beat pacing (`beat_max_sec`), FFmpeg color/contrast/sharpening filters, and per-cut audio fade duration (`20ms–75ms`).
* **Montage Stitching:** Builds a single-pass FFmpeg `-filter_complex` (`trim` + crop/scale + `setsar=1` + `concat`, per-segment `afade` + `concat` for exact A/V sync) and remaps transcript word timings onto the stitched timeline so burned-in ASS captions align frame-accurately across cuts.

---

## 3.5 Unified Creative Studio & 25 Editing Styles (`ZE-1`–`ZE-9`)

All 25 editing styles compile onto a shared **`CreativeEditingPlan` → `TimelineRecord` IR** (`editing_plan_compiler.py`) rendered exclusively through `TimelineRenderer` (zero duplicated FFmpeg engines), with **subtitles kept OFF by default** unless explicitly enabled:

* **Style Registry & Planners:** `style_registry.py` (compatibility rules & stackable modifiers), `creative_style_planner.py`, `advanced_visual_planner.py` (velocity ramps, 15 cinematic color grades, optical-flow match-cut transitions via `motion_continuity.py`, typography hooks, SFX mixer, split-screen/PiP, spoilers-guarded trailers), and `content_style_planner.py` (sentence-safe transcript/educational cuts, comedy setup-to-punchline, sports/gaming, travel).
* **Universal Moment Index & Music Intelligence:** `narrative_taxonomy.py` + `universal_moment_index.py` (14 emotions, 14 actions, 12 genres, multi-source pooling, character overrides) paired with `music_import_service.py`, `music_analyzer.py` (vectorized STFT BPM/beats/drops/sections), and `beat_sync_planner.py` (`sidechaincompress` ducking).
* **Voice Studio & Synthetic Presenter (`voice_studio/`):** Offline Windows SAPI (`windows_sapi`) & `ffmpeg_flite` TTS (`tts_service.py`) + amplitude-driven 2D synthetic avatars (`avatar_presenter.py`, PiP/side-by-side/fullscreen) with waveform audio thumbnails (`media_thumbnail.py`).
* **Custom Prompt & Saved Presets (`custom_prompt_planner.py`):** Deterministic NL interpreter (`POST /api/v1/styles/prompt/preview`) + SQLite preset persistence (`creative_style_presets`, migration `0054`) exposed in `/creative-studio` (`CreativeStudioView.tsx`) with HTML5 pre-render sequence preview and recoverable `timeline_render` retries.

---

## 4. Job Orchestration & Traffic Efficiency

* **Job Orchestrator (`backend/app/services/jobs.py`):** SQLite-backed queue (`jobs` table) with priority scheduling (Timeline preview `200`, Export `100–120`, Analysis `100`, Background `50`), checkpoint persistence, `INTERRUPTED_BY_RESTART` recovery, and process-tree cancellation.
* **Frontend Polling (`pollingCoordinator.ts`):** Visibility-aware, active-job-gated polling so idle tabs produce near-zero background API traffic.
