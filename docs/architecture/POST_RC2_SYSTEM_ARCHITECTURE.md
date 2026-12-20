# ZEZEdit 2.0 — Post-RC2 System Architecture

**Status:** Phase 0 Architecture Specification (Proposed — No Phase 1+ Code Implemented Yet)  
**Baseline:** `feat/bulk-media-social-publishing` @ `918311a8359ab6388fdf6b3bda3528055468aaa4` (`v2.0.0-rc.2`)

---

## 1. Architectural Separation: Existing RC2 vs. Proposed Post-RC2

### Existing Verified RC2 Architecture
- **Frontend SPA (`frontend/src`):** React 18 + TypeScript + Vite + Tailwind CSS (`App.tsx`, `VideoEditDashboard`, `SingleVideoStudio`, `TimelineEditor`, `ReframingWorkspace`, `CharacterStudio`, `ProjectsView`, `PublishingDashboard`, `SocialPublishModal`, `SocialMetadataAssistant`, `SettingsManager`).
- **Backend API (`backend/app/api/v1`):** FastAPI (`main.py`), `build_api_v1_router` mounting 16 core routers (`health`, `projects`, `media`, `timeline`, `analysis`, `highlights`, `clip_edits`, `reframing`, `exports`, `characters`, `jobs`, `ai_providers`, `docs_center`, `settings`, `backups`, `maintenance`) plus conditional `social` router (`ZEZEDIT_SOCIAL_PUBLISHING_ENABLED`).
- **Core Services (`backend/app/services`):** Media ingestion/probe/proxy/thumbnail, FFmpeg scene detection (`scene_detector.py`), Faster-Whisper transcription (`transcription.py`), OpenCV `TrackerMIL` (`subject_tracker.py`), temporal highlight discovery (`highlight_discovery.py`), timeline command/render (`timeline_service.py`, `timeline_renderer.py`), CPU/Intel QSV export (`export_service.py`, `hardware_acceleration.py`), and `backup_service.py`.
- **Social Publishing (`backend/app/social`):** AES-256-GCM credential cipher (`crypto.py`), OAuth manager (`oauth.py`), `YouTubePublishingConnector` (`youtube.py`), externally blocked `InstagramPublishingConnector` & `FacebookPublishingConnector`, `MultiPublishCoordinator` (`coordinator.py`), `PublishStatusSynchronizer` (`sync.py`), and `seo_engine.py` (`SEO-01`–`SEO-12`).
- **Persistence:** SQLite (`storage/db/zezedit.db`, WAL mode, migrations `0001`–`0040`) + `storage/` file buckets.

### Proposed Post-RC2 Extensions
Four modular subsystems integrate without altering existing RC2 editor/YouTube contracts:
1. **ZEZ Setup (`setup.ps1` + Dependency/Model Manager):** Idempotent Windows installer, hardware/runtime probe, pinned manifest verifier, and isolated Python environment manager (`envs/`).
2. **ZEZ Publish (Bulk & Persistent Scheduler):** Extends `backend/app/social/publishing` with SQLite-backed `publication_batches`, `scheduled_publications`, a persistent background scheduler worker (restart recovery, missed-job policy, rate/quota guard), and Meta (FB/IG) production adapters.
3. **ZEZ Stylizer:** Video-to-video AI stylization orchestrator reusing `media_probe.py`, `scene_detector.py`, `frame_sampler.py`, `subject_tracker.py`, and `character_service.py`, dispatching chunked/overlapping windows to `ModelExecutionManager`.
4. **ZEZ Voice Studio:** Audio stem separation, VAD/diarization, per-speaker voice conversion, loudness normalization, and audio mixing reusing `audio_extractor.py` and `audio_pipeline.py`, with guaranteed original-audio fallback.
5. **Model Execution Manager:** Routes inference across isolated local Python environments (CPU / local CUDA GPU) or user-consented optional Remote GPU workers.

---

## 2. Proposed System Architecture Diagram

```mermaid
flowchart TB
  subgraph UI["Frontend SPA (React 18 + TypeScript + Vite)"]
    CoreUI["Existing Editor, Short Video Studio & Timeline UI"]
    StyUI["ZEZ Stylizer UI (Proposed)"]
    VoiceUI["ZEZ Voice Studio UI (Proposed)"]
    PubUI["ZEZ Publish Bulk & Calendar UI (Proposed)"]
    SetupUI["ZEZ Setup & Diagnostics UI (Proposed)"]
  end

  subgraph API["FastAPI Backend (backend/app/api/v1)"]
    CoreAPI["Existing 16 Core Routers"]
    SocialAPI["Social & ZEZ Publish Router"]
    StyAPI["Stylizer Router (Proposed)"]
    VoiceAPI["Voice Studio Router (Proposed)"]
    SetupAPI["Setup/Model Inventory Router (Proposed)"]
  end

  subgraph Shared["Shared Core Platform & Persistence"]
    MediaLib["Shared Media Library & Export Manager"]
    JobMgr["Background Job & Persistent Scheduler"]
    DB["SQLite (storage/db/zezedit.db, WAL)"]
    AuthSec["AES-256-GCM Cipher & Path/Consent Guards"]
  end

  subgraph Execution["Model Execution Manager (Isolated Runtimes)"]
    LocalCPU["Local CPU / Intel UHD Profile"]
    LocalGPU["Local NVIDIA CUDA Envs (envs/*)"]
    RemoteGPU["Optional Remote GPU (Explicit Consent)"]
  end

  subgraph Adapters["External Platform Adapters"]
    YT["YouTube Data API v3 (Verified)"]
    IG["Instagram Graph API (Blocked)"]
    FB["Facebook Graph API (Blocked)"]
  end

  CoreUI --> CoreAPI
  StyUI --> StyAPI
  VoiceUI --> VoiceAPI
  PubUI --> SocialAPI
  SetupUI --> SetupAPI

  CoreAPI --> MediaLib
  StyAPI --> JobMgr
  VoiceAPI --> JobMgr
  SocialAPI --> JobMgr
  SetupAPI --> DB

  JobMgr --> DB
  MediaLib --> DB
  SocialAPI --> AuthSec
  JobMgr --> Execution
  Execution --> LocalCPU
  Execution --> LocalGPU
  Execution --> RemoteGPU

  SocialAPI --> Adapters
  Adapters --> YT
  Adapters --> IG
  Adapters --> FB
```

---

## 3. Module Boundaries & Responsibilities

| Module | Responsibility | Isolation & Failure Boundary |
| :--- | :--- | :--- |
| **ZEZ Setup** | Canonical `setup.ps1`, dependency/GPU detection, pinned manifests, isolated `envs/` creation, health report. | Never overwrites `.env`, `storage/`, or `zezedit.db`. |
| **ZEZ Publish** | Multi-video selection, per-video/per-platform metadata, persistent SQLite queue, sequential/custom scheduling, pause/resume/reorder/cancel, quota & retry. | Independent per-platform job states; YouTube success never masks IG/FB failure; offline sleep/shutdown handled via explicit missed-job policy. |
| **ZEZ Stylizer** | Scene-aware V2V restylization, multi-person identity references, overlapping temporal windows, frame blending, audio preservation, preview & before/after compare. | Runs in isolated `envs/stylizer-*` or consented remote GPU; never overwrites source media. |
| **ZEZ Voice Studio** | Audio extraction, VAD, speaker diarization, dialogue/background stem separation, per-speaker voice conversion, loudness & sync, original audio fallback. | Runs in isolated `envs/voice-*`; original audio stream always preserved and selectable as fallback. |

---

## 4. Hardware Execution Tiers

1. **Configuration A — Current Laptop (Intel i3-1220P, 20 GB RAM, Intel UHD, Windows 11):**
   - Core editor, Whisper (`tiny`/`base`), QSV/CPU FFmpeg rendering, deterministic SEO, and YouTube publishing run natively.
   - Heavy diffusion V2V (`Wan 2.1` / `ID-V2V`) is **not** feasible for real-time local inference on CPU/Intel UHD; UI displays explicit hardware compatibility warnings and offers low-res preview / remote GPU options.
2. **Configuration B — Local NVIDIA GPU Computer:**
   - Probes `nvidia-smi` / VRAM; selects `1.3B` (6–8 GB+ VRAM) or `14B` quantized (`24 GB+` VRAM) profiles in isolated `envs/`.
3. **Configuration C — Optional Remote GPU:**
   - Strictly opt-in with explicit per-job upload consent, TLS transport, progress polling, checksum-verified download, and cost/privacy disclosure. No mandatory cloud dependency.
