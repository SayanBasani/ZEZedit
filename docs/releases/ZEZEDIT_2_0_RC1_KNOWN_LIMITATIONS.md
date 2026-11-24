# ZEZEdit 2.0 — Release Candidate 1 (RC1) Known Limitations

**Release Candidate:** ZEZEdit 2.0 RC1  
**Document Purpose:** Authoritative record of genuine technical limitations established during the Release Readiness Audit, clearly distinguished from untested capabilities.  
**Baseline Verification:** `docs/reports/ZEZEDIT_2_0_FINAL_RELEASE_READINESS_AUDIT.md`

---

## 1. Genuine Technical Limitations Established by Verification

The following limitations have been empirically verified on the reference target environment (Windows 11, Intel Core i3-1220P, ~20GB RAM, Intel UHD Graphics 620):

### 1.1 Hardware Encoding Limitations
- **No AV1 Hardware Acceleration on Intel UHD Graphics 620:**
  - The host's integrated GPU supports Intel QuickSync for H.264 (`h264_qsv`) and HEVC/H.265 (`hevc_qsv`), but does not have hardware silicon for AV1 encoding (`av1_qsv`).
  - *Mitigation:* When AV1 export presets are selected, the pipeline automatically routes through software encoding (`libsvtav1`).
- **Absence of Dedicated GPU Encoders (NVENC / AMF):**
  - On Intel-only systems, NVIDIA NVENC (`h264_nvenc`) and AMD AMF (`h264_amf`) are unavailable and disabled in the capability probe.
  - *Mitigation:* The hardware acceleration service probes the host system at startup, safely disabling non-existent backends without throwing exceptions.

### 1.2 Local AI Dependencies & Fallback Behavior
- **Ollama Vision Model Prerequisite:**
  - Deep narrative video understanding requires a running local Ollama instance (`127.0.0.1:11434`) with the `qwen3-vl:4b-instruct` model pulled.
  - *Behavior when missing:* If Ollama is offline (`daemon_unavailable`) or the model is missing (`model_unavailable`), the analysis pipeline engages deterministic CPU heuristics (`deterministic_v2`). The UI displays an amber status badge indicating heuristic mode, and telemetry honestly logs `heuristic_fallback_frames_count`.
- **Higher Processing Latency on CPU-Only Transcription:**
  - Speech-to-text uses Faster-Whisper running on CPU (quantized `int8`). On long media assets (>60 minutes), audio transcription can take several minutes depending on CPU core availability.

### 1.3 Windows Filesystem Privilege Constraints
- **Filesystem Symlink Creation on Non-Elevated Accounts:**
  - Under Windows security policies, creating symbolic links (`os.symlink`) requires either administrative privileges or Windows Developer Mode enabled.
  - *Behavior:* In standard user sessions, symlink creation attempts are rejected by the operating system (`WinError 1314`). Automated tests for symlink escapes gracefully skip under standard user environments, while all real storage isolation and directory traversal boundaries are strictly enforced.

### 1.4 Single-Job Concurrency Default
- **Default Concurrency Bound (`ZEZEDIT_MAX_CONCURRENT_JOBS=1`):**
  - To prevent CPU and thermal throttling on entry-level multi-core processors (such as the 4-thread / 8-thread Intel i3 baseline), the authoritative Job Orchestrator defaults to 1 concurrent heavy video rendering or analysis task at a time.
  - *Behavior:* Additional jobs are queued and processed sequentially.

### 1.5 Subtitle Font-Size Bounds
- **Font-Size Clamping Range ([12, 72] pt):**
  - Subtitle font size is strictly clamped between 12 pt and 72 pt across backend schemas, ASS subtitle generators, and frontend sliders. Values outside this range are rejected or clamped to prevent text from overflowing outside the 1080x1920 portrait canvas.

---

## 2. Items Not Tested / Out of Scope for RC1

The following capabilities were explicitly not part of the ZEZEdit 2.0 release scope and were not tested:

1. **3D Character Rigging & Animation:**
   - *Design Boundary:* Character Studio is strictly a 2D face clustering, avatar cataloging, and protagonist tracking tool. 3D mesh generation, skeletal rigging, and 3D avatar export were never part of the product specification.
2. **Multi-User Real-Time Cloud Collaboration:**
   - *Design Boundary:* ZEZEdit is an architecturally local-first, single-user desktop application persisting to local SQLite WAL files. Distributed cloud synchronization and multi-user live editing were not designed or tested.
3. **Multi-GPU Distributed Rendering:**
   - *Design Boundary:* The hybrid rendering pipeline targets single-GPU or CPU execution. Multi-GPU node clustering was not implemented.
4. **Non-Windows Operating Systems (macOS / Linux):**
   - *Design Boundary:* While core backend services use cross-platform Python and Vite/React, release candidate verification and hardware probing were conducted specifically on Windows 11. Packaging and validation on Linux/macOS are deferred to post-2.0 roadmaps.

---

## 3. Reliability & Fallback Guarantees

Despite the known limitations listed above, ZEZEdit 2.0 RC1 provides deterministic reliability guarantees:
- **Zero Silent Data Loss:** Database operations occur in SQLite WAL mode with foreign-key integrity enforcement.
- **Whole-Export CPU Fallback:** Any hardware encoding error or pipeline interruption immediately unlinks temporary output artifacts and seamlessly completes the export using CPU software encoders.
- **Honest System Status:** The application never fabricates AI analysis coverage or claims hardware acceleration when falling back to heuristic or software paths.
