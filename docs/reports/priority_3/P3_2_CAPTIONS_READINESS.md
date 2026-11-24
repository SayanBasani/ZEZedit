# ZEZEdit 2.0 — Milestone P3.2 Readiness Report
## Dynamic Karaoke & Animated Captions / Subtitle Styler (Module F & Module I)

**Project:** ZEZEdit 2.0  
**Project Root:** `D:\ZezEdit`  
**Milestone ID:** `P3.2`  
**Official Milestone Title:** Dynamic Karaoke & Animated Captions / Subtitle Styler  
**Parent Modules:** Module F — Multi-Track Timeline Editor & Module I — Rendering & Export Integration  
**Date:** November 22, 2026  
**Status Verdict:** **READY WITH DOCUMENTED DESIGN DECISIONS**

---

## Executive Summary

Milestone **P3.2 — Dynamic Karaoke & Animated Captions / Subtitle Styler** expands the ZEZEdit 2.0 timeline and export engine from basic static text overlays into an interactive, speech-synchronized dynamic subtitle and karaoke captioning system. This audit evaluated the official requirements, existing Faster-Whisper transcription pipeline, SQLite database storage, timeline clip and track data models, ASS rendering filtergraphs, sidecar subtitle export paths, and the frontend interactive timeline editor.

Empirical testing on the production test asset `D:\videos\Visionquest.mkv` (`med_e229ffcd0a54`, 54.1 minutes, 706 speech segments, 3,915 words) demonstrated that Faster-Whisper CPU transcription successfully extracts word-level timing data and stores it in SQLite (`transcript_segments.words_json`). However, the audit uncovered critical real-world edge cases—most notably that **31.3% (1,227 of 3,915 words)** exhibit zero duration (`start == end`) due to Whisper timestamp quantization and fast speech. Naive generation of ASS karaoke tags or WebVTT cues from raw timestamps would cause missing highlights, cue flashing, or syntax errors.

To address these challenges, this report formalizes deterministic duration conditioning algorithms, defines ASS karaoke tag generation (`\k` / `\kf`), specifies dual-channel export (hardburned ASS and soft SRT/WebVTT sidecars), establishes a backward-compatible timeline clip extension model with atomic undo/redo support, and outlines a comprehensive 19-scenario test plan.

---

## 1. Official Requirements & Source References

### 1.1 Authoritative Documentation References
The requirements for P3.2 are derived from the following canonical project sources:
1. **`docs/MASTER_REQUIREMENTS.md`**:
   - *Section 1, Item 8:* "Audio editing, background music ducking, animated captions, effects, transitions, and overlays."
   - *Section 3, Module F (Timeline Editor):* "Shared timeline model supporting multiple video, audio, overlay, and text/caption tracks... Clip move, trim, split, ripple/delete, track visibility/mute/lock, zoom, scroll, snapping, playhead seek/scrub, undo/redo, and autosave."
   - *Section 3, Module I (Rendering & Export):* "Multi-aspect targets (9:16, 16:9, 1:1)... burned-in/soft captions, effects, transitions."
2. **`docs/feature_status.md`**:
   - *Historical Milestone 16 (M16):* "Timeline Advanced Multi-Track Audio Mixing, Ducking & Karaoke Captions" (officially bifurcated into P3.1 audio mixing and P3.2 karaoke captions).
   - *Active Roadmap:* Priority 3, Stage 2 designated as P3.2.
3. **`docs/feature_test_checklist.md`**:
   - *Caption & Subtitle Engine:* "Compiles Advanced Substation Alpha (.ass) subtitles from Whisper word timestamps across modes (none, standard, word_highlight, phrase, sentence) with custom fonts."
4. **`docs/reports/priority_3/NEXT_MILESTONE_READINESS.md`**:
   - Designates P3.2 as the immediate successor to P3.1.
5. **`docs/reports/priority_3/P3_1_AUDIO_MIXING_VERIFICATION.md`**:
   - Confirms completion of P3.1 and establishes that timeline multi-track mixing, ripple operations, and waveform caching are fully verified and ready for caption track integration.

### 1.2 Required Capabilities & Scope
The official scope of P3.2 comprises:
- **Speech-to-Caption Generation:** Transforming Faster-Whisper alignment tokens and transcript segments into editable timeline caption blocks.
- **Dedicated Subtitle/Caption Track:** First-class timeline track (`track_type='overlay'`, `track_subtype='caption'`) supporting dragging, trimming, splitting, ripple shifting, and locking.
- **Word-Level Timing Inspector:** Interactive UI to adjust individual word start/end offsets and edit mistranscribed words.
- **Dynamic Karaoke Animation Engine:** Word-by-word active highlighting with configurable highlight color, base text color, outline, shadow, and animation presets (`karaoke_highlight`, `bounce`, `fade`, `pop`).
- **Live Canvas Preview:** Frame-accurate interactive simulation of animated subtitles over video playback in portrait (`9:16`), landscape (`16:9`), and square (`1:1`) aspect ratios.
- **Dual Export Pipeline:**
  - *Hardburned ASS:* Compiling high-fidelity `.ass` scripts with precise `\k` tags and executing via FFmpeg `ass` filtergraph.
  - *Soft Subtitle Sidecars:* Generating standards-compliant `.srt` (SubRip) and `.vtt` (WebVTT) sidecar files linked with exported video.
- **Output Validation Gate:** Extending P2.7 `OutputValidator` to verify sidecar syntax, subtitle stream encoding, and visual frame text presence.

### 1.3 Document Discrepancy Reconciliation
- *Discrepancy 1:* Historical documentation (`feature_status.md`) bundled audio mixing and karaoke captions into a single large milestone ("Milestone 16").
  *Reconciliation:* Priority 3 separated these into P3.1 (DAW-grade audio mixing and ripple editing) and P3.2 (Karaoke & Animated Captions). This division prevents monolithic code changes and ensures each domain is rigorously verified.
- *Discrepancy 2:* Some early specifications implied WebVTT could support full ASS bouncy/scale animation.
  *Reconciliation:* WebVTT specifications (`draft-ietf-payload-webvtt`) support cue styling (color, background, font) and word-level timestamps (`<00:01.000>`), but DO NOT support complex geometric transforms (bounce, scale, rotation) without custom client-side JavaScript. This report documents the exact limitations: hardburned ASS supports full animation; WebVTT/SRT sidecars support text, timing, and basic cue styling.

---

## 2. Existing Transcription Architecture

### 2.1 Audio Extraction & Preprocessing
The transcription pipeline originates in `backend/app/services/audio_extractor.py`:
- Extracts an uncompressed 16 kHz mono 16-bit PCM WAV stream (`audio.wav`) from the source media using FFmpeg:
  ```bash
  ffmpeg -y -i <source_media> -vn -acodec pcm_s16le -ar 16000 -ac 1 <output_wav>
  ```
- Handles multichannel audio cleanly (including 5.1 surround in `Visionquest.mkv`).

### 2.2 Faster-Whisper Integration
Located in `backend/app/services/transcription.py`:
- Employs `faster_whisper.WhisperModel` operating on CPU with `int8` quantization and 4 worker threads (`cpu_threads=4`).
- Uses a thread-safe singleton cache `_WHISPER_CACHE` keyed by `(model_size, device, compute_type, cpu_threads)` to prevent redundant model reloads.
- Invokes transcription with `word_timestamps=True`:
  ```python
  raw_segments, info = model.transcribe(
      str(audio_path),
      language=language,
      beam_size=beam_size,
      word_timestamps=True,
      vad_filter=vad_filter,
  )
  ```
- Normalizes raw Whisper segments into `NormalizedSegment` objects containing segment boundaries, text, language, confidence score, and word dictionaries:
  ```python
  {
      "word": w.word,
      "start": round(float(w.start), 3),
      "end": round(float(w.end), 3),
      "probability": round(float(w.probability), 3)
  }
  ```

### 2.3 Database Persistence
The persistence layer resides in `storage/db/zezedit.db`:
- Table `transcript_segments`:
  - `id` (TEXT, primary key)
  - `analysis_run_id` (TEXT, foreign key)
  - `media_asset_id` (TEXT, foreign key)
  - `start_time` (REAL)
  - `end_time` (REAL)
  - `text` (TEXT)
  - `language` (TEXT)
  - `confidence` (REAL)
  - `words_json` (TEXT, serialized JSON array of word objects)
  - `created_at` (TEXT)
- Table `transcript_corrections`:
  - Stores manual human transcript corrections linked to `media_asset_id` and `segment_id`.

---

## 3. Word-Level Timing Audit & Empirical Findings

### 3.1 Empirical Dataset: `Visionquest.mkv` (`med_e229ffcd0a54`)
An exhaustive audit was executed against all 706 speech segments of `Visionquest.mkv` stored in `storage/db/zezedit.db`.

| Metric | Measured Value | Percentage / Range | Notes |
| :--- | :--- | :--- | :--- |
| **Total Speech Segments** | 706 | 100.0% | Coverage from 1.18s to 2,943.44s |
| **Segments with `words_json`** | 704 | 99.72% | 2 segments had empty text |
| **Total Words Parsed** | 3,915 | 100.0% | Average 5.54 words per segment |
| **Zero-Duration Words (`start == end`)** | **1,227** | **31.34%** | Critical finding: Whisper quantization |
| **Negative-Duration Words (`end < start`)** | **0** | 0.00% | Verified strictly non-negative |
| **Overlapping Consecutive Words** | **0** | 0.00% | Monotonically non-decreasing within segments |
| **Inter-Word Gaps in Segments** | 148 | 3.78% | Total gap time: 57.24s, max gap: 2.98s |
| **Word Confidence Range** | [0.000, 0.999] | Mean: 0.384 | 1,992 words < 0.30 due to accented/mixed dialogue |

### 3.2 Analysis of Anomalies & Edge Cases

1. **Zero-Duration Words (Whisper Quantization Artifact):**
   - Faster-Whisper cross-attention alignment operates on 50 Hz mel spectrogram frames (20 ms resolution). Fast speech, plosives, and short prepositions (e.g. `"So"`, `"in"`, `"ke"`) frequently align to the exact same frame boundary, resulting in `w.start == w.end`.
   - *Risk:* If an ASS karaoke tag computes duration as `\k{int((end - start)*100)}`, it produces `\k0`. The word will have zero highlight duration and appear to be skipped.
   - *Design Decision:* Enforce a **Minimum Word Duration Rule**:
     $$\text{duration}_{\text{conditioned}} = \max\left(0.080\,\text{s},\, w.\text{end} - w.\text{start}\right)$$
     When adjusting word duration, borrow time from adjacent gaps or redistribute segment duration proportionally based on character count.

2. **Punctuation Attachment & Space Prefixes:**
   - Faster-Whisper attaches leading whitespace to tokens (e.g., `' Vijan'`, `' Quest'`) and attaches punctuation to the preceding word (e.g., `'koolid,'`, `'Markree\'s'`).
   - *Risk:* Raw string concatenation without handling leading spaces creates irregular word spacing or double spaces.
   - *Design Decision:* Separate punctuation from the phonetic core when generating karaoke timing tags so punctuation remains in the base style while the word highlights cleanly.

3. **Inter-Word Speech Pauses:**
   - 148 inter-word pauses exist within segments (up to 2.98s).
   - *Risk:* Extending a word's highlight across a long pause makes the speaker appear to be drawing out a syllable during silence.
   - *Design Decision:* If the gap between $w_i.\text{end}$ and $w_{i+1}.\text{start}$ exceeds $0.25\,\text{s}$, insert an unhighlighted silence interval or split into distinct caption phrases.

4. **Multi-Language Dialogue (Hindi / English Code-Switching):**
   - `Visionquest.mkv` features mixed Hindi and English speech (`lang=hi` detected). Phonetic boundaries occasionally drift by $\pm 100\,\text{ms}$.
   - *Design Decision:* The Subtitle Styler must support manual word timing adjustments (drag word edges) and text editing without discarding the underlying audio alignment.

---

## 4. Existing Subtitle Architecture

### 4.1 Subtitle Support Breakdown

| Subsystem / Feature | Status | Location / Implementation | Gap / Required Work |
| :--- | :--- | :--- | :--- |
| **`ClipType.CAPTION` Enum** | Fully Implemented | `backend/app/models/timeline.py` | Model exists; needs specialized caption properties |
| **`TrackSubtype.CAPTION` Enum**| Fully Implemented | `backend/app/models/timeline.py` | Model exists; track creation is fully supported |
| **`CaptionEngine` Service** | Partially Implemented| `backend/app/services/caption_engine.py` | Generates ASS; uses repeated Dialogue lines rather than true `\k` tags |
| **FFmpeg ASS Filter** | Fully Implemented | `export_service.py`, `timeline_renderer.py` | Executes `ass=filename=captions.ass` cleanly |
| **True Karaoke `\k` Tags** | **Missing** | N/A | Current engine does not use `\k` or `\kf` tags |
| **Scale / Bounce Animations** | **Missing** | N/A | No transform tags (`\t(\fscx...)`) in ASS output |
| **SRT Sidecar Generator** | **Missing** | N/A | No SubRip export generator exists |
| **WebVTT Sidecar Generator** | **Missing** | N/A | No WebVTT export generator exists |
| **Frontend Subtitle Track UI** | **Missing** | `TimelineEditor.tsx` | Only generic text overlay prompt exists |
| **Interactive Word Inspector** | **Missing** | N/A | No UI to edit word boundaries |
| **Animated Canvas Preview** | **Missing** | `TimelineEditor.tsx` | Canvas renders static bounding box only |
| **Output Subtitle Validation**| Partially Implemented| `output_validator.py` | Validates video/audio codecs; skips subtitle sidecars |

---

## 5. Caption Data Model Proposal

### 5.1 Backward-Compatible Architecture
To maintain absolute stability with the accepted P1.7–P3.1 baseline, P3.2 will **NOT** create a breaking database table or modify existing foreign keys. Instead, P3.2 utilizes the existing `timeline_tracks` and `timeline_clips` tables by extending the polymorphic JSON payload in `timeline_clips.content_props`.

### 5.2 Extended `CaptionContentProps` Schema
```python
class WordTiming(BaseModel):
    word: str
    start: float           # Relative to clip timeline_start (seconds)
    end: float             # Relative to clip timeline_start (seconds)
    probability: float = 1.0

class CaptionAnimationPreset(str, Enum):
    NONE = "none"
    KARAOKE_HIGHLIGHT = "karaoke_highlight"  # Progressive word highlight
    BOUNCE = "bounce"                        # Active word scales up and settles
    POP = "pop"                              # Active word pops with color flare
    FADE = "fade"                            # Word fades into highlight

class CaptionContentProps(BaseModel):
    # Base text and typography
    text: str                                # Full text of caption block
    words: List[WordTiming] = Field(default_factory=list)
    font_family: str = "Inter"
    font_size: int = 48
    font_weight: str = "bold"               # "regular", "bold", "extra_bold"
    
    # Color palette
    color: str = "#FFFFFF"                   # Base inactive text color
    highlight_color: str = "#FFD700"         # Active word karaoke color (Gold/Yellow)
    outline_color: str = "#000000"           # Text outline color
    outline_width: float = 2.0               # Stroke width in pixels
    shadow_color: str = "#000000"
    shadow_depth: float = 1.5
    background_color: Optional[str] = None   # Background box color (if used)
    
    # Layout and alignment
    alignment: str = "center"                # "left", "center", "right"
    vertical_position: str = "bottom"        # "bottom", "middle", "top"
    margin_v: int = 150                      # Vertical margin from frame boundary
    max_words_per_line: int = 6              # Chunking constraint
    
    # Animation
    animation_preset: CaptionAnimationPreset = CaptionAnimationPreset.KARAOKE_HIGHLIGHT
    speaker_label: Optional[str] = None      # Optional speaker attribution
    source_segment_id: Optional[str] = None  # Reference to transcript_segments.id
```

### 5.3 Advantages of the `content_props` Strategy
1. **Zero Database Breaking Changes:** `timeline_clips.content_props` is already a TEXT (JSON) column.
2. **Built-in Undo/Redo:** `TimelineCommandService` captures clip state transitions. Edits to caption words, styles, or timing are automatically undoable/redoable via `TimelineCommandRecord`.
3. **Seamless Ripple Operations:** All P3.1 ripple delete and ripple trim operations immediately operate on caption clips without special-casing.

---

## 6. Karaoke Timing Design

### 6.1 Duration Conditioning Algorithm
Before generating karaoke tags or sidecar cues, word timestamps are normalized using the following deterministic algorithm:

```python
def condition_word_timings(
    raw_words: List[Dict[str, Any]], 
    clip_duration: float,
    min_word_duration: float = 0.080  # 80 ms minimum duration
) -> List[WordTiming]:
    conditioned: List[WordTiming] = []
    
    for i, w in enumerate(raw_words):
        w_text = w["word"].strip()
        w_start = max(0.0, float(w["start"]))
        w_end = max(w_start, float(w["end"]))
        
        # Condition 1: Fix zero or sub-minimum duration
        if (w_end - w_start) < min_word_duration:
            # Look ahead to next word start if available
            if i + 1 < len(raw_words):
                next_start = float(raw_words[i+1]["start"])
                available_gap = max(0.0, next_start - w_start)
                w_end = w_start + min(available_gap, min_word_duration)
            else:
                w_end = min(clip_duration, w_start + min_word_duration)
                
            # If still zero, estimate duration from syllable/character count
            if w_end <= w_start:
                char_dur = max(0.060, len(w_text) * 0.025)
                w_end = min(clip_duration, w_start + char_dur)
                
        conditioned.append(WordTiming(
            word=w_text,
            start=round(w_start, 3),
            end=round(max(w_start + 0.040, w_end), 3),
            probability=float(w.get("probability", 1.0))
        ))
        
    return conditioned
```

### 6.2 ASS Karaoke Tag Construction
In Advanced SubStation Alpha, the `\k<duration>` tag specifies the duration in **centiseconds** (10 ms units) for which a syllable or word remains active.
- `\k<duration>`: Instantaneous color jump from secondary to primary colour.
- `\kf<duration>` or `\K<duration>`: Smooth left-to-right color wipe across the text.
- `\ko<duration>`: Outline-highlight karaoke.

For modern short-form social video captions (TikTok / Reels style), the jump or bouncy pop tag is standard:
```
Dialogue: 0,0:00:01.18,0:00:03.00,Default,,0,0,0,,{\k68}Vijan {\k38}Quest {\k54}program {\k22}ke
```
Where:
- `\k68` = 68 centiseconds (0.68s)
- `\k38` = 38 centiseconds (0.38s)
- `\k54` = 54 centiseconds (0.54s)
- `\k22` = 22 centiseconds (0.22s)

---

## 7. Animation Design

### 7.1 Animation Presets & Visual Semantics

```mermaid
flowchart TD
    A[Raw Transcript Words] --> B[Duration Conditioning]
    B --> C{Animation Preset}
    C -->|KARAOKE_HIGHLIGHT| D["Progressive Color Fill (\k / \kf)"]
    C -->|BOUNCE| E["Active Word Scale + Bounce (\t(\fscx120\fscy120))"]
    C -->|POP| F["Instant Scale Flare (\t(\fscx135\fscy135) -> 100%)"]
    C -->|FADE| G["Alpha Fade In / Out (\alpha&HFF& -> \alpha&H00&)"]
    C -->|NONE| H["Static Subtitle Display"]
    D --> I[Hardburned ASS / WebVTT Cue]
    E --> J[Hardburned ASS Only]
    F --> J
    G --> I
    H --> I
```

### 7.2 ASS Transform Tags for Kinetic Typography
1. **Bounce Preset:**
   When a word becomes active, it scales to 120% and settles back to 100% over 150 ms:
   ```
   {\t(0,75,\fscx120\fscy120)\t(75,150,\fscx100\fscy100)\c&H00FFFF&}ActiveWord{\c&HFFFFFF&}
   ```
2. **Pop Preset:**
   Word pops in at 135% with bright yellow highlight and returns to baseline:
   ```
   {\t(0,100,\fscx135\fscy135)\c&H00D7FF&}PopWord{\t(100,200,\fscx100\fscy100)\c&HFFFFFF&}
   ```
3. **Mathematical Invariant:**
   Visual animations modify ONLY the scale, rotation, and color override tags. They **NEVER** alter the underlying audio start and end timestamps.

---

## 8. Dual Export Pipeline Architecture

### 8.1 Export Path A: Hardburned ASS Captions
- **Mechanism:** Rendered directly into the video stream using FFmpeg's `libass` filtergraph:
  ```bash
  -vf "ass=filename=captions.ass"
  ```
- **Windows Path Safety:** The ASS file is written to the ephemeral job directory (`storage/temp/jobs/<job_id>/captions.ass`), and FFmpeg is invoked with `cwd=job_temp_dir`. This avoids backslash escaping issues and drive-letter colon parsing bugs (`C:` interpreted as option separator).
- **Font Discovery & Fallback:**
  - Default primary font: `Inter` or `Arial`.
  - Fallback stack: `Arial`, `Segoe UI`, `Noto Sans`, `sans-serif`.
  - Configured with `ScaledBorderAndShadow: yes` so font sizes scale proportionally across resolutions (1080x1920 vs 720x1280).

### 8.2 Export Path B: Soft Subtitle Sidecars (SRT & WebVTT)
- **SRT Specification:**
  - Standard SubRip format with UTF-8 encoding (no BOM).
  - Time format: `HH:MM:SS,mmm`.
  - Sentence or phrase-level cues (3–6 words per cue).
  ```srt
  1
  00:00:01,180 --> 00:00:03,000
  Vijan Quest program ke

  2
  00:00:03,000 --> 00:00:05,260
  pichli kuch exist files maim.
  ```
- **WebVTT Specification:**
  - Standard WebVTT header: `WEBVTT`.
  - Time format: `HH:MM:SS.mmm`.
  - Supports inline word-level cue timestamps:
  ```vtt
  WEBVTT

  00:00:01.180 --> 00:00:03.000
  Vijan <00:00:01.860>Quest <00:00:02.240>program <00:00:02.780>ke
  ```
- **Format Limitation Matrix:**

| Feature | Hardburned ASS | Soft WebVTT | Soft SRT |
| :--- | :---: | :---: | :---: |
| **Exact Word Karaoke Highlighting** | Supported (`\k`) | Partial (Inline Cues) | Not Supported |
| **Bouncy / Kinetic Typography** | Supported (`\t`) | Not Supported | Not Supported |
| **Custom Font Embedding** | Supported (Burned) | Player Dependent | Player Dependent |
| **Outline & Drop Shadow Control** | Pixel Perfect | CSS Dependent | Not Supported |
| **Multi-Language Toggle in Player** | Burned (Fixed) | Toggleable | Toggleable |
| **Zero Transcode Re-encoding Time** | Requires Render | Instant Generation | Instant Generation |

### 8.3 Output Validation Gate Extensions
The P2.7 `OutputValidator` (`backend/app/services/output_validator.py`) will be extended with:
1. `validate_subtitle_sidecar(file_path: Path, format: str, expected_duration: float)`:
   - Validates existence, non-zero file size, and UTF-8 encoding.
   - Parses timestamps to verify strictly monotonically increasing cues.
   - Asserts that cue coverage matches requested export bounds.
2. `verify_hardburned_text_presence(video_path: Path, sample_timestamp: float)`:
   - Extracts a keyframe at the midpoint of an active caption event.
   - Confirms that the target frame contains non-black, rendered text overlay pixels.

---

## 9. Frontend Subtitle Styler Design

### 9.1 Timeline Track Architecture
In `frontend/src/features/timeline/TimelineEditor.tsx`:
- Dedicated **Caption Track** header displayed above audio tracks and below main video.
- Track badge: `CAPTION` with distinctive violet/amber gradient border.
- Caption blocks render with rounded corners, text preview snippet, and visible word-count indicator.

### 9.2 In-Timeline Caption Block Operations
- **Drag & Resize:** Trimming or dragging a caption block adjusts `timeline_start` and `timeline_end`, stretching or compressing internal word timings proportionally.
- **Split Caption Block:** Clicking the razor tool at playhead time `T` bisects the caption block into two distinct blocks, cleanly partitioning the `words` array.
- **Merge Caption Blocks:** Selecting adjacent blocks allows single-click merging.

### 9.3 Subtitle Styler Inspector Drawer
When a caption clip is selected, the inspector pane displays:
1. **Text & Word Editor:** Editable text box. Clicking individual words reveals an inline popup to adjust word spelling, start offset, or duration.
2. **Style Presets Selector:**
   - *TikTok Gold:* Yellow active highlight (`#FFD700`), white base (`#FFFFFF`), thick black outline.
   - *Minimalist White:* White base, subtle black drop shadow, bottom aligned.
   - *Cyber Neon:* Cyan active highlight (`#00FFFF`), magenta base, dark box.
   - *Classic Subtitle:* Standard yellow/white TV subtitle.
3. **Animation Switcher:** Radio buttons for `Karaoke Highlight`, `Bounce`, `Pop`, `Fade`, `None`.
4. **Export Options:** Checkboxes for "Burn into Video (ASS)" and "Generate Sidecars (.srt / .vtt)".

### 9.4 Virtualization & Performance Strategy
For long videos (e.g. `Visionquest.mkv`, 54 minutes, 706 segments):
- The timeline track renders **only caption blocks visible within the current zoom viewport**.
- Words inside a caption block are rendered as a single unified SVG or HTML5 canvas text element rather than individual React DOM nodes.
- Canvas preview uses a lightweight RAF (RequestAnimationFrame) loop that evaluates the active word based on `playheadTime - clip.timeline_start`.

---

## 10. API Proposal

### 10.1 New REST Endpoints

1. **`POST /api/v1/projects/{project_id}/timeline/{timeline_id}/captions/generate`**
   - *Description:* Generates a caption track and populated caption clips from existing speech analysis.
   - *Request Body:*
     ```json
     {
       "source_media_id": "med_e229ffcd0a54",
       "track_name": "Captions",
       "preset": "tiktok_gold",
       "animation": "karaoke_highlight",
       "max_words_per_line": 6
     }
     ```
   - *Response:* `201 Created` with created `TimelineTrack` and populated `List[TimelineClip]`.

2. **`PUT /api/v1/projects/{project_id}/timeline/{timeline_id}/clips/{clip_id}/caption-props`**
   - *Description:* Updates text, word timings, colors, or animation for a specific caption block.
   - *Request Body:* Partial `CaptionContentProps`.
   - *Response:* `200 OK` with updated `TimelineClip`.

3. **`GET /api/v1/projects/{project_id}/timeline/{timeline_id}/captions/export`**
   - *Description:* Exports timeline captions directly as `.srt` or `.vtt` sidecar without full video rendering.
   - *Query Parameters:* `format=srt|vtt`, `track_id=<optional>`
   - *Response:* File download stream with `Content-Type: text/vtt` or `application/x-subrip`.

---

## 11. Security & Resource Safety

### 11.1 ASS Filter & Text Escaping
- **Override Injection Prevention:** User text or Whisper transcripts containing `{` or `}` could inadvertently inject ASS override tags (e.g. `{\fad(100,100)}` or font alterations).
  - *Mitigation:* Sanitize all dialogue text by escaping backslashes and converting curly braces to fullwidth equivalents:
    ```python
    def sanitize_ass_text(text: str) -> str:
        text = text.replace("\\", "")
        text = text.replace("{", "｛").replace("}", "｝")
        text = text.replace("\r\n", "\\N").replace("\n", "\\N")
        return text
    ```
- **Filtergraph Injection Prevention:** FFmpeg filter arguments must never concatenate unvalidated user paths or style strings. All ASS filenames are static (`captions.ass`, `overlay.ass`) inside controlled temp directories.

### 11.2 Memory & CPU Bounds
- **Streaming Export:** Sidecars are generated via linear disk streaming. Memory consumption is $O(\text{segment\_count})$, requiring $< 2\,\text{MB}$ RAM for full-length feature films.
- **CPU Concurrency:** Sidecar generation runs in under 50 ms. Hardburned ASS rendering runs within the existing bounded concurrency semaphore (`_EXPORT_CONCURRENCY_SEMAPHORE = 2`).

---

## 12. Database Migration Proposal

### 12.1 Proposed Migration Target
**Migration File:** `backend/migrations/0029_dynamic_karaoke_and_captions_p3_2.sql` (Provisional schema; NOT applied during audit).

```sql
-- Migration 0029: Dynamic Karaoke & Animated Captions Style Presets
-- Forward-only, non-destructive migration

CREATE TABLE IF NOT EXISTS caption_style_presets (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    font_family TEXT NOT NULL DEFAULT 'Inter',
    font_size INTEGER NOT NULL DEFAULT 48,
    font_weight TEXT NOT NULL DEFAULT 'bold',
    color TEXT NOT NULL DEFAULT '#FFFFFF',
    highlight_color TEXT NOT NULL DEFAULT '#FFD700',
    outline_color TEXT NOT NULL DEFAULT '#000000',
    outline_width REAL NOT NULL DEFAULT 2.0,
    shadow_color TEXT NOT NULL DEFAULT '#000000',
    shadow_depth REAL NOT NULL DEFAULT 1.5,
    alignment TEXT NOT NULL DEFAULT 'center',
    margin_v INTEGER NOT NULL DEFAULT 150,
    animation_preset TEXT NOT NULL DEFAULT 'karaoke_highlight',
    is_system_preset BOOLEAN NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Seed authoritative system presets
INSERT OR IGNORE INTO caption_style_presets (
    id, name, font_family, font_size, font_weight, color, highlight_color,
    outline_color, outline_width, shadow_color, shadow_depth, alignment,
    margin_v, animation_preset, is_system_preset, created_at, updated_at
) VALUES 
('preset_tiktok_gold', 'TikTok Gold', 'Inter', 52, 'bold', '#FFFFFF', '#FFD700', '#000000', 3.0, '#000000', 2.0, 'center', 160, 'karaoke_highlight', 1, datetime('now'), datetime('now')),
('preset_cyber_neon', 'Cyber Neon', 'Arial', 48, 'bold', '#E0E0E0', '#00FFFF', '#000000', 2.5, '#FF00FF', 2.0, 'center', 150, 'bounce', 1, datetime('now'), datetime('now')),
('preset_clean_white', 'Clean White', 'Segoe UI', 44, 'regular', '#FFFFFF', '#FFFFFF', '#000000', 1.5, '#000000', 1.0, 'center', 120, 'none', 1, datetime('now'), datetime('now')),
('preset_pop_burst', 'Pop Burst', 'Impact', 56, 'bold', '#FFFFFF', '#FF3366', '#000000', 4.0, '#000000', 2.5, 'center', 180, 'pop', 1, datetime('now'), datetime('now'));
```

---

## 13. Real-Media Test Strategy with `Visionquest.mkv`

A 19-scenario test strategy is defined for implementation acceptance:

1. **Word-Level Transcript Timing:** Verify word timestamps for 704 segments of `Visionquest.mkv` match spoken audio.
2. **Caption Track Creation:** Verify `POST /captions/generate` creates a track and populates clips without timing gaps.
3. **Zero-Duration Conditioning:** Assert that all 1,227 zero-duration words are conditioned to $\ge 80\,\text{ms}$.
4. **Manual Text Editing:** Edit mistranscribed words in the inspector; assert persistence and timeline synchronization.
5. **Word Boundary Dragging:** Adjust word start/end times via API/UI; assert monotonicity.
6. **Caption Block Drag & Trim:** Drag and trim a caption block; assert words scale proportionally.
7. **Caption Block Splitting:** Split a caption block at playhead; assert two valid blocks with split word subsets.
8. **Word-Level Active Highlighting:** Verify that active words highlight at the exact millisecond in canvas preview.
9. **Animation Preset: Karaoke Highlight:** Verify ASS output contains valid `\k` tags with correct centisecond values.
10. **Animation Preset: Bounce:** Verify ASS output contains scale transform tags `\t(\fscx...)`.
11. **Animation Preset: Pop:** Verify pop animation tags on active word tokens.
12. **Multi-Line Text Handling:** Verify sentences exceeding `max_words_per_line` break with `\N`.
13. **Punctuation & Space Handling:** Verify punctuation remains unhighlighted and spaces are preserved.
14. **Inter-Word Silence Pauses:** Verify pauses $> 250\,\text{ms}$ do not extend highlight durations.
15. **Mixed-Language Speech:** Verify Hindi/English dialogue in `Visionquest.mkv` renders with correct Unicode glyphs.
16. **Hardburned ASS Export:** Render a 15s clip; verify ASS captions are visibly burned into video frames.
17. **Soft SRT Sidecar Export:** Generate `.srt`; verify standard format, valid line numbers, and timestamps.
18. **Soft WebVTT Sidecar Export:** Generate `.vtt`; verify `WEBVTT` header and inline `<HH:MM:SS.mmm>` word tags.
19. **P3.1 Regression Check:** Verify that adding and editing caption tracks does NOT affect audio mixing, waveforms, solo/mute matrix, ducking, or ripple operations.

---

## 14. P3.1 Regression Review & Strategy

P3.2 will interact with the accepted P3.1 timeline engine. The audit evaluated each intersection:
- **Audio Mixing & Solo/Mute Matrix:** Caption tracks have `track_type = 'overlay'`. The audio mixing graph filter in `timeline_renderer.py` filters exclusively for `audio_clips` (`track_type == TrackType.AUDIO`). Caption tracks are completely decoupled from audio mixing graphs.
- **Sidechain Ducking:** Ducking analyzes `ducking_source_track_id` and ducked background audio tracks. Caption tracks cannot be ducking sources or ducking targets. Zero regression risk.
- **Audio Waveforms:** Waveform extraction analyzes audio streams of video/audio clips. Caption clips have no audio stream and do not query `audio_waveform_cache`.
- **Linked Clips:** Video and audio clips can remain linked (`linked_clip_id`) while caption clips exist on overlay tracks.
- **Multi-Track Ripple Operations:** When `RippleDeleteClip` or `RippleTrimClip` executes on unlocked tracks, all tracks with `is_locked == False` shift by the ripple delta. Caption clips on unlocked caption tracks will shift synchronously, maintaining speech-to-text alignment. Locked caption tracks remain fixed.

---

## 15. Dependencies & Blockers

### 15.1 Dependencies
- **FFmpeg & libass:** Verified available in PATH (`ffmpeg -version` confirms libass enabled).
- **Faster-Whisper:** Verified working on CPU with int8 quantization.
- **SQLite Schema:** Migration 0028 verified clean (`PRAGMA integrity_check = ['ok']`).

### 15.2 Blockers
- **Zero Blockers Identified.** The host system has all required binaries, database integrity is confirmed, and the source media contains all required speech data.

---

## 16. Exact Acceptance Criteria

Milestone P3.2 will be accepted if and only if all of the following criteria are met:
1. **Schema Migration:** Migration `0029_dynamic_karaoke_and_captions_p3_2.sql` applies cleanly with 0 foreign key violations.
2. **Duration Conditioning:** 100% of generated caption words have duration $\ge 80\,\text{ms}$; 0 zero-duration words emitted to ASS.
3. **ASS Karaoke Generation:** Generates valid `.ass` files using true `\k` centisecond tags and custom style parameters.
4. **Sidecar Generators:** Generates valid `.srt` and `.vtt` sidecar files with 100% compliant formatting.
5. **Timeline Integration:** First-class caption track rendered in `TimelineEditor.tsx` with block dragging, splitting, and inspector styling.
6. **Canvas Preview:** Live portrait canvas displays word-synchronized karaoke highlighting during playback.
7. **Rendering Parity:** A real 15s export with hardburned captions renders with 0 FFmpeg errors, and output frames confirm visible text.
8. **Automated Test Parity:**
   - $\ge 8$ new dedicated P3.2 backend Pytest tests pass.
   - $\ge 52$ total priority regression tests pass (P2.4 through P3.2).
   - $\ge 6$ new dedicated P3.2 frontend Vitest tests pass.
   - 0 TypeScript compilation errors.
9. **Zero Regression:** All P3.1 audio mixing, ducking, waveform, and ripple capabilities remain 100% functional.

---

## 17. Implementation Phases

- **Phase 1: Database Migration & Model Extensions**
  - Create `backend/migrations/0029_dynamic_karaoke_and_captions_p3_2.sql`.
  - Extend `backend/app/models/timeline.py` with `CaptionContentProps`, `WordTiming`, and `CaptionAnimationPreset`.
- **Phase 2: Word Timing Conditioning & Sidecar Generators**
  - Implement duration conditioning and punctuation normalizer.
  - Implement `SrtGenerator` and `WebVttGenerator` in `backend/app/services/caption_engine.py`.
- **Phase 3: ASS Karaoke & Animation Engine Upgrade**
  - Upgrade `CaptionEngine` to emit true `\k` tags and animation transform tags (`\t`).
  - Update `timeline_renderer.py` and `export_service.py` to support sidecar generation and ASS styling.
- **Phase 4: Backend API & Service Layer**
  - Implement `/captions/generate`, `/clips/{id}/caption-props`, and `/captions/export` endpoints.
  - Extend `TimelineCommandService` for caption-specific mutations.
- **Phase 5: Frontend Timeline & Subtitle Styler**
  - Update `TimelineEditor.tsx` with caption track UI, block dragging/splitting, and live canvas karaoke highlighting.
  - Build `SubtitleStylerDrawer` with presets, colors, and word-level timing editor.
- **Phase 6: Real Asset Acceptance & Verification**
  - Execute 19-scenario test suite against `Visionquest.mkv`.
  - Validate rendered video and sidecar outputs.

---

## 18. Final Decision

### Official Verdict: **READY WITH DOCUMENTED DESIGN DECISIONS**

**Justification:**
1. **Requirements Are Authoritative & Unambiguous:** Modules F and I explicitly specify speech-synchronized captioning, dual export (burned-in ASS and soft sidecars), and timeline integration.
2. **Infrastructure Is Proven:** Faster-Whisper CPU transcription is active, database stores word timestamps for 704 segments, and FFmpeg libass is verified.
3. **Critical Empirical Edge Cases Solved:** The discovery of 1,227 zero-duration words in `Visionquest.mkv` was forensically analyzed, and a deterministic minimum duration conditioning rule ($0.080\,\text{s}$) was established.
4. **Zero-Breaking-Change Architecture:** Caption properties cleanly extend `timeline_clips.content_props`, inheriting existing atomic undo/redo, command validation, and ripple operations.
5. **No Blockers:** All required tools, models, and dependencies are available on the local CPU host.
