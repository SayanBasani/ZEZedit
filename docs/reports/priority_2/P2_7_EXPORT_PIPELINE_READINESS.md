# ZEZEdit 2.0 — Next Milestone Readiness Assessment: Milestone P2.7

**Document:** Authoritative Next Milestone Specification & Readiness Report  
**Next Milestone ID:** **P2.7**  
**Official Title:** **Rendering & Export Pipeline Modernization (Module I)**  
**Parent Section:** Priority 2 — AI Video Analysis & Intelligence Foundation  
**Project Root:** `D:\ZezEdit`  
**Date:** 2026-11-21  
**Readiness Verdict:** **READY**  

---

## 1. Roadmap Context & Milestone Sequence

Following the acceptance, verification, and documentation updates for **P2.6 (Character Extraction Studio & Persistent Character Library / Module H)**, the full Priority 2 roadmap status is as follows:

| Milestone ID | Module | Title | Status |
|---|---|---|---|
| **P2.1** | Module C | AI Video Analysis Foundation & Intelligence Pipeline | **ACCEPTED & VERIFIED** |
| **P2.2** | Module D | Multimodal Highlight Discovery & Candidate Ranking | **ACCEPTED & VERIFIED** |
| **P2.3** | Module E | Smart Reframing, Subject Tracking & Portrait Composition | **ACCEPTED & VERIFIED** |
| **P2.4** | Module F | Interactive Timeline & Clip Sequencing Editor | **ACCEPTED & VERIFIED** |
| **P2.5** | Module G | Conversational AI Video Editor & Script-to-Timeline Assembly | **ACCEPTED & VERIFIED** |
| **P2.6** | Module H | Character Extraction Studio & Persistent Character Library | **ACCEPTED & VERIFIED** |
| **P2.7** | **Module I** | **Rendering & Export Pipeline Modernization** | **NEXT MILESTONE (READY)** |
| **P2.8** | Module J | Settings, Diagnostics, Model Management & Release Packaging | Backlog / Planned |

---

## 2. Milestone P2.7 Scope & Authoritative Requirements

As defined in `docs/MASTER_REQUIREMENTS.md` (Section 3, Module I and Section 4 Mandatory Data Protection & Reliability Rules), the modernized rendering and export pipeline must satisfy:

1. **Multi-Aspect Targets & Standard Presets:**
   - Multi-aspect ratio rendering: `9:16` (Vertical Shorts/Reels/TikTok), `16:9` (Landscape YouTube), `1:1` (Square Instagram), and `4:5` (Social Portrait).
   - Standard resolution and frame rate presets (e.g. 1080x1920 @ 30/60fps, 720x1280 draft, 1080x1080 square).
   - Strict broadcast-standard video encoding via FFmpeg: H.264 (`libx264`), `yuv420p` pixel format, even dimensions (`round_to_even`), and AAC audio (`aac`, 128–192 kbps, stereo).
2. **Draft Preview Renders vs Full-Quality Exports:**
   - Fast draft preview renders (lower resolution, faster x264 preset `veryfast`, higher CRF 26–28) for rapid validation.
   - Master full-quality exports (CRF 18–20, `slow`/`medium` preset, high-bitrate AAC).
3. **Burned-In & Soft Captions:**
   - Styled ASS caption generator (`CaptionEngine`) supporting word-level highlights, custom fonts, positioning, and colors.
   - Configurable subtitle burning (`subtitles` filter) with path escaping for Windows paths.
4. **Authoritative Post-Render Output Validation Gate:**
   - Mandatory FFprobe post-render validation (`OutputValidator`):
     * Non-zero file existence and minimum size (> 1024 bytes).
     * Valid video stream with exact expected width, height, and codec (`h264`).
     * Valid audio stream with expected codec (`aac`).
     * Exact duration verification within acceptable tolerance ($\pm 0.5$s).
     * Stream decodability test via null-muxer (`ffmpeg -v error -i <file> -f null -`).
5. **Overwrite Protection & Storage Safety:**
   - Never silently overwrite existing export files on disk (unique export ID hashing in filenames).
   - Pre-flight storage quota check (`StorageQuotaExceededError`, P1.9) before enqueuing or allocating render scratch.
   - P1.7 missing media validation (`MediaFileMissingError`) before dispatching render jobs.
6. **Timeline & Multi-Clip Integration:**
   - Seamless export of both single P2.2 highlight candidate clips and P2.4 multi-clip sequenced timelines.
   - Audio normalization, ducking, and cross-fade mixing when multiple audio tracks are present.
7. **Frontend Modernization (Unslop Compliance):**
   - Clean, modern export modal and export history management inside `VideoEditDashboard.tsx` and `SingleVideoStudio.tsx`.
   - Real-time render progress tracking, stage notifications, and one-click download/preview.

---

## 3. Architecture & Existing Asset Baseline

A strong foundational export subsystem was built during earlier sessions and verified in P2.4:

- **Database:** `exports` table in SQLite with schema:
  `id`, `project_id`, `candidate_id`, `media_asset_id`, `timeline_id`, `reframing_plan_id`, `framing_revision_id`, `render_job_id`, `title`, `export_preset`, `target_aspect_ratio`, `target_width`, `target_height`, `video_codec`, `audio_codec`, `pixel_fmt`, `fps`, `crf`, `video_bitrate`, `audio_bitrate`, `caption_config_json`, `audio_config_json`, `output_path`, `output_filename`, `file_size_bytes`, `duration_seconds`, `status`, `validation_status`, `validation_details_json`, `error_message`, `created_at`, `completed_at`.
- **Backend Services:**
  - `backend/app/services/export_service.py`: 1,041 lines of robust orchestration, multi-stage rendering, subprocess management, and cancellation.
  - `backend/app/services/timeline_renderer.py`: PTS time-shifted multi-clip timeline rendering with reframing and audio mixing.
  - `backend/app/services/reframing_renderer.py`: Keyframe crop expression building for FFmpeg.
  - `backend/app/services/caption_engine.py`: ASS caption synthesis from Whisper segments.
  - `backend/app/services/output_validator.py`: Comprehensive FFprobe and bitstream validation gate.
- **API Endpoints:**
  - `POST /api/v1/projects/{project_id}/exports`: Render candidate export.
  - `GET /api/v1/projects/{project_id}/exports`: List exports with filtering, search, and pagination.
  - `GET /api/v1/projects/{project_id}/exports/{export_id}`: Detail record.
  - `DELETE /api/v1/projects/{project_id}/exports/{export_id}`: Delete export and output file.
  - `GET /api/v1/projects/{project_id}/exports/presets`: Presets catalog.
  - `POST /api/v1/projects/{project_id}/exports/batch`: Batch export generation.
- **Frontend Components:**
  - `frontend/src/features/exports/BatchExportModal.tsx`: Multi-candidate batch export modal.
  - `frontend/src/features/exports/ExportStudio.tsx`: Export configuration workspace.
- **Test Baseline:**
  - Backend tests `test_milestone8_export.py` & `test_session6c_rendering_and_batch_export.py`: 12/12 passed (29.89s).
  - Frontend Vitest tests `batchExportModal.test.tsx`, `exports.test.tsx`, `session6c_rendering.test.tsx`: 12/12 passed (2.78s).

---

## 4. Modernization Targets for P2.7

1. **Multi-Target Parallel Batching:** Support simultaneous rendering of multiple aspect ratios (e.g. 9:16 Vertical + 1:1 Square + 16:9 Landscape) from a single candidate or timeline with unified progress reporting.
2. **Defensive Contract Alignment:**
   - Ensure `MediaFileMissingError` (P1.7) is raised explicitly with proper error schema before any export job is created.
   - Enforce hard quota check (P1.9) consistently across single, batch, and timeline exports.
3. **Frontend Export Management Unslopping:**
   - Modernize the "Generated Videos" tab in `VideoEditDashboard.tsx` to include detailed FFprobe stream inspection, validation status badges, quick aspect-ratio filters, and direct download links.
4. **Real-World Test Source Media Validation:**
   - Execute real FFmpeg rendering on `Visionquest.mkv` (`med_e229ffcd0a54`) across all 4 standard aspect ratios (`9:16`, `16:9`, `1:1`, `4:5`) and verify 100% bitstream decode validity.

---

## 5. Prerequisites & Dependency Matrix

| Prerequisite | Required State | Current Status |
|---|---|---|
| **P1.7 Media Relinking** | Missing file detection and error handling | **SATISFIED** |
| **P1.8 Media Deduplication** | Canonical `stored_media_files` reference counting | **SATISFIED** |
| **P1.9 Storage Quotas** | Pre-flight quota check for `exports` category | **SATISFIED** |
| **P2.3 Smart Reframing** | Dynamic keyframe crop trajectories | **SATISFIED** |
| **P2.4 Interactive Timeline** | Multi-clip sequence rendering and validation | **SATISFIED** |
| **P2.6 Character Studio** | Character profile cues & metadata | **SATISFIED** |
| **FFmpeg / FFprobe** | Installed and accessible in Windows PATH | **SATISFIED** |

---

## 6. Readiness Verdict

**Verdict: READY TO IMPLEMENT.**

All architectural, database, service, and API prerequisites are satisfied. Baseline regression suites pass at 100% rate. Implementation of P2.7 can proceed immediately.
