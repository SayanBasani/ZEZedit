# ZEZEdit 2.0 — Next Milestone Readiness Assessment: Milestone P2.8

**Document:** Authoritative Next Milestone Specification & Readiness Report  
**Next Milestone ID:** **P2.8**  
**Official Title:** **Settings, System Diagnostics, Model Management & Production Readiness (Module J)**  
**Parent Section:** Priority 2 — AI Video Analysis & Intelligence Foundation  
**Project Root:** `D:\ZezEdit`  
**Date:** 2026-11-21  
**Readiness Verdict:** **READY**  

---

## 1. Roadmap Context & Milestone Sequence

Following the acceptance, verification, and documentation updates for **P2.7 (Rendering & Export Pipeline Modernization / Module I)**, the full Priority 2 roadmap status is as follows:

| Milestone ID | Module | Title | Status |
|---|---|---|---|
| **P2.1** | Module C | AI Video Analysis Foundation & Intelligence Pipeline | **ACCEPTED & VERIFIED** |
| **P2.2** | Module D | Multimodal Highlight Discovery & Candidate Ranking | **ACCEPTED & VERIFIED** |
| **P2.3** | Module E | Smart Reframing, Subject Tracking & Portrait Composition | **ACCEPTED & VERIFIED** |
| **P2.4** | Module F | Interactive Timeline & Clip Sequencing Editor | **ACCEPTED & VERIFIED** |
| **P2.5** | Module G | Conversational AI Video Editor & Script-to-Timeline Assembly | **ACCEPTED & VERIFIED** |
| **P2.6** | Module H | Character Extraction Studio & Persistent Character Library | **ACCEPTED & VERIFIED** |
| **P2.7** | Module I | Rendering & Export Pipeline Modernization | **ACCEPTED & VERIFIED** |
| **P2.8** | **Module J** | **Settings, System Diagnostics, Model Management & Production Readiness** | **NEXT MILESTONE (READY)** |

---

## 2. Milestone P2.8 Scope & Authoritative Requirements

As defined in `docs/MASTER_REQUIREMENTS.md` (Section 3, Module J and Section 4 Mandatory Data Protection & Reliability Rules), Module J governs application configuration, hardware limits, diagnostics, local AI model management, and system resilience.

### Core Functional Capabilities Required:

1. **Authoritative Ollama Model Inventory & Tag Synchronization:**
   - Query local Ollama daemon dynamically via `GET /api/tags` with strict timeout handling (2.0s).
   - Never rely on hardcoded model lists or stale cache without fallback (learned from historical `BUG-08A-7` and M13M.8).
   - Display real model metadata: family, format, parameter size, quantization level, digest, and modified timestamp.
   - Graceful fallback: when Ollama daemon is unreachable or offline, present clear offline status without crashing or blocking settings access.

2. **Asynchronous Non-Blocking Model Pull & Progress Streaming:**
   - Support pulling required multimodal vision models (e.g., `llava:7b`, `minicpm-v`, `llama3.2-vision`) and text reasoning models via `POST /api/pull` (learned from `BUG-08A-8`).
   - Non-blocking architecture: initial pull request initiates background job returning HTTP 202 (`Accepted`) with tracked `job_id`.
   - Streaming/polling status reporting: live progress reporting bytes downloaded, total bytes, layer digest, and pull status (`downloading`, `verifying`, `done`).
   - Pull cancellation & safety: allows user to cancel an in-flight pull, safely unlinking incomplete blobs.

3. **Comprehensive Hardware & Environment Diagnostics:**
   - FFmpeg and FFprobe binary verification: path detection, version string, acceleration capability flags (e.g. `libx264`, `aac`, NVENC/QSV probe).
   - CPU and memory utilization diagnostics: real-time CPU thread count, host RAM total/available, and configured process worker boundaries.
   - Storage utilization inventory: complete category breakdown across all managed storage directories (`media/`, `proxies/`, `thumbnails/`, `analysis/`, `characters/`, `timelines/`, `shorts/`, `exports/`, `temp/`, `backups/`).
   - SQLite PRAGMA verification: automated checks for `PRAGMA integrity_check`, `PRAGMA foreign_key_check`, WAL journal mode, and row counts across all system tables.

4. **Settings Management & Defensive Configuration Bounds:**
   - User configuration persistence in SQLite (`app_settings`): default aspect ratio, default creative profile, auto-analysis toggle, storage limits, and model routing preferences.
   - Safe bounds validation: enforce strict schema validation on all configuration updates preventing invalid values (e.g. negative thread counts, unapproved directories).
   - Non-destructive backup & restore: one-click SQLite snapshot backup creation, backup integrity validation, and pre-restore automatic safety checkpointing.

5. **Integrated Frontend Diagnostics & Settings Workspace:**
   - Enhance `SettingsManager.tsx` and `AIProviderManager.tsx`:
     * Model Management tab / drawer: live model catalog, download/pull modal with real progress bar, active model selector.
     * System Diagnostics tab: interactive status checks for binaries, database, hardware, and active background workers.
     * Storage breakdown visualizer: disk usage by category with one-click safe cache cleaning preview.

---

## 3. Current Baseline & Reusable Architecture

| Subsystem | Existing Asset | P2.8 Reusability & Extension Required |
|---|---|---|
| **Ollama Client** | `backend/app/integrations/ollama.py` | Already supports `probe_health()`, `generate()`; add `get_tags()` and `pull_model()` with progress stream |
| **Settings Service** | `backend/app/services/settings_service.py` | Persists core settings in SQLite; add model preferences & hardware constraint validation |
| **Storage Diagnostics** | `backend/app/services/storage.py` | `get_storage_breakdown()` exists; ensure all 11 subdirectories are accurately measured |
| **Backup Service** | `backend/app/services/backup_service.py` | Full SQLite backup, verify, restore, and PRAGMA diagnostic inspection already implemented |
| **Health API** | `backend/app/api/v1/health.py` | Probes DB, storage, binaries, Ollama; expose as unified diagnostic DTO |
| **AI Providers API** | `backend/app/api/v1/ai_providers.py` | Exposes provider status and latency; extend with pull endpoint and model deletion |
| **Frontend Settings** | `frontend/src/features/settings/SettingsManager.tsx` | Tabbed settings UI; integrate enhanced model management and system telemetry |

---

## 4. Acceptance Criteria & Quality Gates for P2.8

1. **Schema Integrity:**
   - Schema version advances cleanly if any migration is required (Migration 0027); `PRAGMA integrity_check = ['ok']`, `PRAGMA foreign_key_check = []`.
2. **Authoritative Ollama Inventory:**
   - `GET /api/v1/ai-providers/ollama/models` queries Ollama `/api/tags` directly and returns real installed models, handling offline states gracefully.
3. **Async Model Pull & Cancellation:**
   - `POST /api/v1/ai-providers/ollama/pull` dispatches non-blocking pull job; progress poll endpoint reports percentage; cancellation cleanly terminates pull.
4. **Hardware & Subsystem Diagnostics:**
   - `GET /api/v1/health/diagnostics` returns unified diagnostics covering CPU, RAM, disk breakdown across 11 categories, binary versions, and DB health.
5. **Quality Gates:**
   - Dedicated P2.8 backend Pytest suite passes 100%.
   - Dedicated P2.8 frontend Vitest suite passes 100%.
   - Full priority backend test suite passes with zero regressions.
   - Full frontend test suite passes (>198 tests).
   - TypeScript compiles cleanly with 0 errors (`npx tsc --noEmit`).
   - Clean Vite production build (`npm run build`).
   - Real browser CDP live acceptance verification.
