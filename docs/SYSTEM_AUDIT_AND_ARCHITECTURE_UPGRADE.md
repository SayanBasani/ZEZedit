# ZezEdit Full-System Architectural Audit & Pro-Grade Upgrade Blueprint

**Audit Date:** 2026-12-28  
**Scope:** End-to-end read-only inspection of ZezEdit Backend (`backend/app/**`), Vision/TTS Assets (`storage/models/**`), and Frontend (`frontend/src/**`), benchmarked against modern open-source production pipelines (**TransNetV2**, **Demucs / HPSS**, **WhisperX**, **ByteTrack / Kalman + Hungarian**, **librosa / madmom beat & chroma tracking**, **2-pass EBU R128 `-14 LUFS` mastering**, **OpusClip / DaVinci-style smart reframing & safe-zone captions**).  
**Status:** 📋 **Audit & Architecture Specification ONLY — Zero Code Changes Executed.**

---

## 1. Executive Summary: What Is Strong vs. Where Precision Breaks

### What Is Already Strong
- **Local-first modular NLE + SQLite persistence:** Deterministic job orchestration (`paused`/`running`/`queued`/`cancelled`/`interrupted`), crash recovery, Windows subprocess suspend/resume, single-pass FFmpeg pipe scanning (`anime_action_analyzer.py`), and RFC 7233 byte-range media streaming.
- **Zero-GPU Anime & Neural Vision Foundations:** `face_detection_yunet_2023mar.onnx` (232 KB), `face_recognition_sface_2021dec.onnx` (38.7 MB), `anime_face_detect_v1.4_n.onnx` (12.1 MB), Kokoro-82M (`kokoro-v1.0.onnx` 325 MB), and `edge-tts` (`hi-IN` + Multilingual) are installed locally.
- **33-Style Unified Timeline Compiler + Non-Destructive Audio Stem Swap:** All 33 styles compile into editable `TimelineRecord` tracks (`editing_plan_compiler.py`) and preserve immutable `{export_id}_base_no_music.m4a` stems for fast `-c:v copy` song swapping (`export_song_swap_service.py`).

### Critical Production Faults Discovered (Silent Data Loss & Desync)
1. **Analysis Telemetry Wiped Before Persistence (`analysis_pipeline.py:1745`):** Stage 10 reassigns `stage_details = { ... }`, erasing `anime_action_telemetry`, `audio_prosody`, `characters`, and `narrative_graph_edges` before saving `stage_details_json`. Consequently, `universal_moment_index.load_anime_action_telemetry` always reads `{}` on newly analyzed videos!
2. **Matched/Pinned Music Hook Windows Overwritten (`creative_style_planner.py:1662-1736`):** `generate()` resolves the winning song hook `[m_start, m_end]` cleanly, then passes `req.music_start_time`/`req.music_end_time` (`None`) into Action, Character, Beat-Sync, Velocity, Sports, Travel, and Viral planners—which replace them with default track recommendations.
3. **`xfade` Transition Overlap Desyncs SFX, Stickers, Captions & Voiceover (`editing_plan_compiler.py:505-551` vs `timeline_renderer.py:912-914,1282,1464`):** Compiler places overlays/SFX/VO on non-overlapping `cursor += dur` timestamps while FFmpeg `xfade`/`acrossfade` shortens video clips by clamped `t_dur` and audio by *unclamped* `t_dur`.
4. **Inverted ASS Karaoke Colors (`caption_engine.py:141-142,236-237`):** `PrimaryColour` is assigned the base text color and `SecondaryColour` the highlight color—the exact opposite of ASS v4+ `\k`/`\kf` semantics—causing spoken words to highlight *backwards* (gold before spoken → white while spoken).
5. **Diversity Fallback Strips Style Effects (`creative_style_planner.py:2382`):** When post-plan Jaccard overlap fails, `rebuilt = self._to_segments(alt_pick, style_cfg)` overwrites the entire timeline with plain flat cuts—discarding flashes, B&W freeze frames, velocity speed ramps, beat sync, and layout splits.
6. **Hindi Script Gen Forced to English (`CreativeGenerateRequest` vs `ScriptGenerateRequest`):** Modal defaults to `voiceLanguage = 'hi'`, but `creative_style_planner.py:1988-1998` omits `language`, causing Ollama/fallback scripts to generate English prose read aloud by `hi-IN` voices.
7. **954 KB `VideoEditDashboard` Bundle Bloat:** Static imports of `GenerateShortModal` → `Avatar3DPickerCard` → `three`, plus `TimelineEditor` and `CreativeStudioView`, duplicate lazy chunks into one ~954 KB bundle.

---

## 2. Industry Cross-Check Matrix

| Subsystem | Industry / Open-Source Benchmark | ZezEdit Current Implementation | Verified Gap |
| :--- | :--- | :--- | :--- |
| **Shot Boundary Detection** | **TransNetV2** / PySceneDetect AdaptiveDetector + dissolve & fade detection | FFmpeg `gt(scene,0.35)` + `5 fps` flash filter (`scene_detector.py:58,97`) | Misses dissolves/gradual fades; `black_drop` suppresses real fade-to-black cuts; no `max_scene_duration`; 1 subprocess per thumbnail |
| **Action vs Camera Pan** | Global affine motion compensation (`estimateAffinePartial2D`) + dense optical flow on all action spans | `absdiff` Sakuga score + Farneback on **max 8 windows** (`anime_action_analyzer.py:711`) | Smooth camera pans score high and consume the 8 Farneback slots; windows #9+ remain unrefined |
| **OP/ED & Credits Filtering** | Intro/outro structural + lyric/text-banner suppression | None (`visual_understanding.py:187` indexes `on_screen_text` as story cue) | High-energy anime OP/ED credits win action weighting and contaminate highlight pools |
| **Character Re-ID & Tracking** | **ByteTrack** (Kalman + Hungarian 2-stage) + lighting-normalized Re-ID embeddings + cached detectors | Recreated YuNet per frame (`neural_person_detector.py:158`), raw crown HSV, recreated `TrackerMIL` (`max 2`, `subject_tracker.py:458,521`), spatial-only `CharacterService` | False merges under colored anime lighting; identity loss across occlusions; `CharacterService` skips neural Re-ID |
| **Speaker-Face Binding** | Acoustic speaker diarization (**ECAPA-TDNN** / PyAnnote) + lip-region active-speaker optical flow | Pause-alternating `"Speaker 1"`/`"Speaker 2"` + whole-bbox sparse `absdiff` (`character_reid.py:136`) | Background movement or head turns win speaker attribution |
| **Music Source Separation** | **Demucs** / HPSS vocal & SFX isolation before rhythm/mood analysis | Direct `-vn -acodec libmp3lame` extract (`music_import_service.py:589`); `DemucsSeparationAdapter` is a stub | Dialogue & SFX from video-extracted songs corrupt BPM, beat grid, drops & mood |
| **Micro-Cut & Velocity Beat Sync** | Unused sub-window slicing + beat-locked speed integration (`source_dur = ∫ speed dt`) | Modulo reuse `pool[slot_idx % len(pool)]` (`beat_sync_planner.py:230`); speed applied *after* beat-lock | Identical repeated frames in micro cuts; velocity/slow-mo drifts off the beat grid |
| **Speech, Hinglish & Captions** | **WhisperX** wav2vec2 forced alignment, VAD (`silero`), ASS `\k` proper polarity, UI safe zones | `whisper tiny-int8`, `vad_filter=False`, inverted ASS `\k` colors, static `speed=1` mapping | Hinglish mis-transcription when MKV tagged `eng`, backwards karaoke, collision with PiP/split/UI |
| **Mastering & Color** | 2-pass linear `-14 LUFS`, VFR-to-CFR `-fps_mode`, BT.709 / Hable HDR→SDR tonemapping, single HW/CPU fallback | Single-pass dynamic `loudnorm`, double-normalized on song swap, forced `yuv420p` (`p010le` truncated) | Clips lose dynamic range on swap; 10-bit anime HDR washed out; piecewise speed `T` offset bug |

---

## 3. Deep Subsystem Findings, Faults & Target Architecture

### A. Video Understanding, Scene Boundaries & Narrative Semantics
**Audited Files:** `analysis_pipeline.py`, `scene_detector.py`, `anime_action_analyzer.py`, `frame_sampler.py`, `visual_understanding.py`, `universal_moment_index.py`, `narrative_taxonomy.py`, `narrative_graph.py`.

1. **Verified Faults & Root Causes:**
   - **Telemetry persistence wipe (`analysis_pipeline.py:1745`):** Stage 10 creates a brand-new `stage_details = { ... }` dict, dropping `anime_action_telemetry`, `audio_prosody`, `characters`, and `narrative_graph_edges`.
   - **Python `<3.14` annotation hazard + dead code (`analysis_pipeline.py:13,61,167,598-606`):** `Callable` and `sqlite3` are missing from imports (masked on Python 3.14 PEP 649 lazy annotations unless `get_type_hints` runs); lines `598-606` are unreachable after `return run_id`.
   - **Broken run cloning (`analysis_pipeline.py:165-370`):** `_clone_analysis_run` skips `scene_narrative_metadata`, `narrative_characters`, and `narrative_scene_edges`, and writes source `scene_id`/`frame_id` directly (`lines 338, 361`) instead of remapping via `scene_id_map`.
   - **Coverage truncation (`analysis_pipeline.py:1204-1381`):** `target_strips` is capped at `12`/`36`/`72` strips (leaving ~88% of a 300-scene episode absent from `scene_narrative_metadata` and `NarrativeBeatNode`), while `actual_vision_model_frames` (`:1394`) counts `VisualObservation` rows instead of unique strips and double-processes strip start/end frames as `local_cv_detector`.
   - **Scene cuts & flashes (`scene_detector.py:58,97,188,230`, `anime_action_analyzer.py:266,711`):**
     - `black_drop` (`luma_delta <= -46, luma_mean <= 40`) is added to `flash_timestamps`, causing `scene_detector` to erase real fade-to-black cuts within `±0.28s`. Slow dissolves (`>0.5s`) and >20s continuous takes (`no max_scene_duration`) remain unsplit.
     - VFR timestamp drift in `frames_scanned / fps_val` (`anime_action_analyzer.py:180`); per-scene `ffmpeg` thumbnail spawns (`scene_detector.py:230`) & `cv2.VideoCapture.set` seeks (`:188`) slow long videos.
     - `max_optical_flow_windows=8` leaves lower-ranked action peaks unrefined (`camera_pan_suspect` cannot fire on windows 9+); `absdiff` Sakuga scoring lets fast camera pans hijack top 8 optical-flow slots.
   - **VLM & Taxonomy (`visual_understanding.py:126,197,256,388`, `narrative_taxonomy.py:320`, `narrative_graph.py:43,265,458`):**
     - `num_predict=240` truncates 10-key JSON on `qwen3-vl:4b-instruct`, triggering fallback parsing and losing `camera_shot`/`character_count`. Three consecutive failures disable Ollama for the entire remainder of the run.
     - `"calm_dialogue"` (`visual_understanding.py:388`) does not exist in `ACTION_TAXONOMY`.
     - `kw in text_lower` substring matching (`narrative_taxonomy.py:320`) causes false tags: `"hit"` in `"white"`, `"win"` in `"window"`/`"winter"`, `"car"` in `"care"`, `"mad"` in `"made"`, `"cry"` in `"crystal"`, `"love"` in `"glove"`, `"run"` in `"trunk"`.
     - `_SETUP_CUES` (`"?"`) → `_PAYOFF_CUES` (`"!"`) awards `+0.38` causal coherence (`narrative_graph.py:265`) without character/topic overlap; `extract_content_tokens` (`:43`) is ASCII `[a-zA-Z]{3,}` (empty for Hindi/Japanese text); `select_coherent_montage_threads` (`:458,470`) assigns `pair_edges[-1]` rather than cumulative thread coherence.

2. **Target Architecture & Fix Design (`ZE-28.1` + `ZE-28.2`):**
   - Preserve telemetry via `stage_details.update(...)`, repair `_clone_analysis_run` FK remapping + missing tables, remove dead code/add imports, and ensure **100% of `video_scenes`** receive synthesized `scene_narrative_metadata` + `NarrativeBeatNode` entries (telemetry + prosody + Re-ID + transcript) even when beyond VLM `strip_budget`.
   - Upgrade `anime_action_analyzer.py` + `scene_detector.py` to a **unified single-pass FFmpeg decode** extracting: hard cuts + cumulative dissolve detector (`0.4–2.0s`), sustained dark fade-to/from-black detector (`luma <= 16` for `>= 0.35s` kept as real cuts, NOT `flash_timestamps`), `max_scene_duration = 18.0s` motion/silence splits, global affine pan subtraction (`cv2.estimateAffinePartial2D` on sparse corners) before ranking Sakuga windows, lightweight Farneback across *all* windows above threshold, single-pass batch thumbnail generation, and **OP/ED/Credits classifier** (`structural episode position + high non-speech music density + horizontal title-text edges`).
   - Switch `narrative_taxonomy.py` to precompiled `\b...\b` word-boundary regexes + explicit `op_ed_credits`, `fade_transition`, `camera_pan` labels; support Unicode `\w{2,}` tokens and pairwise thread coherence in `narrative_graph.py`; expand VLM `num_predict=420` with JSON repair & circuit-breaker cooldown (`retry after 5 strips` instead of permanent disable).

---

### B. Character Detection, Neural Re-ID, Tracking & Target-Person Locking
**Audited Files:** `neural_person_detector.py`, `character_reid.py`, `subject_tracker.py`, `character_service.py`, `framing_engine.py`, `reframing_renderer.py`, `creative_style_planner.py`.

1. **Verified Faults:**
   - **Detector & Tracker overhead / reset:** `_detect_yunet_faces` (`neural_person_detector.py:158`) recreates `cv2.FaceDetectorYN_create` on every frame; `SubjectTracker` (`:458,521`) caps `TrackerMIL` at 2 tracks and re-initializes trackers on every matched frame, wiping online adaptation. Sobel/absdiff stages (`:183-287`) fire false boxes on panning backgrounds.
   - **Anime Re-ID color shift & centroid drift:** Anime detections lack SFace (`128-D` = 0); crown HSV (`:452-493`) breaks under dramatic colored lighting (sunset/aura/night), while greedy running-mean centroid clustering (`character_reid.py:181-226`) permanently corrupts centroids on one false merge.
   - **Disconnected `CharacterService` (`character_service.py:189,345,390`):** Clusters candidates purely by `time_gap <= 3.5s` and box proximity (ignoring `extract_neural_person_descriptor`), spawns sequential per-frame `ffmpeg` subprocesses, opens a SQLite connection per frame, and writes stale `'opencv_haar'` labels.
   - **Broken Speaker-Face Binding (`speech_segmentation.py:105`, `character_reid.py:136`):** Pause alternation (`>=0.96s`) acts as speaker diarization, while sparse strip whole-box `absdiff` selects whoever moved their arm/head rather than who is speaking.
   - **Reframing & Target-Lock Truncations:**
     - `_apply_target_person_focus_crops` (`creative_style_planner.py:1027`) hardcodes `segments[:10]`, probes only **1 midpoint frame**, fails on relative `storage_path`, and skips when `layout_template` is set (`L2305`).
     - `framing_engine.py:280-288` clamps X pan velocity (`50%/s`) but **not Y velocity**; `two_person`/`group` (`L153-185`) center between distant speakers (`spread_x > 0.95*crop_w`) cropping empty background instead of alternating active speaker or splitting 2-up.
     - `reframing_renderer.py:80-81` reuses `simplified[0].crop_w/crop_h` across all keyframes, silently discarding manual zoom keyframes, and caps keyframes at 16 (`L16-52`).

2. **Target Architecture (`ZE-28.3`):**
   - Cache YuNet `FaceDetectorYN` + ONNX sessions (`DirectML`/`CUDA`→`CPU` EP); wire `CharacterService` to `extract_neural_person_descriptor` + batch frame reads.
   - Upgrade `CharacterReIDEngine` to **gray-world illumination-normalized `a*b*` + multi-zone hair/skin/torso descriptors**, modality-specific thresholds (`0.60` SFace vs `0.78` appearance-only), and **Pass-2 Agglomerative Clustering** with same-frame cannot-link constraints.
   - Upgrade `SubjectTracker` to **Kalman `[cx,cy,a,h,vx,vy,va,vh]` + `scipy` Hungarian + ByteTrack two-stage matching** after global camera-motion compensation.
   - Fix **Speaker-Face Binding** with acoustic speaker embedding clustering (MFCC/ONNX ECAPA-TDNN over `speech_turns`) + short burst lip/mouth-region motion windows around dialogue turns.
   - Remove the `[:10]` cap and relative-path bug in `_apply_target_person_focus_crops`, track multi-sample X/Y pan trajectory + zoom `crop_w/h` interpolation in `reframing_renderer.py`, clamp Y pan velocity in `framing_engine.py`, and add auto active-speaker cutover / top-bottom 2-up split for wide `two_person` shots.

---

### C. Music Intelligence & Video-to-Music Stem Separation
**Audited Files:** `music_import_service.py`, `music_analyzer.py`, `music_metadata.py`, `music_hooks_service.py`, `viral_assets_service.py`, `voice_studio/providers.py`.

1. **Verified Faults:**
   - **No stem isolation for video-extracted songs (`music_import_service.py:589`):** Extracting audio from a movie/anime video dumps raw dialogue + punches + background score into `music_analyzer.py`, corrupting onset flux, BPM, drop detection, spectral centroid, and mood classification. `DemucsSeparationAdapter` (`voice_studio/providers.py:131`) is an unimplemented stub.
   - **Silent mood feature loss (`music_analyzer.py:985-998`):** Second `compute_multimood_scores` call omits `major_minor_balance`, discarding chroma major/minor harmony features whenever `track_mood_hints` exist.
   - **Broken drop replacement comparator (`music_analyzer.py:601-608`):** Compares unnormalized `jump` against normalized `drops[-1].strength`.
   - **Incomplete style-to-music tables (`viral_assets_service.py:92-111,418-440`):** `_STYLE_AUDIO_TARGETS` only maps 17/33 styles and `_STYLE_DEFAULT_MOODS` 21/33; `creative_style_planner.py:1612-1629` infers mood from unfiltered `pool_summaries` before style filtering; `_select_best_hook_window` (`:608`) inflates `end_time` instead of returning exact hook bounds.

2. **Target Architecture (`ZE-28.4`):**
   - Integrate optional CPU-feasible **Demucs (`htdemucs` ONNX/PyTorch when installed) + lightweight FFT/HPSS harmonic-percussive + center-channel dialogue suppression fallback** for `source_type="video_extract"` tracks so BPM, beat grid, and drops lock onto clean instrumental/percussion stems (saving separated instrumental/vocal stems on disk for cleaner remixing).
   - Fix `major_minor_balance` propagation (`analyze_track`), normalized drop strength comparison, complete all 33 entries in `_STYLE_AUDIO_TARGETS` / `_STYLE_DEFAULT_MOODS`, infer target mood *after* style filtering/keyword context, and return exact hook bounds + loop support for short hooks.

---

### D. Short Generator, 33 Artistic Styles, Scene Cuts & Duration Precision
**Audited Files:** `style_registry.py`, `creative_style_planner.py`, `viral_style_planner.py`, `content_style_planner.py`, `beat_sync_planner.py`, `advanced_visual_planner.py`, `custom_prompt_planner.py`, `editing_plan_compiler.py`, `creative_batch_service.py`, `highlight_discovery.py`.

1. **Verified Faults:**
   - **Matched/pinned hook overwrite (`creative_style_planner.py:1662-1736`):** Overwrites `m_start, m_end` by passing `req.music_start_time / req.music_end_time` (`None`) instead of resolved `m_start, m_end`.
   - **Transition offset desync (`editing_plan_compiler.py:505-551` vs `timeline_renderer.py:912,1282,1464`):** Compiler accumulates full `dur` while Renderer trims by video-clamped `t_dur` and audio-unclamped `t_dur`, shifting every downstream SFX/text/sticker/voiceover event early.
   - **Micro-cut duplicate frames (`beat_sync_planner.py:230-231`):** `pool[slot_idx % len(pool)]` repeats identical `source_in..source_out` slices instead of carving unused sub-windows from long action clips.
   - **Speed ramps breaking beat sync (`content_style_planner.py:464-478`, `creative_style_planner.py:1736`, `viral_style_planner.py:249`):** `sports_highlight` & `velocity_edit` alter speeds *after* beat-locking without rescaling `source_out - source_in`; `twixtor_scenic_aesthetic` without music fails to adjust `source_out - source_in` for `0.72x` slow-mo (`+38.9%` duration overrun) and `_peak_subclip` skips duplicate/wrapped scenes.
   - **Post-plan diversity flattening (`creative_style_planner.py:2382`):** `_to_segments(alt_pick, style_cfg)` strips style VFX/ramps/layouts/beat-sync when diversity retry fires.
   - **Duration defaults & Pool limit (`creative_style_planner.py:217,693,704-735`):** Always defaults to `30.0s` ignoring `StyleDefaults.recommended_duration_sec` unless explicit; `_load_moment_pool(limit=200)` drops calm/dialogue scenes on long videos; `video_scenes` fallback omits prosody/anime telemetry for mood/emotional/trailer/transition styles; `content_style_planner.py` can overshoot media duration (`+0.35s`) or create jagged jumps in `transcript_based`.

2. **Target Architecture (`ZE-28.5`):**
   - Pass resolved `(m_start, m_end)` explicitly into all planners (`creative_style_planner` + `beat_sync_planner` + `viral_style_planner`) and preserve them cleanly.
   - Upgrade `beat_sync_planner` with a **Non-Repeating Sub-Window Slicer** (tracks consumed intervals per asset/scene, pulls peak subclips centered on impact/audio markers without repeating frames until every unique sub-window is exhausted) and **Speed-Invariant Beat Solver** (`source_dur = slot_dur * integral(speed)` so ramped/slow-mo clips land on exact downbeats).
   - Unify transition timekeeping in `editing_plan_compiler.py` (`effective_timeline_duration` subtracting clamped `t_dur` before emitting SFX/overlays/VO/BGM) and unify clamping in `timeline_renderer.py` audio `acrossfade`.
   - Fix `creative_style_planner.py` post-plan diversity retry to invoke the active style planner on `alt_pick`, honor `StyleDefaults.recommended_duration_sec` when `target_duration_sec` is unset, expand `_load_moment_pool` stratified across action + dialogue + emotion buckets, add `aloop` for short BGM hooks, and integrate `highlight_discovery` signals transparently.

---

### E. Captions / Subtitles, Hinglish Speech, Voice Studio & Multi-Track Ducking
**Audited Files:** `transcription.py`, `speech_segmentation.py`, `word_timing_service.py`, `caption_engine.py`, `caption_service.py`, `voice_studio/tts_service.py`, `voice_studio/avatar_presenter.py`, `voice_studio/avatar_generator.py`, `voice_studio/avatar_3d/*`, `api/v1/voice_studio.py`.

1. **Verified Faults:**
   - **Caption / Karaoke Engine:**
     - **Inverted ASS karaoke colors (`caption_engine.py:141-142,236-237`)** sweep spoken words backwards.
     - Intra-chunk pauses are omitted between `{\k<cs>}` word tokens (`:325-369`), causing highlights to lead speech.
     - Hardcoded `Bold=-1` (`:263`), unimplemented `"sentence"`/`bounce`/`pop`/`smooth_color` modes (`:171-179`), broken speed/xfade/VOICEOVER timing projection in `caption_service.py:253-291`, and no pixel-width / `max_lines` / layout safe-zone avoidance (`blur_stack_vs`, `split_50_50`, `meme_card`, PiP, Shorts UI zones).
   - **ASR & Hinglish:**
     - `WhisperTranscriber` hardcodes `tiny-int8`, `beam_size=1`, `vad_filter=False`, locks chunk-1 language across long videos, trusts noisy MKV `"eng"` metadata tags, lacks Hindi danda `"।"` in `speech_segmentation.py:81`, and lacks Devanagari font fallback.
   - **Voice Studio & Hindi Scripts:**
     - `CreativeGenerateRequest` lacks `language`, causing `creative_style_planner.py:1988` to generate English scripts for Hindi voices (`hi-IN-SwaraNeural` / `hf_alpha`); `tts_service.py` skips Kokoro emotion blending on `hf_`/`hm_` (`:843`), only checks English emotion regexes (`:771`), and strips `[pause ...]` markers in `edge-tts` (`:620`).
     - `avatar_presenter.py` & `avatar_generator.py` (`cpu_photo_rig`) only animate breathing scale/sway without lip motion; `avatar_3d/service.py:87` lacks path-containment check on `req.audio_path`; `api/v1/voice_studio.py:3,532` lacks `Dict`/`Any` imports (fails under Python `<3.14` or `get_type_hints`).
   - **Ducking:** `TimelineRenderer:1372,1632` ducks only **one** track (`bgm` OR `source_audio`) with hardcoded `sidechaincompress`, leaving `source_audio` unducked when `music_mode="none"` + voiceover is active.

2. **Target Architecture (`ZE-28.6`):**
   - Swap `PrimaryColour`/`SecondaryColour` in `CaptionEngine`, insert inter-word silent `{\k}` pause spacers, obey `font_weight`/`max_lines`/pixel wrapping, add **Layout & Safe-Zone Auto-Positioner** (reads active `layout_template`, top hook banner, and PiP box to guarantee zero text overlap), and project word timestamps through clip `speed_segments`, `xfade` offsets, and `VOICEOVER` transcripts.
   - Upgrade `WhisperTranscriber`: enable Silero/FFmpeg VAD by default, probe spoken audio rather than trusting container language tags, add selectable `small`/`medium` models + Hinglish/Devanagari `initial_prompt` + `"।"` sentence boundary + Devanagari ASS font fallback (`Noto Sans Devanagari` / `Nirmala UI`).
   - Forward `language` cleanly from `GenerateShortModal` → `CreativeGenerateRequest` → `ScriptGenerateRequest`, add multilingual/Hindi script & emotion-cue templates + chunked per-sentence SSML prosody in `edge-tts`, implement **keypoint jaw/mouth warp on `cpu_photo_rig`** + audio containment guard + `Dict`/`Any` imports in `api/v1/voice_studio.py`, and upgrade `TimelineRenderer` to multi-bus ducking (`amix(voiceover + source_dialogue)` key → ducks both `bgm` and `sfx`).

---

### F. FFmpeg Timeline Renderer, VFR/CFR, Color Space & Broadcast Audio Mastering
**Audited Files:** `media_probe.py`, `timeline_renderer.py`, `export_service.py`, `export_song_swap_service.py`, `hardware_acceleration.py`, `audio_pipeline.py`.

1. **Verified Faults:**
   - **VFR drift & montage gaps:** `media_probe.py:252` doesn't capture `avg_frame_rate != r_frame_rate` or `color_space/color_transfer/color_primaries`; `export_service.py` montage `xfade` omits per-clip `fps=` CFR normalization; no `-fps_mode` flag used.
   - **Piecewise speed timestamp & clamping bugs (`timeline_renderer.py:84-90,1099,1282,1464`):** `_build_piecewise_speed_expr` references source `T` instead of clip-relative `(T-STARTPTS)` while audio uses flat `eff_speed` `_build_atempo_filter`; audio `acrossfade` uses unclamped `t_dur` while video `xfade` clamps `t_dur`; `adelay` truncates integer ms; `total_duration` ignores tracks/gaps.
   - **Double LUFS normalization:** `timeline_renderer.py` runs single-pass dynamic `loudnorm` (`-14`), `audio_pipeline.py:55` uses `-16 LUFS`, and `export_song_swap_service.py:387-411` applies `loudnorm` **a second time** on already-normalized stems.
   - **10-bit / HDR color loss (`timeline_renderer.py` & `hardware_acceleration.py`):** Zero `tonemap`/`zscale`/`colorspace` handling; intermediate filter chains hardcode `format=yuv420p` even when `is_10bit=True` outputs `p010le`; `-color_primaries/-color_trc/-colorspace bt709` missing; `probe_encoder` only tests `64x64 nv12`.
   - **Concurrency & path edge cases:** Unbounded render threads outside `submit_multi_target_batch`; `submit_timeline_render` (`:205`) & `submit_multi_target_batch` (`:1163`) don't resolve relative `storage_path`; fallback `-vn -c:a copy` stem extraction captures BGM when `emit_parallel_base_stem` is False; `-/filter_complex` flag fails on FFmpeg < 7.

2. **Target Architecture (`ZE-28.7`):**
   - Extend `MediaProbeResult` with `is_vfr`, `color_transfer`, `color_space`, `color_primaries`; normalize VFR inputs cleanly (`fps=` + `-fps_mode cfr`).
   - Fix piecewise speed expressions to use `(T-STARTPTS)` + chunked piecewise `atempo` audio matching video speed segments; clamp `acrossfade` identically to video `xfade`.
   - Standardize **2-pass linear EBU R128 `-14 LUFS` (`TP=-1.5:LRA=11`)** mastering at final mux (and mark `stem_normalized=True` so `export_song_swap_service` avoids double `loudnorm`).
   - Add conditional **HDR (`smpte2084`/`arib-std-b67`) → BT.709 `zscale`+`tonemap=hable`** chain, keep 10-bit internal pipeline when encoding HEVC `p010le`, emit BT.709 stream metadata, validate `OutputValidator` gating before marking export `completed`, normalize relative paths, bound render workers via orchestrator semaphore, and auto-detect `-filter_complex_script` vs `-/filter_complex` from FFmpeg version.

---

### G. Frontend Architecture, UX Consistency & Infrastructure Cleanup
**Audited Files:** `VideoEditDashboard.tsx`, `GenerateShortModal.tsx`, `CreativeStudioView.tsx`, `TimelineEditor.tsx`, `WorkingQueueView.tsx`, `MusicLibraryView.tsx`, `ShortVideoGeneratorLibrary.tsx`, `SettingsManager.tsx`, `apiClient.ts`, `App.tsx`.

1. **Verified Faults:**
   - **954 KB monolithic `VideoEditDashboard` chunk:** Static imports of `GenerateShortModal` (pulling `three`), `TimelineEditor`, and `CreativeStudioView` defeat `App.tsx`'s `React.lazy` splitting.
   - **Silent truncation & filter mismatches:** `fetchProjectExports` defaults `limit=50` without pagination/fetch-all; `VideoEditDashboard` omits `4:5`/`4:3`/`3:4` aspect filters and doesn't reset page on EmptyState reset; `TimelineEditor` collapses `1:1` render preset to `landscape_16_9`; `WorkingQueueView` fires un-debounced search API calls & mixes server/client counts; `MusicLibraryView` uses custom filter strip instead of shared `<FilterBar>`.
   - **Raw `setInterval` & blocking `alert()`/`prompt()`:** Three views bypass `sharedPollingCoordinator` (triggering redundant reloads every 2.5s); 40+ native browser `alert()`/`prompt()` dialogs in `VideoEditDashboard` + `TimelineEditor`.
   - **`apiClient` bypass & dead views:** 5 multipart/blob `fetch()` calls skip `request<T>` timeout and structured error envelope parsing; 8 orphaned legacy view files (`AnalysisWorkspace`, `ExportStudio`, `HighlightsWorkspace`, `MediaLibraryView`, `ProjectsManager`, `ReframingWorkspace`, `SingleVideoStudio`, `VoiceStudioView`) remain unreferenced in `src/features/`.

2. **Target Architecture (`ZE-28.8`):**
   - Convert `VideoEditDashboard` nested heavy drawers/tabs (`GenerateShortModal`, `Avatar3DPickerCard`, `TimelineEditor`, `CreativeStudioView`, `CharacterStudio`, `SocialPublishModal`) to `React.lazy` + `Suspense` (target `<250 KB` initial chunk), fix `fetchProjectExports` pagination + aspect filters + `TimelineEditor` `1:1` preset preservation, unify all views on `<FilterBar>` + `sharedPollingCoordinator` + non-blocking UI Toast/Dialog modals, standardize `uploadWithTimeout` in `apiClient.ts`, and archive/remove the 8 dead legacy feature views (updating/pruning any stale imports cleanly).

---

## 4. Recommended Execution Sequence (Phase 28)

1. **`ZE-28.1` (Critical Data & Wiring Hotfixes — zero-risk immediate reliability):** Fix telemetry wipe (`analysis_pipeline.py:1745`), hook window overwrite (`creative_style_planner.py`), diversity flattening (`:2382`), `xfade` transition offset drift (`editing_plan_compiler.py`), inverted ASS karaoke colors (`caption_engine.py`), `major_minor_balance` loss, Hindi `ScriptGenerateRequest` `language` forwarding, double `loudnorm`, `[:10]` focus-crop cap, and Python `<3.14` missing type imports.
2. **`ZE-28.2` (Video Scene, Dissolve, OP/ED & Global-Flow Upgrades):** Dissolve + sustained dark fade detector, `max_scene_duration`, global affine pan subtraction, unlimited-window Farneback flow, OP/ED suppression, `\b...\b` taxonomy regexes, Unicode narrative graph tokens, full-scene metadata backfill.
3. **`ZE-28.3` (Neural Re-ID, ByteTrack & Real Speaker-Face Binding):** Cached YuNet + `CharacterService` neural Re-ID wiring, lighting-invariant Re-ID + Pass-2 agglomerative clustering, Kalman/Hungarian/ByteTrack tracking, acoustic speaker clustering + lip-region burst flow, zoom & Y-velocity reframing fixes.
4. **`ZE-28.4` (Music Stem Isolation & Style Matching):** Demucs / HPSS instrumental isolation on video-extracted tracks, complete 33-style DSP/mood target maps, normalized drop replacement, exact hook bounds + loop support.
5. **`ZE-28.5` (Non-Repeating Micro-Cuts & Beat-Locked Speed Integration):** Unused sub-window slicer in `beat_sync_planner.py`, exact integral speed-to-beat math across `velocity_edit`/`sports`/`twixtor`, stratified `_load_moment_pool`.
6. **`ZE-28.6` (Pro Captions, Hinglish ASR & Multi-Bus Ducking + Photo Lip-Rig):** Inter-word `\k` silence spacers, layout/PiP safe-zone auto-positioning, speed/xfade/VO caption projection, Silero/FFmpeg VAD + Hinglish audio probe + Devanagari fonts, multi-bus sidechain ducking, facial-landmark mouth rig on `cpu_photo_rig`.
7. **`ZE-28.7` (FFmpeg Broadcast Mastering, HDR/10-bit & Bounded Workers):** VFR-to-CFR normalization, clip-relative `(T-STARTPTS)` piecewise speed + audio tempo matching, HDR→BT.709 Hable tone-mapping, 2-pass `-14 LUFS`, worker concurrency bounds, `OutputValidator` gating.
8. **`ZE-28.8` (Frontend Splitting, Filter/Polling Unification & Dead-View Cleanup):** Lazy-load `three` / `TimelineEditor` / `CreativeStudioView` / `GenerateShortModal`, fix `limit=50` export truncation & `1:1` timeline render preset, unify `<FilterBar>` + `sharedPollingCoordinator`, replace `alert()`/`prompt()`, prune 8 dead views.
9. **`ZE-28.9` (Full Verification Gate):** Cross-phase pytest benchmarks on real 1080p anime & dialogue episodes, real FFmpeg render pixel/loudness/AV-sync verification, `tsc && vite build` bundle check, full Vitest suite, and isolated live browser audit across all routes.
