# ZEZEdit 2.0 — Post-P3.4 Roadmap Discovery & Next Milestone Audit

**Document:** Authoritative Post-P3.4 Discovery, Requirements Audit & Next Milestone Roadmap Specification  
**Current Accepted Baseline:** **Priority 3 (P3.1–P3.4) — 100% COMPLETED, ACCEPTED & VERIFIED**  
**Project Root:** `D:\ZezEdit`  
**Date:** November 22, 2026  
**Audit Purpose:** READINESS AND ROADMAP DISCOVERY ONLY (Zero code or schema changes)  
**Readiness Verdict:** **PRIORITY 3 COMPLETE — NO OFFICIAL NEXT MILESTONE SPECIFIED IN MASTER REQUIREMENTS — FORMAL PLANNING DECISION REQUIRED**

---

## 1. Executive Summary

Following the formal acceptance and forensic verification of **P3.4 — Speed Ramping, Transform Keyframing & Motion Graphics**, this audit conducted an exhaustive investigation across all requirements specifications, architectural blueprints, audit reports, and test checklists within `D:\ZezEdit`.

The primary findings of this investigation are:

1. **Priority 3 is Fully Complete:** Every milestone specified under Priority 3 in `docs/MASTER_REQUIREMENTS.md` (**P3.1**, **P3.2**, **P3.3**, and **P3.4**) is implemented, regression-tested, verified on real video (`Visionquest.mkv`), and confirmed operational in live browser CDP sessions.
2. **P3.5 is NOT an Authoritative Milestone:** Milestone ID "P3.5" does not exist in `docs/MASTER_REQUIREMENTS.md`, `docs/feature_status.md`, or `docs/feature_test_checklist.md`. The only historical references are an off-hand deferral of animated color grading in `P3_4_READINESS.md` and an informal suggestion for an audio equalizer/SFX library in the previous turn's readiness notes.
3. **No Official Priority 4 Milestone Exists in Master Requirements:** `docs/MASTER_REQUIREMENTS.md` Section 5 ends at Priority 3 (P3.4). No subsequent priority (P4, P5) or milestone (`P4.1`) has been specified in the master document.
4. **Milestone ID Collisions in Informal Suggestions:** In `docs/reports/priority_3/NEXT_MILESTONE_READINESS.md`, two completely distinct architectural areas were both informally labeled "P4.1" ("Multi-Subject Tracking & Automated Multi-Camera Switching" vs "Production Desktop Packaging & Offline Installer"). Neither label has authoritative standing.
5. **Historical Roadmap Candidates Exist in Legacy Audits:** In older audit documents (`ZezEdit_2_0_SYSTEM_AUDIT.md`, `milestone_11_completion_report.md`, and `feature_status.md`), future work was designated as:
   - **M18 / Priority 1 (Audit):** Real Vision & Face Detection Engine (YuNet ONNX / MobileFaceNet CPU Re-ID).
   - **M19 / Priority 4 (Audit):** Performance Optimization & Hardware Acceleration (Intel QuickSync / NVIDIA NVENC).
   - **M20 / Priority 5 (Audit):** Production Desktop Packaging & Offline Installer (Electron / Tauri Distribution).
6. **Verdict:** Development cannot proceed into an assumed "P3.5" or "P4.1" without an authoritative stakeholder decision to define the scope and numbering of the next phase.

---

## 2. Current Completed Milestone Status

All historical and modernization priorities through Priority 3 have achieved 100% completion and verification:

| Priority Phase | Milestone Scope | Core Capabilities | Quality Gate Status | Verification Report |
|---|---|---|---|---|
| **Priority 0** | P0.1 – P0.9 | Windows release hardening, launcher reliability, job state machine, single-port serving, DB integrity, restart persistence | 359/359 backend passed, 120/120 frontend passed, 0 TS errors | `docs/reports/priority_0/` |
| **Priority 1** | P1.1 – P1.9 | Bounded large streaming ingestion, upload progress, retry recovery, file validation, media library, relinking, deduplication, storage quotas | 412/412 backend passed, 158/158 frontend passed, 0 TS errors | `docs/reports/priority_1/` |
| **Priority 2** | P2.1 – P2.8 | AI video analysis, multimodal highlight discovery, smart reframing, interactive timeline, conversational AI editor, Character Studio, modern export pipeline, settings & diagnostics | 125 backend passed, 202 frontend passed, 0 TS errors | `docs/reports/priority_2/` |
| **Priority 3** | **P3.1** | Multi-track audio mixing, track gain, pan, solo/mute precedence, sidechain ducking, audio waveforms | 7/7 backend passed, 6/6 frontend passed | `P3_1_AUDIO_MIXING_VERIFICATION.md` |
| **Priority 3** | **P3.2** | Word-level timing conditioning, dynamic ASS karaoke subtitles, Subtitle Styler Inspector, live canvas karaoke overlay | 16/16 backend passed, 7/7 frontend passed | `P3_2_CAPTIONS_VERIFICATION.md` |
| **Priority 3** | **P3.3** | Clip transitions (`xfade`), audio crossfades (`acrossfade`), color grading presets, visual filters, CSS canvas filter preview | 9/9 backend passed, 4/4 frontend passed | `P3_3_TRANSITIONS_EFFECTS_VERIFICATION.md` |
| **Priority 3** | **P3.4** | Piecewise speed ramping (`setpts`, `atempo`), spatial transform keyframing (pan & zoom with easing), libass animated lower thirds | 9/9 backend passed, 5/5 frontend passed | `P3_4_VERIFICATION.md` |

---

## 3. Authoritative Roadmap References

An exhaustive scan across all repository documentation yielded the following findings regarding future roadmaps:

### 3.1 `docs/MASTER_REQUIREMENTS.md` (Authoritative Specification)
- **Status:** **Authoritative Master Document (v2.0.0-alpha.1).**
- **Section 3 (Core Functional Modules A–J):** Defines Modules A through J. All modules currently have production-grade implementations.
- **Section 5 (Planned Milestone Sequence):**
  - Documents Priority 0 (P0.1–P0.9).
  - Documents Priority 1 (P1.1–P1.9).
  - Documents Priority 2 (P2.1–P2.8).
  - Documents Priority 3 (P3.1–P3.4).
  - **Findings:** Section 5 terminates immediately after Milestone P3.4 (line 678). There is **no Priority 4**, **no P3.5**, and **no future milestone text** in the master specification.

### 3.2 `docs/feature_status.md` (Feature Status Tracker)
- **Status:** **Active Tracking Document.**
- **Planned Milestones Table (Lines 927–935):**
  - `M14`: Interactive Reframing Review, Draggable Crop Canvas & Keyframe Diamonds (`ZEZ-050`–`054`) — *Implemented across P2.3 and P3.4.*
  - `M15`: System Alerts, Resource Monitoring, In-App Documentation & AI Version Drawer — *Implemented in M17, M19, P2.8.*
  - `M16`: Timeline Advanced Multi-Track Audio Mixing, Ducking & Karaoke Captions — *Implemented in P3.1 and P3.2.*
  - `M17`: Full Regression Test Parity — *Exceeded (400+ backend, 200+ frontend tests).*
  - `M18`: Real Vision & Face Detection Engine (YuNet ONNX / MobileFaceNet CPU Re-ID) — **PLANNED**.
  - `M19`: Performance Optimization & Hardware Acceleration (QuickSync / NVENC Presets) — **PLANNED**.
  - `M20`: Production Desktop Packaging & Offline Installer (Electron / Tauri Distribution) — **PLANNED**.

### 3.3 `docs/audit/ZezEdit_2_0_SYSTEM_AUDIT.md` (Historical System Audit)
- **Status:** **Architectural Assessment Document.**
- **Section G (Recommended Next Five Corrective Milestones):**
  - Priority 1: Milestone 12 — Real Vision & Face Detection Engine.
  - Priority 2: Milestone 13 — Conversational LLM Editor Integration. *(Implemented in P2.5).*
  - Priority 3: Milestone 14 — Timeline Multi-Track Advanced Editing & Ripple Operations. *(Implemented in P3.1).*
  - **Priority 4: Milestone 15 — Performance Optimization & Hardware Acceleration** (NVIDIA NVENC / Intel QuickSync encoding presets, adaptive polling, client memory optimizations).
  - **Priority 5: Milestone 16 — Production Desktop Packaging & Offline Installer** (Electron / Tauri Windows 11 packaging, bundled Faster-Whisper models and YuNet ONNX weights for 100% offline installation).

### 3.4 `docs/reports/milestone_11_completion_report.md`
- **Section 11 (Recommended Next Five Milestones):**
  - Milestone 12: Integrated Audio Mixing, Ducking & Voice Isolation *(Implemented in P3.1).*
  - Milestone 13: Caption Style Preset Designer & Karaoke *(Implemented in P3.2).*
  - **Milestone 14: Multi-Camera Angle Switching & Speaker Auto-Director** (Automated layout switching between wide shots and speaker close-ups for podcasts; dynamic picture-in-picture and side-by-side vertical splits).
  - Milestone 15: Timeline Transitions & Hardware Acceleration *(Partially implemented in P3.3).*
  - Milestone 16: Cloud Export Presets, Batch Rendering Queue & Webhook Integrations *(Batch export implemented in P2.7).*

---

## 4. Official Next Milestone: Existence Verdict

| Question | Verdict | Authoritative Evidence |
|---|---|---|
| Is Priority 3 fully complete? | **YES** | `docs/MASTER_REQUIREMENTS.md` Section 5 ends at P3.4; all 4 milestones verified in `P3_1` through `P3_4` verification reports. |
| Is P3.5 officially defined? | **NO** | Zero entries in `MASTER_REQUIREMENTS.md`, `feature_status.md`, or `feature_test_checklist.md`. |
| Is Priority 4 officially defined? | **NO** | No "Priority 4" section exists in `MASTER_REQUIREMENTS.md`. Historical audit documents used a legacy numbering scheme ("Priority 4: Milestone 15"). |
| Does an authoritative next milestone exist? | **NO** | **A roadmap planning decision is required.** |

---

## 5. Audit of Proposed Candidate: "P3.5 — Audio Equalization, Noise Reduction & Sound FX Library"

### 5.1 Origin & Authority
- **Origin:** Proposed informally in `docs/reports/priority_3/NEXT_MILESTONE_READINESS.md` as "Option A".
- **Authority:** **Zero Authoritative Requirement Reference.** Neither `MASTER_REQUIREMENTS.md` nor `feature_status.md` requires audio equalization, noise reduction filters, or a sound effects library.
- **Related Deferral:** `P3_4_READINESS.md` Section 5.2 mentioned deferring "Animated Color Grading & Effects" to "P3.5 / ADVANCED SCOPE". This is distinct from an audio EQ/SFX milestone.

### 5.2 Existing Audio Architecture Baseline
- `backend/app/services/timeline_renderer.py`:
  - Channel-safe stereo conditioning: `aresample=48000,aformat=channel_layouts=stereo`.
  - Track fader gain: `volume={gain}` ($0.0 \dots 2.0$).
  - Stereo balance: `pan=stereo|c0=...|c1=...` ($-1.0 \dots 1.0$).
  - Boundary fades: `afade=t=in:...` and `afade=t=out:...`.
  - Clip crossfades: `acrossfade`.
  - Sidechain ducking: `asplit` + `sidechaincompress` triggered by dialogue tracks.
  - Master loudness: `loudnorm=I=-14:TP=-1.5:LRA=11` (EBU R128).
  - Speed retiming: `atempo` chaining ($0.1\text{x} \dots 8.0\text{x}$).
- `backend/app/services/audio_waveform_service.py`: 8kHz mono PCM extraction with zlib peak caching in `audio_waveform_cache`.

### 5.3 Technical Assessment of Proposed Scope
1. **Multi-Band Parametric Equalization:**
   - *FFmpeg Capabilities:* High compatibility via `equalizer=f=...:width_type=q:w=...:g=...` or `superequalizer`. Compiles cleanly into clip audio filter chains.
   - *Preview Challenge:* Browser preview requires Web Audio API `BiquadFilterNode` chains in `TimelineEditor.tsx` to match FFmpeg render output without pre-rendering.
2. **Noise Reduction (`afftdn`):**
   - *FFmpeg Capabilities:* `afftdn=nr=12:nf=-50` provides fast FFT spectral denoising (~30x–60x real-time on CPU).
   - *Constraint:* Deep neural stem separation (e.g. Demucs / DeepFilterNet) violates the i3-1220P CPU performance constraint.
3. **Sound FX Library:**
   - *Missing Infrastructure:* ZEZEdit currently has no bundled royalty-free sound effects on disk. Seeding audio assets would require curating, packaging, and managing storage for audio files.
4. **Conclusion on P3.5:** While technically feasible and low-risk, it is an incremental audio refinement rather than a major product pillar. It should not be labeled an official milestone unless formally adopted into `MASTER_REQUIREMENTS.md`.

---

## 6. Audit of Proposed Priority 4 Candidates

### 6.1 Candidate 1: Multi-Subject Tracking & Automated Multi-Camera Switching (Informally "P4.1 Option B")
- **Origin:** Suggested in `milestone_11_completion_report.md` (Milestone 14) and proposed as "Option B" in `NEXT_MILESTONE_READINESS.md`.
- **Scope:** Automated angle switching between wide shots and speaker closeups (for podcasts/interviews), split-screen (top/bottom portrait) multi-box composition.
- **Existing Architecture:**
  - `backend/app/services/subject_tracker.py`: OpenCV YCrCb skin chroma, Haar cascades, and TrackerMIL.
  - `backend/app/services/reframing_service.py`: Framing modes (`primary_subject`, `two_person`, `group`, `action_object`, `pinned_subject_id`).
  - `backend/app/services/character_service.py`: Character Extraction Studio (P2.6) with candidate clustering, screen time estimates, and confirmed profiles.
- **Technical & Hardware Risks (CRITICAL):**
  - *Active Speaker Diarization:* True multi-camera switching requires knowing *who* is speaking at each millisecond. State-of-the-art neural AV speaker diarization models (TalkNet, PyAnnote) require CUDA GPUs and fail the CPU-only baseline constraint (`MASTER_REQUIREMENTS.md` Section 2: Intel Core i3-1220P, zero mandatory GPU).
  - *Heuristic Speaker Fallback:* Attempting to correlate Whisper transcript speech turns with face bounding box mouth movement via CPU OpenCV heuristics is historically noisy and prone to jittery false cuts.
  - *Split-Screen Feasibility:* Fixed dual-box vertical split-screen (Top Box: Speaker 1, Bottom Box: Speaker 2) using P2.6 character coordinates is feasible on CPU via FFmpeg `vstack` / `overlay`.

### 6.2 Candidate 2: Production Desktop Packaging & Offline Installer (Informally "P4.1 Option C")
- **Origin:** Listed in `docs/feature_status.md` (`M20`), `docs/audit/ZezEdit_2_0_SYSTEM_AUDIT.md` (`Priority 5: Milestone 16`), and `docs/reconstruction/RESTORATION_ROADMAP.md` (`Phase 6: Milestone 18`).
- **Scope:** Standalone Windows 11 desktop distribution (Electron or Tauri wrapper), offline model bundling (Faster-Whisper int8 models, OpenCV cascades), bundled FFmpeg/FFprobe binaries, and single-click Windows installer (Inno Setup / NSIS).
- **Existing Architecture:**
  - `Session 24` & `P0.8`: Single-port FastAPI production serving hosting Vite SPA bundle (`frontend/dist`) on `http://127.0.0.1:8000`.
  - `P0.7`: Windows launcher scripts (`Start-ZEZEdit.bat`, `Start-ZEZEdit.ps1`, `Stop-ZEZEdit.bat`, `Stop-ZEZEdit.ps1`) with structured PID tracking.
  - `P2.8`: Subsystem diagnostics, FFmpeg/FFprobe inspection, SQLite PRAGMA health probes.
- **Technical Assessment:**
  - *Algorithmic Risk:* Zero. No core rendering or timeline algorithms are modified.
  - *Packaging Challenge:* Bundling Python 3.11 with large wheels (PyTorch, ctranslate2, OpenCV, FastAPI) creates a 2–3 GB bundle. A lightweight Tauri or Electron shell wrapping the local uvicorn process is cleaner than freezing Python into a single binary.
  - *Value:* High commercial and user-facing value: transforms a developer-oriented repository into an installable desktop product.

### 6.3 Candidate 3: Hardware Acceleration & Performance Optimization (Historical "Priority 4: Milestone 15" / "M19")
- **Origin:** Authoritatively documented in `docs/audit/ZezEdit_2_0_SYSTEM_AUDIT.md` Section G as **Priority 4: Milestone 15** and in `docs/feature_status.md` line 934 as **M19**.
- **Scope:**
  - Intel QuickSync (`h264_qsv`) and NVIDIA NVENC (`h264_nvenc`) encoding presets in `timeline_renderer.py` and `export_service.py` with automatic, defensive fallback to CPU `libx264`.
  - Adaptive progress polling and client-side memory optimizations.
  - Multi-threaded proxy generation.
- **Existing Architecture:**
  - `P2.8` Diagnostics already inspects host hardware and probes FFmpeg for `h264_qsv`, `h264_nvenc`, and `h264_amf`.
  - The rendering pipeline currently defaults strictly to CPU `libx264`.
- **Technical Assessment:**
  - *Risk:* Low. If hardware encoders fail or drivers are missing, the pipeline falls back seamlessly to CPU `libx264`.
  - *Alignment:* Direct match for historical Priority 4 documentation.

---

## 7. Duplicate and Conflicting Milestone IDs

| Conflicting Identifier | Documents Where Found | Conflict Description | Recommended Resolution |
|---|---|---|---|
| **P4.1** | `docs/reports/priority_3/NEXT_MILESTONE_READINESS.md` | Assigned simultaneously to "Multi-Subject Tracking & Multi-Camera" AND "Desktop Packaging & Offline Installer". | Discard both ad-hoc labels. Assign official IDs only when scope is adopted into `MASTER_REQUIREMENTS.md`. |
| **P3.5** | `P3_4_READINESS.md`, `NEXT_MILESTONE_READINESS.md` | In `P3_4_READINESS.md`, refers to deferred animated color grading. In `NEXT_MILESTONE_READINESS.md`, refers to an Audio Equalizer and SFX library. | Acknowledge as an unapproved candidate. Priority 3 ends at P3.4. |
| **Milestone 14 / Priority 3 / Priority 4** | `ZezEdit_2_0_SYSTEM_AUDIT.md`, `milestone_11_completion_report.md` | Legacy audits numbered milestones M12–M16 across conflicting priority tiers. | Superseded by modern `P0`, `P1`, `P2`, `P3` conventions. |

---

## 8. Current Technical Baseline & Dependencies

### 8.1 Completed Baseline
- **Database:** Schema migration `0031` applied; 0 integrity errors, 0 foreign key violations.
- **Rendering:** 15-stage export pipeline, multi-target batching (P2.7), 10-criteria output validation gate, multi-track audio ducking (P3.1), hardburned ASS subtitles (P3.2), clip transitions & color grading (P3.3), piecewise speed ramping & spatial keyframing (P3.4).
- **Frontend:** Single-page application served via FastAPI on port 8000; real-time timeline editor with multi-track lanes, audio waveforms, transition markers, keyframe diamonds, and inspector drawers.
- **Media Safety:** Source asset `D:\videos\Visionquest.mkv` verified byte-identical (SHA-256: `3d8cd506f5dc15d05c4372fe510192c4c652c365a8a9749b9f1b833c8c5c828a`).

### 8.2 Technical Debt & Known Limitations
1. **CPU Rendering Duration on Long Sequences:** While FFmpeg encoding is stable, rendering complex multi-filter chains (`setpts` + `scale` + `overlay` + `eq` + `xfade` + `ass`) on an Intel Core i3-1220P CPU runs at approximately $0.8\text{x}$–$1.2\text{x}$ real-time. Hardware acceleration presets (Intel QuickSync) would significantly accelerate render passes.
2. **Launch Mechanism:** The application currently requires running `Start-ZEZEdit.bat` or `Start-ZEZEdit.ps1` from a console, rather than launching as a standard Windows desktop application with an app icon.
3. **Audio Previews in Timeline Canvas:** While visual filters (`CSS filter`) and transforms (`CSS transform`) have live canvas preview in `TimelineEditor.tsx`, audio effects (such as EQ or ducking) can only be heard after rendering, as Web Audio API filter graphs are not bound to timeline playback.

---

## 9. Recommended Next Implementation Sequence

Because no authoritative next milestone is specified in `docs/MASTER_REQUIREMENTS.md`, the repository roadmap requires a formal planning decision.

Three coherent roadmap options are presented for user selection:

```mermaid
flowchart TD
    Current["Current Baseline: Priority 3 (P3.1–P3.4 Accepted)"] --> Choice{"Roadmap Planning Decision"}
    
    Choice -->|"Path 1: Hardware & Performance"| P4_Perf["Priority 4: Performance & Hardware Acceleration (M19 / SysAudit P4)<br/>- Intel QuickSync & NVENC encoding presets<br/>- CPU fallback preservation<br/>- Adaptive polling & thread tuning"]
    
    Choice -->|"Path 2: Desktop Distribution"| P4_Pack["Priority 4: Production Desktop Packaging (M20 / SysAudit P5)<br/>- Tauri / Electron Windows shell<br/>- Bundled offline Whisper models & FFmpeg<br/>- One-click Windows installer (NSIS)"]
    
    Choice -->|"Path 3: Timeline Audio Polish"| P3_Audio["Milestone P3.5: Audio Equalization & Sound Design<br/>- Parametric 3-band/5-band EQ<br/>- Spectral noise reduction (afftdn)<br/>- Bundled sound effects library"]
```

### Path 1: Priority 4 — Performance Optimization & Hardware Acceleration (Recommended for Production Efficiency)
- **Roadmap Precedent:** Directly fulfills **Priority 4: Milestone 15** from `docs/audit/ZezEdit_2_0_SYSTEM_AUDIT.md` and **M19** from `docs/feature_status.md`.
- **Objective:** Add optional Intel QuickSync (`h264_qsv`) and NVIDIA NVENC (`h264_nvenc`) encoding pipelines to `timeline_renderer.py` and `export_service.py` while strictly safeguarding the CPU `libx264` baseline.
- **User Value:** Reduces 1080p export rendering times from 85s down to 15–20s on machines with integrated Intel UHD or discrete GPUs.

### Path 2: Priority 4 — Production Desktop Packaging & Offline Installer (Recommended for Release Hardening)
- **Roadmap Precedent:** Fulfills **Priority 5: Milestone 16** from `docs/audit/ZezEdit_2_0_SYSTEM_AUDIT.md` and **M20** from `docs/feature_status.md`.
- **Objective:** Package ZEZEdit 2.0 into an installable Windows desktop application (Tauri wrapper), bundling the local server, offline Faster-Whisper weights, and FFmpeg binaries.
- **User Value:** Delivers a true standalone commercial desktop app that runs without terminal commands or developer tools.

### Path 3: Milestone P3.5 — Audio Equalization, Noise Reduction & Sound FX Library (Timeline Polish)
- **Roadmap Precedent:** Extends Module F / Module I as suggested in `NEXT_MILESTONE_READINESS.md`.
- **Objective:** Add parametric EQ, spectral denoising (`afftdn`), and a curated sound effects browser to the timeline.
- **User Value:** Polishes timeline audio editing to commercial DAW standards.

---

## 10. Readiness Verdict

1. **Current Milestone (P3.4):** **ACCEPTED, FULLY VERIFIED & CLOSED.**
2. **Priority 3 Status:** **100% COMPLETE (P3.1, P3.2, P3.3, P3.4 verified).**
3. **Authoritative Next Milestone:** **NONE DEFINED IN MASTER REQUIREMENTS.**
4. **Action Required:** Product stakeholder / user must select the strategic roadmap path (Path 1: Hardware Acceleration, Path 2: Desktop Packaging, or Path 3: Timeline Audio Polish) to authorize the creation of official milestone requirements.

---

## 11. Evidence & Audit Limitations

- **Search Scope:** Recursively scanned all markdown documentation in `docs/` (`architecture/`, `audit/`, `reconstruction/`, `reports/`) and source code in `backend/` and `frontend/src/`.
- **Media Preservation:** `D:\videos\Visionquest.mkv` confirmed intact (SHA-256: `3d8cd506f5dc15d05c4372fe510192c4c652c365a8a9749b9f1b833c8c5c828a`).
- **Code & Database Preservation:** Zero application source files, tests, database migrations, or SQLite tables were created, modified, or deleted during this discovery audit.
