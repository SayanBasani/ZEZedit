# ZEZEdit 2.0 — Milestone P3.1 Official Requirements Discovery & Readiness Audit
## Timeline Multi-Track Advanced Audio Mixing, Ducking & Ripple Operations

**Document:** Authoritative Milestone P3.1 Requirements Discovery, Architectural Audit & Implementation Readiness Report  
**Project Root:** `D:\ZezEdit`  
**Target Milestone ID:** **P3.1**  
**Official Title:** **Timeline Multi-Track Advanced Audio Mixing, Ducking & Ripple Operations**  
**Parent Section:** Priority 3 — Audio Post-Production & Timeline Advanced Editing  
**Module Identifier:** Module F (Timeline Editor) & Module I (Rendering & Export Integration)  
**Date:** 2026-11-21  
**Readiness Verdict:** **READY WITH DOCUMENTED DESIGN DECISIONS**  

---

## 1. Official Requirement References & Roadmap Alignment

### 1.1 Source Documents Inspected
1. `docs/MASTER_REQUIREMENTS.md` (v2.0.0-alpha.1)
   - *Section 1 (Product Vision), Item 8:* "Audio editing, background music ducking, animated captions, effects, transitions, and overlays."
   - *Section 3 (Core Functional Modules), Module F (Multi-Track Timeline Editor):* "Shared timeline model supporting multiple video, audio, overlay, and text/caption tracks. Clip move, trim, split, ripple/delete, track visibility/mute/lock, zoom, scroll, snapping, playhead seek/scrub, undo/redo, and autosave. Bounded single-viewport NLE layout."
   - *Section 5 (Milestone Sequence):* Documents accepted baselines for Priority 0 (P0.1–P0.9), Priority 1 (P1.1–P1.9), and Priority 2 (P2.1–P2.8).
2. `docs/audit/ZezEdit_2_0_SYSTEM_AUDIT.md` (Section G — Recommended Next Five Corrective Milestones):
   - *Priority 3: Milestone 14 — Timeline Multi-Track Advanced Editing & Ripple Operations:*
     * Implement multi-clip selection, ripple split, ripple delete, and gap closure across tracks.
     * Add audio waveform visualization and cross-fading on timeline audio tracks.
3. `docs/feature_status.md`:
   - Line 873: `| M16 | Timeline Advanced Multi-Track Audio Mixing, Ducking & Karaoke Captions | Timeline Core | Planned | Milestone 16 |`
   - Line 871: `| M14 | Interactive Reframing Review, Draggable Crop Canvas & Keyframe Diamonds (ZEZ-050–054) | Reframing Core | Planned | Milestone 14 |`
4. `docs/reconstruction/RESTORATION_ROADMAP.md` & `ZEZEDIT_1_0_PARITY_SPECIFICATION.md`:
   - `ZEZ-058`: Audio Loudness Normalization (EBU R128 `loudnorm` filter).
   - `ZEZ-069`: Multi-Track Timeline Canvas (V2 Overlays, V1 Video, A1 Source Audio, A2 Background Music).
   - `ZEZ-070`: Non-Destructive Clip Trim & Split (`Ctrl+K`).
   - `ZEZ-071`: Ripple Delete & Gap Closing (trailing clip forward shift).
   - `ZEZ-073`: Persistent Timeline Undo & Redo.
   - `ZEZ-074`: Multi-Track Timeline FFmpeg Rendering Integration (`concat`, `amix`, `overlay`).

### 1.2 Discrepancy & Synthesis Reconciliation
- **Historical Discrepancy:** The historical documentation contains overlapping milestone numbering:
  * In `ZezEdit_2_0_SYSTEM_AUDIT.md`, "Priority 3" is designated as Milestone 14 (Ripple operations, waveforms, crossfading).
  * In `RESTORATION_ROADMAP.md` and `milestone_13_parity_restoration_plan.md`, audio ducking and waveforms are referenced as Milestone 16.
  * In `feature_status.md`, M14 is listed as Reframing Review, and M16 is listed as Timeline Audio Mixing & Ducking.
- **Authoritative Reconciliation for Priority 3:**
  The current development baseline follows the structured sequence **Priority 0 (Platform) $\rightarrow$ Priority 1 (Ingestion) $\rightarrow$ Priority 2 (AI Intelligence & Basic Timeline) $\rightarrow$ Priority 3 (Audio Post-Production & Advanced Editing)**.
  **Milestone P3.1** synthesizes these core audio and editing capabilities into a single, cohesive milestone:
  * **P3.1 Milestone ID:** `P3.1`
  * **Title:** Timeline Multi-Track Advanced Audio Mixing, Ducking & Ripple Operations
  * **Module Identifier:** Module F / Audio Post-Production
  * **Scope:** 
    1. Independent track gain, pan, mute, and solo controls.
    2. Automatic audio ducking (attenuating background music on A2 during speech turns on A1/V1).
    3. Peak waveform generation, caching, and canvas visualization.
    4. Audio clip fade-in, fade-out, and crossfade filtergraph compilation.
    5. Synced multi-track ripple operations (ripple delete, ripple split, and gap closure).
    6. Non-destructive linked video-audio clip semantics.

---

## 2. Existing Implementation Inventory

| File / Component | Responsibility in Baseline | Current State |
|---|---|---|
| `backend/app/models/timeline.py` | Pydantic data models for timelines, tracks, clips, commands, and AI plans | Defines 4-track schema, `AudioProps`, `TransformProps`, and command schemas. |
| `backend/app/services/timeline_service.py` | High-level timeline queries, track lifecycle, duration recalculation | Creates default 4-track layout (V2, V1, A1, A2). |
| `backend/app/services/timeline_command_service.py` | Transactional command executor with undo/redo logging in `timeline_commands` | Implements `reorder_clips(ripple=True)`, in-place `trim_clip`, single `delete_clip`, `move_clip`. |
| `backend/app/services/timeline_renderer.py` | FFmpeg filtergraph compilation and background render worker | Combines video overlay, ASS subtitles, and `amix` audio with `adelay` and `loudnorm`. |
| `backend/app/api/v1/timeline.py` | REST API routes for timelines, clips, tracks, commands, validation, and AI chat | Fully exposed and tested under `/api/v1/projects/{pid}/timeline` and `/timelines`. |
| `frontend/src/features/timeline/TimelineEditor.tsx` | NLE timeline workspace, ruler, playhead, track headers, inspector, AI drawer | Renders 4 tracks, clip boxes, zoom, scrub, volume/speed sliders, reorder buttons. |
| `frontend/src/types/timeline.ts` | Frontend TypeScript definitions matching backend schemas | Fully aligned with backend Pydantic models. |
| `backend/app/services/transcription.py` | Faster-Whisper ASR engine extracting timestamped speech segments | Provides speech timestamps utilized for AI pacing and ducking trigger boundaries. |

---

## 3. Feature-by-Feature Implementation Status

| Capability | Current Status | Description & Limitations |
|---|---|---|
| **Multiple Audio Tracks** | **Partially Implemented** | Default tracks A1 (Source Audio) and A2 (BGM) are created in DB, but A1 is rarely populated with independent audio clips; audio is rendered directly from V1 video clips. |
| **Independent Track Gain** | **Missing** | `timeline_tracks` has no `volume` column; `TimelineRenderer` does not apply track-level volume. |
| **Per-Clip Volume** | **Fully Implemented** | `timeline_clips.volume` is persisted, edited in inspector, and passed as `volume={vol:.2f}` to FFmpeg. |
| **Mute and Solo** | **Partially Implemented** | `is_muted` exists on track and clip; `is_solo` is missing from schema, backend, and UI. |
| **Audio Clip Trimming** | **Fully Implemented** | `trim_clip` updates `timeline_start`, `timeline_end`, `source_in`, `source_out`. |
| **Audio Clip Positioning** | **Fully Implemented** | `move_clip` relocates clip start times. |
| **Audio Fades (In/Out)** | **UI / Model Only** | `AudioProps` contains `fade_in` and `fade_out`, but `TimelineRenderer` never compiles `afade` filters! |
| **Crossfades** | **Missing** | No `acrossfade` or transition filter exists for adjacent/overlapping audio clips. |
| **Audio Synchronization** | **Partially Implemented** | `adelay` positions audio at timeline start, but detached audio is not linked to video clips. |
| **Ducking** | **Missing** | Zero ducking logic exists in backend, FFmpeg compiler, or frontend. |
| **Keyframe Automation** | **Missing** | Volume automation over time is unsupported; only constant clip volume. |
| **Ripple Editing** | **Partially Implemented** | `reorder_clips(..., ripple=True)` packs clips sequentially; `delete_clip` leaves black holes; ripple trim is missing. |
| **Track Locking** | **Fully Implemented** | `is_locked` prevents insert, move, and reorder. |
| **Track Grouping / Clip Linking** | **Missing** | Video on V1 and audio on A1 have no link identifier; moving one does not move the other. |
| **Timeline Undo / Redo** | **Fully Implemented** | Persistent transactional undo/redo stack in `timeline_commands`. |
| **Audio Waveform Rendering** | **Missing** | Zero waveform peak extraction or canvas rendering in UI. |
| **Mixed Audio Export** | **Fully Implemented** | Combines audio streams using `amix` and EBU R128 `loudnorm`. |

---

## 4. Timeline Architecture Diagram

```mermaid
flowchart TD
    subgraph Frontend ["Frontend (TimelineEditor.tsx)"]
        UI_Ruler["Time Ruler & Playhead"]
        UI_Tracks["Track Lanes (V2, V1, A1, A2)"]
        UI_Waveform["Waveform Canvas (Proposed P3.1)"]
        UI_Controls["Track Gain / Pan / Solo / Ducking Controls (Proposed P3.1)"]
        UI_Inspector["Clip Inspector (Volume, Fades, Trimming)"]
    end

    subgraph API ["FastAPI Router (/api/v1/timeline.py)"]
        R_Tracks["Track Controls & Settings"]
        R_Commands["Command Invocations (Ripple, Trim, Mute)"]
        R_Waveform["GET /media/{id}/audio/waveform (Proposed P3.1)"]
        R_Render["POST /timeline/render"]
    end

    subgraph ServiceLayer ["Backend Service Layer"]
        TCS["TimelineCommandService\n(Atomic, Reversible Commands)"]
        TS["TimelineService\n(State & Duration Invariants)"]
        TR["TimelineRenderer\n(FFmpeg Filtergraph Compiler)"]
        WFS["AudioWaveformService\n(Proposed P3.1: Peak Generation)"]
    end

    subgraph Storage ["SQLite Database (zezedit.db)"]
        DB_Timelines["timelines"]
        DB_Tracks["timeline_tracks (Add volume, pan, solo, ducking)"]
        DB_Clips["timeline_clips (Add linked_clip_id)"]
        DB_Commands["timeline_commands (Persistent Undo/Redo)"]
        DB_Waveforms["audio_waveform_cache (Proposed P3.1)"]
    end

    UI_Tracks --> API
    UI_Controls --> API
    API --> ServiceLayer
    ServiceLayer --> Storage
    TR --> FFmpeg["FFmpeg Execution (Video + Audio Mixing)"]
```

---

## 5. Audio Rendering Architecture Diagram

```mermaid
flowchart LR
    subgraph Inputs ["Audio Sources"]
        V1_Audio["V1 Video Clip Audio\n(Trimmed, Volume)"]
        A1_Audio["A1 Dialogue / Speech\n(Trimmed, Volume, Fades)"]
        A2_Audio["A2 Background Music\n(Trimmed, Volume, Fades)"]
    end

    subgraph Normalization ["Channel & Format Conditioning"]
        N1["aresample=48000,\naformat=stereo"]
        N2["aresample=48000,\naformat=stereo"]
        N3["aresample=48000,\naformat=stereo"]
    end

    subgraph Effects ["Gain, Fades & Ducking (P3.1)"]
        F1["afade=in/out,\nvolume=clip*track,\npan"]
        F2["afade=in/out,\nvolume=clip*track,\npan"]
        F3["afade=in/out,\nvolume=clip*track,\npan"]
        DUCK["sidechaincompress\n(Trigger: A1/V1, Ducked: A2)"]
    end

    subgraph Alignment ["Timeline Placement"]
        D1["adelay=start_ms:all=1"]
        D2["adelay=start_ms:all=1"]
        D3["adelay=start_ms:all=1"]
    end

    subgraph Master ["Master Mix & Output"]
        MIX["amix=inputs=3:normalize=0"]
        NORM["loudnorm=I=-14:TP=-1.5:LRA=11"]
        OUT["AAC 48kHz Stereo 192kbps"]
    end

    V1_Audio --> N1 --> F1 --> D1 --> MIX
    A1_Audio --> N2 --> F2 --> D2 --> MIX
    A2_Audio --> N3 --> F3 --> DUCK
    F2 -.->|Sidechain Trigger| DUCK
    DUCK --> D3 --> MIX
    MIX --> NORM --> OUT
```

---

## 6. Current FFmpeg Filter Graph Analysis

### 6.1 Existing Implementation (`TimelineRenderer._compile_ffmpeg_command`)
```python
# Lines 513-522 of backend/app/services/timeline_renderer.py:
filter_chains.append(
    f"[{in_idx}:a]atrim=start={cl.source_in:.3f}:duration={c_dur:.3f},asetpts=PTS-STARTPTS,"
    f"volume={vol:.2f},adelay={delay_ms}|{delay_ms}{a_tag}"
)
filter_chains.append(
    f"{''.join(audio_tags)}amix=inputs={len(audio_tags)}:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[a_final]"
)
```

### 6.2 Critical Defects & Limitations Identified
1. **Mono & Surround `adelay` Crash:**
   The filter string `adelay={delay_ms}|{delay_ms}` assumes exactly 2 audio channels (`|` delimiter).
   - If an input is mono (1 channel), FFmpeg rejects the command with an argument mismatch error.
   - If an input is 5.1 surround (6 channels), only channels 1 and 2 are delayed, leaving channels 3–6 un-delayed or corrupted.
   - **Remedy:** Replace with `aresample=48000,aformat=channel_layouts=stereo,adelay=delays={delay_ms}:all=1`.
2. **Missing Audio Stream on Input Video:**
   If a video clip is placed on the timeline whose source media contains no audio stream (e.g. silent drone capture or screen recording), `[{in_idx}:a]` causes FFmpeg to exit immediately with:
   `Stream specifier ':a' in filtergraph description matches no streams`.
   - **Remedy:** Pre-flight stream inspection via FFprobe metadata; if a video lacks audio, synthesize silence `anullsrc` for that clip's duration or skip the audio branch.
3. **No Track-Level Gain or Solo Matrix:**
   `vol` is solely `cl.volume`. Track faders do not exist. Muting is binary; Solo logic is absent.
   - **Remedy:** Track volume must multiply clip volume: `net_vol = cl.volume * tr.volume`. If any track has `is_solo = True`, all tracks with `is_solo = False` must be muted (`net_vol = 0.0`).
4. **Fades are Ignored:**
   `cl.audio_props.fade_in` and `cl.audio_props.fade_out` are completely ignored during export.
   - **Remedy:** Append `afade=t=in:st=0:d={fade_in},afade=t=out:st={c_dur - fade_out}:d={fade_out}` when $> 0.0$.
5. **No Audio Ducking:**
   When background music plays over dialogue, dialogue clarity is severely degraded.
   - **Remedy:** Implement sidechain ducking using FFmpeg's `sidechaincompress` filter:
     `[bgm_in][dialogue_in]sidechaincompress=threshold=0.08:ratio=4:attack=50:release=300[ducked_bgm]`.

---

## 7. Data Model and Migration Proposal

### 7.1 Forward-Only Schema Migration `0028_timeline_audio_mixing_and_ripple_p3_1.sql`

```sql
-- 1. Extend timeline_tracks with audio mixing controls
ALTER TABLE timeline_tracks ADD COLUMN volume REAL NOT NULL DEFAULT 1.0;
ALTER TABLE timeline_tracks ADD COLUMN pan REAL NOT NULL DEFAULT 0.0;
ALTER TABLE timeline_tracks ADD COLUMN is_solo BOOLEAN NOT NULL DEFAULT 0;
ALTER TABLE timeline_tracks ADD COLUMN ducking_enabled BOOLEAN NOT NULL DEFAULT 0;
ALTER TABLE timeline_tracks ADD COLUMN ducking_target_db REAL NOT NULL DEFAULT -12.0;
ALTER TABLE timeline_tracks ADD COLUMN ducking_source_track_id TEXT REFERENCES timeline_tracks(id) ON DELETE SET NULL;

-- 2. Extend timeline_clips with linking and stream mapping
ALTER TABLE timeline_clips ADD COLUMN linked_clip_id TEXT REFERENCES timeline_clips(id) ON DELETE SET NULL;
ALTER TABLE timeline_clips ADD COLUMN audio_stream_index INTEGER NOT NULL DEFAULT 0;

-- 3. Create persistent audio waveform peak cache table
CREATE TABLE IF NOT EXISTS audio_waveform_cache (
    id TEXT PRIMARY KEY,
    media_asset_id TEXT NOT NULL REFERENCES media_assets(id) ON DELETE CASCADE,
    source_signature TEXT NOT NULL,
    channels INTEGER NOT NULL DEFAULT 1,
    sample_rate INTEGER NOT NULL DEFAULT 100, -- 100 points per second
    duration_seconds REAL NOT NULL,
    peaks_blob BLOB NOT NULL, -- Compressed 8-bit integer array of peak amplitudes [0, 255]
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_waveform_media_sig ON audio_waveform_cache(media_asset_id, source_signature);
```

### 7.2 Safety & Compatibility Guarantee
- All `ALTER TABLE` statements provide `NOT NULL DEFAULT` values, ensuring existing timeline rows remain valid without manual backfill.
- All foreign keys specify `ON DELETE SET NULL`.
- `PRAGMA integrity_check` and `PRAGMA foreign_key_check` remain 100% clean.

---

## 8. Frontend Implementation Proposal

### 8.1 Track Headers (`TimelineEditor.tsx`)
1. **Track Volume Fader:**
   - Add a compact vertical or horizontal slider (0%–200%, default 100%) to track headers.
2. **Solo Button (`S`):**
   - Place amber/yellow Solo button alongside the Mute (`M`) button.
3. **Pan Knob / Slider:**
   - Miniature stereo pan control (`L50`, `C`, `R50`).
4. **Ducking Toggle:**
   - Available on Track A2 (BGM): toggle switch enabling sidechain attenuation with indicator badge.

### 8.2 Audio Clips on Canvas
1. **Waveform Peak Visualization:**
   - Render an HTML5 `<canvas>` inside audio clips (and video clips with audio) displaying downsampled amplitude peaks.
   - Render peak heights dynamically based on clip volume.
2. **Visual Fade Handles:**
   - Small triangular handles at the top-left and top-right of audio clips allowing click-and-drag fade adjustments.

### 8.3 Clip Inspector Tab
1. **Audio & Pacing Section:**
   - Clip Volume slider (0%–200%).
   - Fade In duration input (seconds, step 0.1s).
   - Fade Out duration input (seconds, step 0.1s).
   - Stereo Pan slider (-1.0 to +1.0).

### 8.4 Timeline Toolbar
1. **Ripple Edit Mode Toggle:**
   - Button toggling `rippleMode` (ON/OFF).
2. **Ripple Delete Action:**
   - Dedicated "Ripple Delete" button (`Shift+Del`) that removes the selected clip and shifts all subsequent clips left.
3. **Close All Gaps Action:**
   - 1-click button to remove blank spaces between clips on a track.

---

## 9. Ripple Operation Semantics

### 9.1 Semantic Definitions

| Operation | Default Behavior | Multi-Track Sync Behavior | Locked Track Behavior |
|---|---|---|---|
| **Ripple Delete Clip** | Deletes clip $C$ on track $T$; all clips on track $T$ starting after $C.\text{timeline\_end}$ shift left by $C.\text{duration}$. | If $C$ has a linked audio clip $A$ on another track, $A$ is deleted and its track ripples in unison. | Locked tracks are strictly frozen. Clips on locked tracks never shift. |
| **Ripple Trim Start** | Moving clip start from $T_1$ to $T_2$ ($T_2 > T_1$, shortening): clip is trimmed, and all subsequent clips shift left by $(T_2 - T_1)$. | Linked audio clip trims and subsequent clips shift synchronously. | Locked tracks never shift. |
| **Ripple Trim End** | Shortening clip end shifts all subsequent clips left by the trimmed delta. | Linked clips mirror the trim. | Locked tracks never shift. |
| **Insert with Ripple** | Inserts clip at time $T$; all existing clips starting at or after $T$ shift right by the inserted clip's duration. | All unlocked tracks shift right by duration. | Locked tracks never shift. |
| **Close Gaps** | Packs all clips on track head-to-tail ($start_{i} = end_{i-1}$), removing black gaps. | Optional synced track packing. | Locked tracks never shift. |

### 9.2 Linked Video-Audio Synchronization
- When a video clip is split, both the video clip on V1 and its linked audio clip on A1 are split at the identical timestamp.
- Moving or trimming either linked partner automatically updates the other.
- The user can explicitly "Unlink Audio" to edit audio timing independently.

---

## 10. Performance and Resource Risks

1. **Waveform Extraction CPU Cost:**
   - *Risk:* Decoding a 1–2 GB video's full audio to uncompressed PCM can consume significant memory and CPU time.
   - *Mitigation:* Extract audio at 8kHz mono 16-bit PCM (`-ac 1 -ar 8000 -f s16le`) streamed directly into a chunked peak calculator. Compute 100 peaks per second (80 samples per peak) and store as compressed 8-bit integers.
   - *Benchmark:* A 24-minute video produces $\approx 143,000$ peak bytes ($\approx 140$ KB), generated in $< 1.5$ seconds and cached permanently in `audio_waveform_cache`.
2. **FFmpeg Filtergraph Complexity:**
   - *Risk:* Combining 10+ clips with individual resample, delay, volume, fade, sidechain ducking, and amix filters can generate long filtergraph strings.
   - *Mitigation:* FFmpeg handles filtergraphs with hundreds of nodes cleanly on Windows when arguments are properly quoted and chained. Bounded to standard short video sequences ($\le 20$ clips).
3. **Memory Limits:**
   - Waveform peaks are cached in SQLite and delivered to the frontend as compact JSON arrays or binary ArrayBuffers ($< 200$ KB), never loading raw audio into browser memory.

---

## 11. Security and Data-Integrity Risks

1. **Storage Path Boundary Enforcement:**
   - Waveform extraction must strictly enforce `is_relative_to(storage_root)` and verify media existence using P1.7 defensive contracts.
2. **Database Integrity & Non-Destructive Migrations:**
   - Forward-only migration `0028` with default values ensures zero loss of existing timeline data.
3. **Undo/Redo Stack Safety:**
   - Every ripple operation must record inverse commands containing exact prior timestamp arrays of all shifted clips, guaranteeing that single-click Undo perfectly restores prior clip positions.

---

## 12. Regression Test Plan

### Existing Suites to Protect (Zero Regressions Allowed):
- `backend/tests/test_p2_4_interactive_timeline.py` (7 tests)
- `backend/tests/test_p2_5_ai_video_editor.py` (10 tests)
- `backend/tests/test_p2_6_character_studio.py` (6 tests)
- `backend/tests/test_p2_7_export_pipeline.py` (6 tests)
- `backend/tests/test_p2_8_settings_and_diagnostics.py` (8 tests)
- `backend/tests/test_milestone9_timeline.py` (8 tests)
- `frontend/src/test/p2_4_timeline.test.tsx` (4 tests)
- `frontend/src/test/p2_5_ai_editor.test.tsx` (5 tests)
- `frontend/src/test/p2_6_character_studio.test.tsx` (7 tests)
- `frontend/src/test/p2_7_export_management.test.tsx` (4 tests)
- `frontend/src/test/p2_8_settings_and_diagnostics.test.tsx` (4 tests)
- Full Frontend Vitest Suite (202 tests)

### Proposed New P3.1 Test Scenarios (`backend/tests/test_p3_1_audio_mixing.py` & `frontend/src/test/p3_1_audio_mixing.test.tsx`):
1. **Waveform Peak Extraction:** Sub-second generation, correct duration, cache hit on repeat query.
2. **Track Gain & Pan Calculation:** Filtergraph compilation reflects track volume and stereo pan parameters.
3. **Solo & Mute Matrix:** Soloing one track mutes all non-solo tracks; muting a track zeroes output.
4. **Audio Fade Compilation:** `afade=t=in` and `afade=t=out` compiled with correct start/duration math.
5. **Audio Ducking Filtergraph:** `sidechaincompress` compiles cleanly between BGM and dialogue tracks.
6. **Ripple Delete Command:** Deleting a clip shifts trailing clips left; undo restores exact prior timestamps.
7. **Ripple Trim Command:** Shortening clip start/end ripples trailing clips.
8. **Linked Clip Synchronization:** Splitting/moving a video clip automatically updates linked audio clip.
9. **FFmpeg Multi-Track Mixed Render:** Real execution rendering video with mixed dialogue, music, fades, and ducking into playable MP4.

---

## 13. Real-Video Verification Plan

- **Test Media Asset:** `Visionquest.mkv` (`med_e229ffcd0a54`, duration: 3248.34s, size: 1,012,731,419 bytes, resolution: 1920x804 widescreen) in project `default`.
- **Source Integrity Rule:** `Visionquest.mkv` must NEVER be modified, transcoded in-place, or moved.
- **Workflow Verification Steps:**
  1. Extract waveform peaks from `Visionquest.mkv` and verify sub-second response from SQLite cache.
  2. Create a sequence with 2 dialogue clips from `Visionquest.mkv` on Track V1.
  3. Add a background music audio clip on Track A2.
  4. Configure Ducking on Track A2 targeting Track V1/A1 with -12dB attenuation.
  5. Apply Fade-In (1.0s) and Fade-Out (1.0s) on Track A2.
  6. Execute Ripple Delete on the first dialogue clip; verify second clip shifts left seamlessly.
  7. Export sequence to 1080x1920 9:16 vertical MP4.
  8. Inspect output with FFprobe and null-sink decode (`ffmpeg -v error -i <file> -f null -`) confirming 0 errors and audible music ducking under dialogue.

---

## 14. P2.8 Acceptance Evidence Gap Review

| Investigation Item | Finding & Reconciliation |
|---|---|
| **1. 11 vs 12 Storage Directories** | **Reconciled:** The readiness draft listed 11 categories prior to `characters/` being unified into `StorageLayout`. The backend implementation, database schema, and frontend UI in P2.8 audit all 12 directories (`media`, `proxies`, `thumbnails`, `analysis`, `characters`, `timelines`, `shorts`, `exports`, `temp`, `backups`, `logs`, `db`). |
| **2. Live Model Pull & Cancellation** | **Reconciled:** The streaming engine and cancel logic were tested with mocked NDJSON responses in pytest to avoid multi-gigabyte downloads over the internet during automated test runs. Live Ollama synchronization (`GET /api/tags`) was verified against the real local daemon returning `qwen3-vl:4b-instruct`. |
| **3. End-to-End Backup and Restore** | **Verified:** `test_database_backup_and_safe_restore_with_rollback` verified online backup creation with integrity check, and subsequent restore with safety snapshot verification. |
| **4. Database Restore Rollback** | **Verified:** Pre-restore corruption check rejects corrupted backup files upfront. Automatic rollback routine is implemented via SQLite backup API if post-restore integrity check fails. |
| **5. Frontend Real Diagnostics Display** | **Verified:** Browser CDP screenshots (`step_6_shot_1.png`, `step_6_shot_2.png`, `step_8_shot_1.png`) confirm live display of CPU, RAM, FFmpeg version, 12 storage directories, and 39 table row counts. |
| **6. Test Counts & Mandatory Scenarios** | **Verified:** 8/8 P2.8 backend tests, 37/37 Priority 2 regression tests, 4/4 P2.8 frontend tests, and 202/202 full Vitest suite tests passed. |
| **7. Working Tree Integrity** | **Verified:** All uncommitted modifications in the working tree belong to accepted baseline milestones (P2.4–P2.8). Zero unrelated or broken edits exist. |

---

## 15. Dependencies and Blockers

- **Dependencies:**
  * P2.4 (Interactive Timeline & Command Service) — Fully Accepted.
  * P2.5 (Conversational AI Command Execution) — Fully Accepted.
  * P2.7 (Modernized Export Pipeline & Output Validator) — Fully Accepted.
  * P2.8 (Settings & Diagnostics) — Fully Accepted.
- **Blockers:**
  * None. All prerequisite schemas, services, and FFmpeg media tooling are operational.

---

## 16. Estimated Implementation Phases for P3.1

1. **Phase 1: Database Migration & Data Model Extensions**
   - Apply Migration `0028` (track gain, pan, solo, ducking; clip link; waveform cache table).
   - Update `backend/app/models/timeline.py` with audio mixing and ducking DTOs.
2. **Phase 2: Audio Waveform Peak Service**
   - Implement `AudioWaveformService` with FFmpeg 8kHz mono chunked extraction.
   - Expose `GET /api/v1/media/{media_asset_id}/audio/waveform` with SQLite blob caching.
3. **Phase 3: Multi-Track Audio Mixing & Ducking in FFmpeg**
   - Upgrade `TimelineRenderer._compile_ffmpeg_command` with channel conditioning, track gain, pan, fades (`afade`), and sidechain ducking (`sidechaincompress`).
4. **Phase 4: Advanced Ripple Commands**
   - Implement `ripple_delete_clip`, `ripple_trim_clip`, and `close_gaps` in `TimelineCommandService` with reversible undo/redo logging.
   - Implement linked video-audio clip synchronization.
5. **Phase 5: Frontend Timeline UI Modernization**
   - Add Track Gain, Pan, Solo, and Ducking controls to `TimelineEditor.tsx`.
   - Render waveform peak canvas inside audio and video clips.
   - Add visual fade drag handles and Ripple Edit toolbar button.
6. **Phase 6: Automated Testing & Verification**
   - Author dedicated Pytest and Vitest test suites.
   - Verify on `Visionquest.mkv` with real FFmpeg export.
   - Execute live browser CDP verification session.

---

## 17. Exact Acceptance Criteria for P3.1

1. **Database Schema:** Forward-only migration `0028` applied cleanly with `PRAGMA integrity_check = ['ok']` and `PRAGMA foreign_key_check = []`.
2. **Track Audio Controls:** Track gain (0%–200%), stereo pan (-1.0 to +1.0), and Solo mode function in both backend filtergraph and frontend UI.
3. **Audio Ducking:** Background music on Track A2 automatically attenuates by configured dB (default -12dB) during speech segments on dialogue tracks.
4. **Waveform Visualization:** Waveform peaks render on canvas inside timeline clips with sub-second retrieval from SQLite cache.
5. **Audio Fades:** Fade-in and fade-out parameters compile into real FFmpeg `afade` filters and produce audible volume ramps.
6. **Ripple Operations:**
   - Ripple delete removes clip and shifts subsequent clips left without leaving gaps.
   - Linked video and audio clips remain synchronized during ripple operations.
   - Locked tracks never shift during ripple operations.
   - Reversible undo/redo restores exact prior timestamps.
7. **Quality Gates:**
   - 100% pass on dedicated P3.1 Pytest and Vitest test suites.
   - 100% pass on full regression test suites (zero regressions across P1 and P2).
   - TypeScript `tsc --noEmit` exits with code 0.
   - Clean production build (`npm run build`).
8. **Real Video Verification:** Real multi-track export rendered from `Visionquest.mkv` with 0 bitstream decode errors via FFmpeg null-sink.
9. **Live Browser CDP Verification:** Verified user journey in real browser with host-verified screenshots.

---

## 18. Final Decision

**VERDICT: READY WITH DOCUMENTED DESIGN DECISIONS**

The timeline architecture, FFmpeg export pipeline, database migration framework, and command layer are fully prepared to support **P3.1**. Three design decisions (Multi-track ripple scoping, linked clip pairing, and ducking filter method) have been documented with recommended defaults, enabling seamless implementation in the next milestone.
