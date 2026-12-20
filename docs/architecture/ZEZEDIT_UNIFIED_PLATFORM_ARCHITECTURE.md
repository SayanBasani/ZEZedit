# ZEZEdit 2.0 — Unified Platform Architecture

**Phase:** 13 (Architecture Rebaseline)  
**Baseline:** `feat/bulk-media-social-publishing` @ `918311a8359ab6388fdf6b3bda3528055468aaa4` (`v2.0.0-rc.2`)  
**Status:** Authoritative Target Architecture (Architecture & Design Only — No Code Modified in Phase 13)

---

## 1. Architectural Vision & Design Principles

ZEZEdit 2.0 is a **single-user, local-first desktop video studio** (FastAPI + SQLite WAL + React 18/Vite + FFmpeg + isolated Python AI runtimes) that adapts seamlessly across hardware tiers—from CPU-only laptops (`Lite`) to integrated-GPU machines (`Balanced`) to dedicated-GPU desktops (`Performance`) and optional user-consented remote GPU workers.

Core principles:
1. **No Separate App Versions:** One codebase, one installer, one UI. Hardware capability detection selects compatible engines, concurrency, and resolution limits at runtime.
2. **Local-First, Zero Mandatory Cloud:** Core editing, Short Video Studio, timeline rendering, EBU R128 loudness, deterministic SEO, and CPU-safe filters work offline. Remote GPU and social publishing are strictly opt-in.
3. **Honest Capability Reporting:** Never fake AI output, never silently fall back to unrelated filters without disclosure, and never report GPU acceleration when running on CPU.
4. **Environment & Data Isolation:** `backend/.venv` (Python `>=3.11`, currently `3.14.6`) stays lean; PyTorch/CUDA/ONNX/OpenVINO AI stacks live in isolated `envs/<profile>` directories; user `.env`, `storage/db/zezedit.db`, and `storage/media/` are never overwritten.
5. **Practical Desktop Modularity:** Monolithic FastAPI process + SQLite WAL + subprocess/HTTP worker adapters—no microservices or external message brokers.

---

## 2. High-Level System Architecture

```mermaid
flowchart TB
  subgraph UI["Frontend SPA (React 18 + TypeScript + Vite + Tailwind)"]
    Nav["Simplified 8-View Navigation & Progressive Disclosure"]
    PubUX["Bulk Publish & Per-Field Metadata UX"]
    StyUX["V2V Stylizer Workspace"]
    VoiceUX["Voice Studio Workspace"]
    SetupUX["Setup, Diagnostics & Resource Manager"]
  end

  subgraph API["FastAPI Backend (backend/app/api/v1)"]
    CoreAPI["Core Routers (Projects, Media, Timeline, Exports, Analysis, Health)"]
    AdaptAPI["Hardware & Resource Profile Router (Planned P14)"]
    SetupAPI["Setup & Diagnostics Router (Implemented P1)"]
    StyAPI["Stylizer Router (Implemented P7, V2V Engine P16)"]
    VoiceAPI["Voice Studio Router (Implemented P8)"]
    PipeAPI["Production Pipeline & Quality Audit Router (Implemented P9/P12)"]
    SocialAPI["Social & Bulk Publishing Router (Implemented P2-P5/P10)"]
  end

  subgraph Runtime["Unified Adaptive Runtime & Orchestration"]
    CapProbe["Capability Probe Layer (OS/CPU/RAM/GPU/FFmpeg/Envs)"]
    ExecRouter["Capability-Based Execution Router (Lite/Balanced/Performance/Custom)"]
    JobQueue["SQLite-Backed Job & Resource Scheduler (WAL + Checkpointing)"]
    QualityGate["A/V Sync, EBU R128 & Temporal Quality Audit (P12)"]
  end

  subgraph Engines["Execution Backends & Isolated Runtimes"]
    FFmpeg["System FFmpeg/FFprobe (CPU / QSV / NVENC / AMF)"]
    OpenCV["Local CPU / OpenCV / Pillow Filters (backend/.venv)"]
    LocalAI["Isolated AI Envs (envs/*: ONNX, OpenVINO, CUDA PyTorch)"]
    RemoteGPU["Optional Remote GPU Worker (Explicit Consent + TLS)"]
  end

  subgraph Persistence["Local Persistence"]
    DB["SQLite WAL (storage/db/zezedit.db, migrations 0001-0045+)"]
    Buckets["Storage Buckets (media/, proxies/, exports/, cache/, logs/)"]
  end

  UI --> API
  API --> Runtime
  Runtime --> Engines
  Runtime --> Persistence
  SocialAPI -->|"OAuth2 / Graph API"| Ext["YouTube (Verified) / Facebook & Instagram (Blocked without App Review)"]
```

### Phase 14 Consolidation Note
User-facing navigation has been consolidated so **ZEZ Stylizer**, **Voice Studio**, and **Production Studio** are no longer separate sidebar destinations. Users interact with **one** unified **Video Transformation** page (`/video-transformation`), while `backend/app/stylizer/`, `backend/app/voice_studio/`, and `backend/app/pipeline/` remain internal reusable services behind `ProductionPipelineService`.

---

## 3. Component Responsibilities

| Component | Current Implementation | Target Responsibilities (Phases 14–20) |
| :--- | :--- | :--- |
| **Capability Probe & Resource Manager** | Split across `hardware_acceleration.py` (FFmpeg encoders), `setup_service.py` (OS/Python/GPU summary), and `stylizer/hardware.py` | Unified `CapabilitySnapshot` probing OS, CPU cores/AVX, RAM, GPU VRAM/driver, FFmpeg/FFprobe, Node, `envs/*`, disk space, and verified inference providers (`CPU`, `OpenVINO`, `ONNX Runtime`, `CUDA`, `Remote GPU`). |
| **Adaptive Execution Router** | Ad-hoc per module | Evaluates `Requested Feature → Required Capabilities → Available Capabilities → Compatible Engine → Resource Limits (Lite/Balanced/Performance/Custom) → Execution`. |
| **Setup & Maintenance** | `setup.ps1`, `manifests/setup_profiles.json`, `setup_service.py` | Add `setup.bat` double-click launcher, staged `Checking → Installing → Configuring → Migrating → Verifying → Ready` lifecycle, isolated `envs/*` provisioning, and checksum-verified optional model downloads. |
| **ZEZ Stylizer (V2V)** | `backend/app/stylizer/` (job lifecycle, FFmpeg/scene preprocessing, Wan/Remote stubs) | Scalable frame-processing pipeline with `StyleRegistry`, lightweight CPU artistic filters (OpenCV/ONNX) for `Lite/Balanced`, GPU diffusion (`Wan2.1-VACE-1.3B`/`Fun-1.3B`) for `Performance`, checkpointing, temporal stabilization, and A/V remuxing. |
| **ZEZ Voice Studio** | `backend/app/voice_studio/` (`audio_prep.py` EBU R128 + RVC/Seed-VC/Demucs/pyannote adapters) | Adaptive stem/diarization/conversion routing with guaranteed original-audio fallback and voice-owner authorization enforcement. |
| **Production Pipeline & Quality Gate** | `backend/app/pipeline/` (`service.py`, `av_sync.py`, `quality_metrics.py`, `asset_lineage`) | End-to-end `Stylizer → Voice Studio → A/V Reconstruction → Quality Audit → Canonical Export → Bulk Publish` handoff. |
| **ZEZ Publish & Metadata** | `backend/app/social/` (`BulkSchedulerService`, `SocialMetadataService`, `seo_engine.py`, `quality.py`, `validators.py`) | Per-field independent metadata generation (`title`, `description`, `tags`, `thumbnail`) with separate failure/retry, edit preservation, `public` default with explicit batch confirmation, and live per-video upload progress + reconciliation. |

---

## 4. Core Data & Execution Flows

### 4.1 Capability-Based Execution Flow
1. **Request Intake:** User triggers a task (e.g., Stylize Video, Voice Convert, Export, Bulk Publish).
2. **Capability Check:** `ExecutionRouter` reads cached `CapabilitySnapshot` (TTL-bound) and active `ResourceProfile` (`Lite`, `Balanced`, `Performance`, `Custom`).
3. **Engine Selection:** Selects the highest-tier *verified* engine that fits VRAM/RAM/disk constraints.
4. **Transparent Fallback:** If preferred GPU/AI engine is unavailable, selects a verified fallback (e.g., `OpenVINO`/`ONNX` or `OpenCV` filter for supported styles) and surfaces a clear badge explaining speed/quality trade-offs, OR marks the feature `blocked` with actionable install/hardware guidance.
5. **Checkpointed Execution:** Job persists state in SQLite (`jobs`, `stylizer_jobs`, `voice_studio_jobs`, `production_pipelines`, `scheduled_publications`), writes intermediate artifacts to `storage/cache/<job_id>/`, and cleans temporary files on completion/cancellation.

### 4.2 Job Lifecycle & Failure Handling
All long-running jobs follow a uniform state machine:
`queued → preflight → running (with checkpoint_index / progress_pct) → verifying (quality_metrics) → completed`  
With explicit terminal/recoverable states:
- `paused` / `cancelled` (safe cleanup of temp frames, source media untouched).
- `failed_retryable` (transient I/O, HTTP 429, OOM → retry with lowered batch/resolution if permitted).
- `failed_terminal` (invalid input, missing required codec/license, auth revoked).
- `outcome_unknown` (for external social uploads interrupted mid-flight → must run platform reconciliation before retrying).
- **Startup Recovery:** On FastAPI boot, any job left `running` from an unexpected crash/shutdown is transitioned to `interrupted` / `reconcilable` (never silently re-executed blindly).

---

## 5. Future-Proofing & Maintainability Policies

1. **Manifest-Driven Dependencies & Models:** `manifests/setup_profiles.json` (dependencies) and `manifests/models.json` (planned P14: model ID, version, license, SHA-256, min VRAM/RAM, compatible engine adapter) decouple metadata from code.
2. **Adapter Interfaces:** `EngineAdapter` (for inference backends: `cpu_opencv`, `onnxruntime`, `openvino`, `pytorch_cuda`, `remote_gpu`) and `PlatformConnector` (for `youtube`, `facebook`, `instagram`) isolate third-party SDK churn from business logic.
3. **Cache & Temp Policy:** `storage/cache/` holds resumable frame chunks with configurable max size and LRU/age-based cleanup in `Settings & Resource Manager`; `storage/media/` and `storage/exports/` are canonical and never auto-pruned.
4. **Database Migration Policy:** Forward-only numbered SQLite migrations (`0001`–`0045+`) in `backend/migrations/`, applied transactionally on startup with automatic pre-migration backup.
5. **Logging & Diagnostics:** Structured JSON/text logs under `storage/logs/` with mandatory secret redaction (`redact_secrets`) before export or UI display.
6. **Configuration Versioning:** `.env` remains user-owned; non-secret runtime preferences (active `ResourceProfile`, concurrency caps, cache limits) live in SQLite `app_settings` with schema version tracking.
7. **Upgrade & Rollback:** `setup.ps1` / `setup.bat` supports `-Check`, `-Repair`, and `-Upgrade` without touching `.env`, `zezedit.db`, or `storage/media/`; database backup created prior to schema upgrades.
