# ZEZEdit 2.0 — Requirements & Implemented Feature Inventory

This document summarizes the core functional, security, and UI/UX requirements implemented in ZEZEdit 2.0.

---

## 1. Core NLE & Video Workspace
* **Project & Media Management:** Multi-project workspace isolation, bounded chunked uploads (up to `2.5 GB`), deduplicated canonical media inspection, integrity verification, and missing-media relinking.
* **Video Analysis Pipeline:** FFmpeg audio extraction, Faster-Whisper CPU transcription with word-level timings, FFmpeg scene boundary detection, bounded keyframe sampling, and Ollama Vision scene/action/mood analysis with offline fallback.
* **Interactive Timeline Editor:** Multi-track video/audio clips, split/trim/ripple, text overlays, audio mixing/ducking, undo/redo command stack, version history, and MP4 rendering.
* **Shorts Generator (Master Editor):**
  * **Multi-Segment Montage (`edit_mode="montage"`):** Extracts non-contiguous Hook → Buildup → Climax beats, strips dead gaps, and stitches with FFmpeg `-filter_complex` + remapped ASS captions.
  * **Standard Single Cut (`edit_mode="single"`):** Contiguous highlight discovery with natural boundary snapping and novelty deduplication.
  * **Visual-First Scoring & Artistic Styles:** Supports silent fighting/action/attitude/sad scenes plus 6 artistic visual/pacing presets (`natural`, `action_fight`, `attitude_sigma`, `emotional_sad`, `cinematic_teal`, `viral_punch`).
* **Unified Creative Studio (25 Editing Styles, `/creative-studio`):** Multi-source moment pooling, stackable style modifiers, STFT music beat/drop synchronization, 15 cinematic mood grades, optical-flow match-cut transitions, SFX/Voiceover/Synthetic 2D Presenter layers, Custom Prompt interpreter (`Style 25`) with reusable SQLite presets, pre-render sequence preview, and subtitles OFF by default unless explicitly requested.
* **Smart Reframing & Exports:** Subject tracking, 6 aspect-ratio presets (`9:16`, `16:9`, `1:1`, `4:5`, `4:3`, `3:4`) + HEVC presets, hardware encoder detection with CPU fallback, and automated output validation via FFprobe.

---

## 2. Social Publishing & Bulk Automation
* **Account & App Setup:** Guided OAuth wizard with inline encrypted DB storage for Google & Meta credentials (zero `.env` edits required).
* **Bulk Archive & Scheduler:** Multi-video, multi-platform publishing with sequential/custom scheduling, DST-aware timezones, YouTube Daily Quota Guard (`6/day` auto-spacing), live byte-level upload progress, and pause/resume/retry controls.
* **AI & SEO Metadata Assistant:** Grounded multi-platform generation (YouTube, Instagram, Facebook) with 3 creative variants, independent per-field regeneration, field locks, quality scoring, and policy risk review.

---

## 3. Operations, Settings, Setup & Docs
* **Simplified Settings (`/settings`):** General (Theme + Workspace/Export defaults + collapsible system paths), AI Providers (full `AIProviderManager` with Ollama inventory/pull), Processing & Performance (profile summary + collapsible hardware limits & GPU encoders), Storage Management (disk overview, 1-click temp cleanup, Clear All User Data, collapsible 10-bucket breakdown & quotas), and Backups & Recovery (Manual vs. Auto `pre_migration_*` / `pre_restore_*` filtering).
* **Unified Setup & Diagnostics (`/setup`, `/diagnostics`):** Adaptive resource profiles (`auto`, `lite`, `balanced`, `performance`), live SQLite `PRAGMA` & FFmpeg health summary, and collapsible runtime/dependency diagnostics.
* **Central Processes (`/processes`):** Live job queue with progress, cancellation, and restart recovery.
* **Documentation (`/docs`):** Quick-Start vs. Technical filtering, searchable built-in articles, and interactive social setup guides.
