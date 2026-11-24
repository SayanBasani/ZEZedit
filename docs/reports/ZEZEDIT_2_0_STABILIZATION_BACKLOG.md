# ZEZEdit 2.0 — Prioritized Stabilization Backlog

**Project Root:** `D:\ZezEdit`  
**Document Purpose:** Prioritized inventory of stabilization items, test suite enhancements, diagnostic refinements, and error-handling improvements for the existing ZEZEdit 2.0 product.  
**Strict Scope Boundary:** **EXISTING-PRODUCT STABILIZATION ONLY.** Strictly excludes new product features, desktop packaging (Electron/Tauri), or roadmap expansions.  
**Date:** 2026-11-22  
**Baseline Test Status:** 257/258 Backend Passing (1 skipped), 229/229 Frontend Passing, 1603 Vite Modules Transformed Cleanly (0 errors).  

---

## 1. Backlog Overview & Prioritization Methodology

This backlog captures maintenance items, resilience enhancements, and edge-case defenses identified during the Post-P4.1 system-wide audit and requirements reconciliation.

### Severity Definitions:
- **Critical:** Data corruption, source media alteration, security/path traversal vulnerabilities, unhandled crash loops, or broken database migrations. *(Current count: 0)*
- **High:** Primary workflow blockers, broken core features, or reproducible test failures in production paths. *(Current count: 0)*
- **Medium:** Test suite database isolation, transparency of heuristic fallbacks, and diagnostic logging improvements that enhance long-term maintainability.
- **Low:** Non-critical UI polish, log noise suppression during connection cancellations, and boundary clamping on custom styling inputs.

---

## 2. Summary Backlog Table

| ID | Module / Area | Severity | Status | Title | Affected Files | Estimated Complexity |
|---|---|---|---|---|---|---|
| **STAB-MED-01** | Module I (Rendering & Export) | **Medium** | **RESOLVED & VERIFIED** | Benchmark Test Database Isolation | `backend/app/db/connection.py`<br>`backend/tests/conftest.py`<br>`backend/tests/run_real_p4_1_hybrid_renders.py` | Low |
| **STAB-MED-02** | Module C & J (Analysis & Diagnostics) | **Medium** | **RESOLVED & VERIFIED** | Offline Ollama UX Status & Fallback Indicator | `backend/app/schemas/core.py`<br>`backend/app/api/v1/ai_providers.py`<br>`frontend/src/features/providers/AIProviderManager.tsx` | Low |
| **STAB-MED-03** | Module E (Smart Reframing) | **Medium** | **RESOLVED & VERIFIED** | Headless OpenCV Saliency Status Telemetry | `backend/app/core/logging.py`<br>`backend/app/services/subject_tracker.py` | Low |
| **STAB-LOW-01** | Module B (Media & Streaming) | **Low** | **RESOLVED & VERIFIED** | Suppress ClientDisconnect Log Noise on Cancelled Uploads | `backend/app/core/errors.py`<br>`backend/app/api/v1/media.py`<br>`backend/app/services/media_pipeline.py` | Low |
| **STAB-LOW-02** | Module F & I (Captions & Subtitles) | **Low** | **RESOLVED & VERIFIED** | Clamp Custom Subtitle Font Scaling Boundaries | `backend/app/models/timeline.py`<br>`backend/app/models/export.py`<br>`backend/app/services/caption_engine.py`<br>`frontend/src/features/timeline/TimelineEditor.tsx` | Low |
| **STAB-LOW-03** | Module J (Settings & Storage) | **Low** | **RESOLVED & VERIFIED** | Storage Breakdown Scan Request Debounce & Cache | `backend/app/services/storage.py`<br>`backend/app/api/v1/settings.py`<br>`backend/app/api/v1/maintenance.py`<br>`frontend/src/features/settings/SettingsManager.tsx` | Low |

---

## 3. Detailed Backlog Items

### STAB-MED-01: Benchmark Test Database Isolation
- **Category:** Testing Infrastructure & Database Integrity
- **Severity:** **Medium**
- **Status:** **RESOLVED & VERIFIED (Stabilization Pass 1)**
- **Resolution:** Added `ProductionDatabaseAccessDeniedError` protective check in `backend/app/db/connection.py`, normalized paths in `hardware_acceleration.py`, established session-scoped isolated storage fixtures in `backend/tests/conftest.py`, and added isolated db routing to `backend/tests/run_real_p4_1_hybrid_renders.py`. Verified with 5/5 regression tests in `test_p4_1_test_database_isolation.py`.

---

### STAB-MED-02: Offline Ollama UX Status & Fallback Indicator
- **Category:** Analysis Engine & User Experience Transparency
- **Severity:** **Medium**
- **Status:** **RESOLVED & VERIFIED (Stabilization Pass 1)**
- **Resolution:** Extended `AIProviderDTO`, `OllamaHealth`, and provider routes to distinctly categorize connection failures (`daemon_unavailable`, `model_unavailable`, `request_failed`), transparently report processing paths (`deterministic_v2 (CPU)`), and honest AI coverage metrics in `analysis_pipeline.py`. Updated frontend provider card and video dashboard tab 8. Verified with 8/8 regression tests in `test_p4_1_ollama_offline_visibility.py`.

---

### STAB-MED-03: Headless OpenCV Saliency Status Telemetry
- **Category:** Subject Tracking & System Diagnostics
- **Severity:** **Medium**
- **Status:** **RESOLVED & VERIFIED (Stabilization Pass 1)**
- **Resolution:** Configured centralized OpenCV C++ logging level to `WARNING` via `cv2.utils.logging.setLogLevel` and environment flags in `backend/app/core/logging.py`, reduced tracker noise to `debug`, and added explicit structured warnings on corrupted frame decode attempts in `subject_tracker.py` and `character_service.py`. Verified with 4/4 regression tests in `test_p4_1_headless_opencv_logging.py`.

---

### STAB-LOW-01: Suppress ClientDisconnect Log Noise on Cancelled Uploads
- **Category:** API & Transport Logging
- **Severity:** **Low**
- **Status:** **RESOLVED & VERIFIED (Stabilization Pass 2)**
- **Resolution:** Added `ClientDisconnect` handler in `backend/app/core/errors.py` returning HTTP 499 and logging cleanly at `INFO` level. Cleaned up `.uploading` and target paths in `backend/app/services/media_pipeline.py`. Handled disconnects gracefully in `backend/app/api/v1/media.py`. Verified with 6/6 regression tests in `test_p4_1_upload_disconnect_noise.py`.

---

### STAB-LOW-02: Clamp Custom Subtitle Font Scaling Boundaries
- **Category:** Subtitle Rendering & Visual Defenses
- **Severity:** **Low**
- **Status:** **RESOLVED & VERIFIED (Stabilization Pass 2)**
- **Resolution:** Defined `MIN_SUBTITLE_FONT_SIZE = 12` and `MAX_SUBTITLE_FONT_SIZE = 72` with `clamp_font_size` helper in `backend/app/models/timeline.py` and `backend/app/models/export.py`. Added boundary clamping in `CaptionEngine` ASS generation methods (`caption_engine.py`). Clamped UI sliders in `TimelineEditor.tsx` and `ExportStudio.tsx`. Verified with 7/7 regression tests in `test_p4_1_subtitle_font_clamping.py`.

---

### STAB-LOW-03: Storage Breakdown Scan Request Debounce
- **Category:** Settings UI & Storage Management
- **Severity:** **Low**
- **Status:** **RESOLVED & VERIFIED (Stabilization Pass 2)**
- **Resolution:** Implemented thread-safe `StorageScanCache` with `threading.RLock()` and decoupled condition variables in `backend/app/services/storage.py`, providing a 5-second TTL cache and in-flight request deduplication. Supported `?force=true` query parameter across maintenance and settings API routes, and wired manual refresh in `SettingsManager.tsx`. Added automatic cache invalidation on media mutations. Verified with 7/7 regression tests in `test_p4_1_storage_scan_debounce.py`.

---

## 4. Implementation Sequencing & Guardrails

When authorized to address items from this stabilization backlog:
1. **Zero Feature Creep:** Implementations must strictly address the specified stabilization item without introducing new settings, routes, or UI components.
2. **Regression Assertion:** Each correction must be validated against existing test suites (`pytest` and `vitest`), ensuring zero regressions.
3. **Database Invariance:** None of the stabilization items require schema changes or database migrations.
4. **Stop Gate:** Address backlog items in isolated passes and await authorization after each verification step.
