# ZezEdit — Comprehensive 33-Style QA & Clip-Selection Test Matrix

**Created:** 2027-01-02  
**Status:** 📋 Test Specification Ready (no production fixes started yet — log every failure in [RELEASES_AND_ROADMAP.md](file:///D:/ZezEdit/docs/RELEASES_AND_ROADMAP.md) Phase 30 first)  
**Scope:** **546+ concrete test cases** across all **33 styles**, multi-output batches, duration compliance (`10s`, `15s`, `30s`, `40s`, `60s`), music modes (`none`, `auto`, `specific`), clip-selection honesty (anti-hallucination / anti-OP-ED / anti-talking leaks), and real MP4 output QA.

---

## 1. Industry QA Benchmarks (What Top AI Video-Editing Tools Test)

Derived from real-world QA practices used across AI short-form editors (OpusClip, Munch, Vizard, Klap, Descript, CapCut AutoCut, PySceneDetect, SyncNet pipelines):

| Category | Metric | Pass Criteria | Verification Method |
| :--- | :--- | :--- | :--- |
| **Duration Compliance** | `abs(actual_dur - target_dur) / target_dur` | Within **±15%** (and **never** `3–6s` when `30–40s` requested!) | `ffprobe` format & stream duration check |
| **Audio Presence** | `mean_volume` & `max_volume` | **`mean_volume > -42 dB`** (never `-inf dB` `anullsrc` silence unless user explicitly picks Mute) | `ffmpeg -af volumedetect` |
| **Loudness & Clipping** | Integrated LUFS & True Peak | **`-14.0 ± 1.5 LUFS`**, **`TP ≤ -1.0 dBTP`**, zero NaN / hard clipping | 2-pass `loudnorm` / PCM peak check |
| **AV Sync Drift** | `abs(video_dur - audio_dur)` | **`≤ 45–85 ms`** across entire clip (zero progressive drift) | `ffprobe -show_streams` |
| **Audio Cut Hygiene** | Clicks/pops at cut boundaries | No un-faded amplitude spikes; triangular `acrossfade` on speed ramps | PCM boundary delta / filtergraph audit |
| **BGM Continuity** | Unique music span vs video duration | Song plays **continuously** from hook start across full `target_dur` (zero repetitive 3s `aloop` when full file ≥ `target_dur`) | `plan.music_start_time..end_time` vs `total_duration_seconds` |
| **Voice vs BGM Balance** | Ducking delta during speech/VO | Voice sits **12–18 dB** above BGM bed | Sidechain filter check + stem loudness |
| **Clip Selection Honesty** | OP/ED, credits, logo, black/frozen leaks | **`0%`** OP/ED/black-screen/static-frozen scenes in action/AMV/highlight cuts | `op_ed_windows` + motion + `blackdetect` + `freezedetect` |
| **Dialogue vs Action Gate** | High-speech talking scenes in action edits | **`0–10%`** max talking-no-flash leaks in action/velocity/AMV styles | `transcript_segments` overlap ratio check |
| **Anti-Repetition / Diversity** | Unique clip ratio & batch Jaccard | Single video: **`0` duplicate source windows**; Multi-output batch: **Jaccard ≤ 0.35–0.60** | Interval overlap & pairwise Jaccard audit |
| **Sentence Completeness** | Narrative/transcript cuts | Starts/ends cleanly on sentence or pause boundaries (no mid-word chop) | Transcript boundary alignment check |
| **Visual Integrity & Framing** | Bitstream decode, aspect, CFR, subject crop | `0` decode errors (`Invalid NAL unit`), exact `W×H`, CFR output, face/subject stays in safe frame | `ffmpeg -v error -i out.mp4 -f null -` + `ffprobe` |

---

## 2. Universal 12-Point Test Suite (Run on EVERY One of the 33 Styles → `33 × 12 = 396` Checks)

For **each style** below, run **at least 2 distinct durations** (e.g., `12s` and `30s`, plus `40s` on core styles) and **multiple outputs (not single)**:

1. **`U01` Duration Compliance (`12s`, `30s`, `40s`):** Output video duration matches requested `target_duration_sec` within ±15%. **Explicitly catch `3s–6s` truncation failures.**
2. **`U02` Audible Sound Check:** `volumedetect` proves real audio (`mean > -42 dB`), never dead silence (`-inf dB`).
3. **`U03` Loudness & Peak Check:** No clipping (`max < -0.1 dB`), valid `AAC 48 kHz stereo`, ~`-14 LUFS`.
4. **`U04` AV Sync & Bitstream Decode:** `ffmpeg -v error -f null -` returns `0` errors (`0` corrupt NAL units), AV drift `≤ 85 ms`.
5. **`U05` Resolution, Aspect & CFR:** Output matches requested `9:16` (`1080×1920`), `1:1` (`1080×1080`), or `16:9` (`1920×1080`) with CFR fps.
6. **`U06` Zero Black/Frozen Garbage:** No unintended black screens, logo intros (`<15s`), or dead frozen stretches.
7. **`U07` Non-Repetitive Clip Selection:** No identical `[start, end]` source window repeated inside a single generated video.
8. **`U08` Shot-Type & Suitability Compliance:** Every selected segment carries `shot_type` matching the style's rules (e.g., talking shots excluded from action/velocity).
9. **`U09` Music Continuity & Hook Expansion:** When music is attached (`auto` or `specific`), song plays continuously across the full video (no 3s looping when file is long enough) and never truncates the video.
10. **`U10` Pacing / Cut-Count / Transition Rule:** Actual cut lengths respect `beat_max_sec` and transition rules (`fade`, `dissolve`, `fadewhite`, `fadeblack`, `wipeleft`, or hard cut).
11. **`U11` Visual Render Watchdog Safety:** Render finishes within timeout with live progress heartbeats (never stalls at `30%`).
12. **`U12` Multi-Output Batch Diversity (`count=3`):** Generating 3 outputs for the same style produces 3 genuinely distinct videos (different clip combos / non-identical titles & durations).

---

## 3. All 33 Artistic Styles — Specific Rules & Targeted Assertions

| # | Style ID & Name | Category | Core Rules from `StyleRegistry` | Style-Specific Must-Pass Tests (in addition to `U01–U12`) |
| :---: | :--- | :--- | :--- | :--- |
| **01** | `multi_clip_storytelling` | narrative | `moderate`, `medium`, `dur=[12,45,90]`, `beat_max=10`, `fade(0.25s)`, `original` | Chronological/storyline arc order preserved; J/L-cut metadata present on non-final clips; clean dialogue boundaries; no mid-word chops. |
| **02** | `moment_highlight` | highlight | `moderate`, `medium`, `dur=[10,45,90]`, `beat_max=90`, `none`, `original` | Picks single strongest continuous peak moment (not choppy random fragments); respects `30s`/`40s` target duration; audible dialogue. |
| **03** | `action_music_sync` | action | `music_driven`, `explosive`, `dur=[10,30,60]`, `beat_max=4.5`, `fade(0.12s)`, `music_plus_original`, `req_music` | **0** OP/ED leaks; **0** talking-no-flash leaks; cuts snap to music beats/drops; BGM continuous over full `30s`; hits/flashes align on peaks. |
| **04** | `anime_cartoon_action` | action | `music_driven`, `explosive`, `dur=[10,28,60]`, `beat_max=4.2`, `fadewhite(0.12s)`, `music_plus_original`, `req_music` | Prioritizes `sakuga`/flash/energy bursts (`combat_sakuga_impact`); `fadewhite` transitions appear on drops; **0** static talking shots. |
| **05** | `character_edit` | character | `dynamic`, `high`, `dur=[12,45,90]`, `beat_max=6`, `fade(0.18s)`, `music_plus_original` | Locked target character actually present across selected clips (no wrong-character drift); smart focus crop centers character in `9:16`. |
| **06** | `velocity_edit` | visual | `music_driven`, `high`, `dur=[12,45,90]`, `beat_max=3.0`, `fade(0.1s)`, `music_plus_original` | 7-step cosine-eased speed curves centered on `peak_offset_sec`; slow valley `0.35–0.75s`; source audio ducked (`0.08`/`0.18`) + `acrossfade` + `lowpass`; zero harsh robotic clicks; whoosh/impact SFX present. |
| **07** | `cinematic_mood` | visual | `slow`, `medium`, `dur=[12,45,90]`, `beat_max=9`, `dissolve(0.35s)`, `original` | Color-grading preset applied (no washed-out/broken colors); smooth `0.35s` dissolves; no shake/whip-flash on calm shots. |
| **08** | `action_compilation` | action | `fast`, `explosive`, `dur=[12,45,90]`, `beat_max=4.8`, `fade(0.1s)`, `original` | High-motion action clips only (**0** OP/ED, **0** talking); original SFX audio audible at full level; energetic cut density. |
| **09** | `beat_sync` | music | `music_driven`, `high`, `dur=[12,45,90]`, `beat_max=4`, `fade(0.1s)`, `music_only (orig=False)`, `req_music` | **With music:** cuts lock to beat grid, continuous song span. **Without music:** MUST preserve original audio (never mute!). |
| **10** | `emotional_montage` | narrative | `slow`, `low`, `dur=[12,45,90]`, `beat_max=10.5`, `dissolve(0.4s)`, `music_plus_original` | Prefers emotional/scenic moments over harsh combat; slow `0.4s` dissolves; gentle pacing; **no** harsh flash/shake FX. |
| **11** | `typography_based` | visual | `moderate`, `medium`, `dur=[12,45,90]`, `beat_max=7`, `none`, `original` | Hook/closing text overlays legible, safe-margin positioned, non-clipped; zero auto-subtitles when subtitles OFF. |
| **12** | `transcript_based` | dialogue | `moderate`, `medium`, `dur=[12,45,90]`, `beat_max=18`, `none`, `original` | Adjacent transcript segments merge cleanly; respects requested `30–40s`; complete sentences; clean dialogue audio. |
| **13** | `ai_voice_commentary` | voice_ai | `moderate`, `medium`, `dur=[12,45,90]`, `beat_max=12`, `none`, `ai_voice_plus_music`, `req_tts` | Narration voiceover audible & natural (no spoken tags/robotic glitches); sidechain ducks BGM/source by 12–18 dB during VO; Hindi/English supported. |
| **14** | `ai_avatar_presenter` | voice_ai | `moderate`, `medium`, `dur=[12,45,90]`, `beat_max=10`, `none`, `ai_avatar_plus_music`, `req_avatar` | Presenter overlay renders at valid PiP/split coordinates; lip/audio duration aligned to B-roll; VO ducks music cleanly. |
| **15** | `parallel_comparison` | visual | `moderate`, `medium`, `dur=[12,45,90]`, `beat_max=10`, `fade(0.2s)`, `original` | Both comparison panels/sources visibly populated (no blank half-screen); balanced durations; clean audio mix. |
| **16** | `transition_based` | visual | `dynamic`, `high`, `dur=[12,45,90]`, `beat_max=5.5`, `wipeleft(0.25s)`, `original` | Selective `wipeleft`/match-cut transitions execute without frame glitches or audio dropouts on `acrossfade`. |
| **17** | `sound_design` | music | `dynamic`, `high`, `dur=[12,45,90]`, `beat_max=6.5`, `none`, `music_plus_original` | Built-in SFX (`whoosh`/`impact_boom`/`flash_hit`/`riser`) layered cleanly without clipping (`TP ≤ -1 dBTP`). |
| **18** | `music_driven_montage` | music | `music_driven`, `high`, `dur=[12,45,90]`, `beat_max=6`, `dissolve(0.2s)`, `music_only (orig=False)`, `req_music` | Section-aware flow (calmer intro → energetic drop); continuous song; **no-music fallback stays audible**. |
| **19** | `trailer_teaser` | narrative | `dynamic`, `high`, `dur=[12,45,90]`, `beat_max=6`, `fadeblack(0.25s)`, `music_plus_original` | Rising tension arc (hook → buildup → climax); `fadeblack` cuts render clean; SFX booms audible; no ending spoiler dump. |
| **20** | `comedy_meme` | content | `fast`, `high`, `dur=[12,45,90]`, `beat_max=12`, `none`, `original` | Preserves setup + punchline reaction; dialogue stays `1.0x` normal speed (never slow-mo distorted). |
| **21** | `educational_explainer` | content | `moderate`, `medium`, `dur=[12,45,90]`, `beat_max=20`, `none`, `original` | Longer coherent explanations preserved (`beat_max=20s`); crisp speech clarity; zero jarring flash/shake. |
| **22** | `sports_highlight` | content | `fast`, `explosive`, `dur=[12,45,90]`, `beat_max=6`, `fade(0.12s)`, `music_plus_original` | Peak slow-mo replay stays beat-locked (no overrun); dynamic sports/action clips; crisp SFX/music mix. |
| **23** | `gaming_montage` | content | `very_fast`, `explosive`, `dur=[12,45,90]`, `beat_max=4.5`, `fade(0.1s)`, `music_plus_original` | **Explicitly verify `30s`/`40s` never truncates to `3.2s`!** Fast energetic clips; continuous song window. |
| **24** | `travel_aesthetic` | content | `slow`, `low`, `dur=[12,45,90]`, `beat_max=8`, `dissolve(0.4s)`, `music_only (orig=False)` | Prefers wide/scenic/establishing shots; smooth `0.4s` dissolves; **no-music fallback stays audible**; no shake/flash. |
| **25** | `custom_prompt_edit` | custom | `dynamic`, `medium`, `dur=[12,45,90]`, `beat_max=10`, `none`, `original` | Prompt keywords (duration, style, character, mood) accurately parsed & honored; no empty plan error. |
| **26** | `aura_sigma_freeze` | character | `very_fast`, `explosive`, `dur=[8,16,45]`, `beat_max=0.85`, `none`, `music_only (orig=False)`, VFX: `shake`, `flash`, `glow`, `bw_freeze` | B&W freeze-frame outro (`tpad=stop_mode=clone` + `hue=s=0`) renders cleanly; micro cuts stay on combat/hero shots; **no-music fallback audible**. |
| **27** | `sfx_amv_flash` | action | `very_fast`, `explosive`, `dur=[6,14,45]`, `beat_max=0.6`, `none`, `music_plus_original`, VFX: `shake`, `flash`, `rgb_split`, `whip_blur` | Auto SFX events layered; flashes/RGB split **only** on `combat_sakuga_impact` source shots; verify `30s` doesn't repeat/stall. |
| **28** | `vs_crossover_blur` | visual | `very_fast`, `explosive`, `dur=[10,28,60]`, `beat_max=0.75`, `none`, `music_only (orig=False)`, `layout=blur_stack_vs`, VFX: `shake`, `flash`, `rgb_split` | `A VS B` banner legible; `blur_stack` fills `9:16` with no ugly black bars; interleaves multiple videos when supplied; **no-music fallback audible**. |
| **29** | `season_round_progression` | visual | `fast`, `high`, `dur=[10,22,60]`, `beat_max=1.5`, `fade(0.1s)`, `music_only (orig=False)`, `layout=square_1x1`, VFX: `shake`, `flash` | Renders exact **`1:1` square (`1080×1080`)**; `ROUND 1 / 2 / 3` + `WIN` badges appear in order; **no-music fallback audible**. |
| **30** | `split_commentary_presenter` | voice_ai | `fast`, `medium`, `dur=[12,35,75]`, `beat_max=3`, `none`, `ai_avatar_plus_music`, `req_avatar` | Top B-roll + bottom presenter split `50/50` aligns cleanly (zero overlap/cutoff); VO ducks BGM; full duration preserved. |
| **31** | `meme_card_comedy` | content | `fast`, `high`, `dur=[8,15,45]`, `beat_max=6`, `none`, `original`, `layout=meme_card`, VFX: `bw_freeze` | Branded dark card (`0x0f1117`) renders with top hook text; B&W freeze outro works; dialogue audio crisp. |
| **32** | `twixtor_scenic_aesthetic` | visual | `music_driven`, `medium`, `dur=[6,12,40]`, `beat_max=0.7`, `none`, `music_only (orig=False)`, `layout=rotate_90_scenic`, VFX: `glow`, `smooth_slowmo` | **PRIORITY FIX CHECK:** Must **NOT** stall at `30%` (`stalled_timeout`) on `1080p` CPU! 90° rotation + bloom glow renders smoothly; **no-music fallback audible**. |
| **33** | `two_phase_narrative_drop` | narrative | `dynamic`, `explosive`, `dur=[12,32,75]`, `beat_max=0.75`, `none`, `music_plus_original`, VFX: `shake`, `flash`, `rgb_split`, `whip_blur` | Phase 1 uses `blur_stack` slower setup → Phase 2 switches cleanly to full-bleed sub-second drop montage; exact `30s`/`40s` duration compliance. |

---

## 4. Cross-Style Stress Matrix (`150+` Extra Real-World Cases)

1. **Duration Sweep (5 targets × 10 key styles = 50 runs):** Test `10s`, `15s`, `30s`, `40s`, and `60s` across `multi_clip_storytelling`, `action_music_sync`, `velocity_edit`, `beat_sync`, `gaming_montage`, `character_edit`, `cinematic_mood`, `twixtor_scenic_aesthetic`, `sfx_amv_flash`, and `two_phase_narrative_drop` — flag any output where `actual_dur < target_dur * 0.75` (specifically hunting the **3s–6s truncation bug**!).
2. **Music Mode Matrix (3 modes × 12 styles = 36 runs):** `none`, `auto`, and `specific` (including short `3s` AI hook, late-track hook near song end, and short `<10s` audio file) verifying:
   - Never mute when `none`.
   - Never repeat a `3s` snippet over a `30–40s` video when the song file is long enough.
   - Multi-video batches rotate different hooks/songs instead of assigning the exact same track & timestamp repeatedly.
3. **Aspect Ratio & Layout Matrix (4 ratios × 8 styles = 32 runs):** `9:16`, `16:9`, `1:1`, `4:5` across `blur_stack`, `white_banner`, `meme_card`, `rotate_90_scenic`, `split_50_50`, and full-bleed smart crop — verify zero clipping, zero black-bar errors, zero overflow.
4. **Source Media Edge Cases (16 runs):** Unanalyzed bare video (`0` narrative rows), partial analysis (`36/261` inspected scenes), multi-audio MKV (Hindi/English/Japanese), VFR clip, HDR10 clip, no-audio MP4, and very short `<15s` source clip.
5. **Browser UI & Operations Matrix (20 checks):** `/`, `/videos`, `/videos/:id`, `/music`, `/creative-studio`, `/processes` (`View All Logs`, `job_id` filter, `Escape` close, `Open Video`, horizontal fit at `1440×900` & `1280×900`), `/settings` (`LogRetentionCard`, `Tools & Dependencies`, 7-theme contrast check).

---

## 5. Known Bugs Logged Before Running Full 33-Style Sweep (Do NOT Fix Until Audit Completes)

- **[BUG-30-1] Short Output Truncation (`3–6s` when `30–40s` requested):** User observed multiple styles returning `3–6s` videos when requesting `30–40s` (also confirmed on live DB `gaming_montage` `3.12s–3.23s` plans on `2027-01-01`). Audit **every** style across `10s / 15s / 30s / 40s / 60s` to list all exact offenders (`beat_sync_planner`, `viral_style_planner`, `content_style_planner`, sparse filtered pools).
- **[BUG-30-2] `Twixtor Scenic Aesthetic` (`#32`) `1080p` CPU `stalled_timeout` at `30%`:** Live browser run `job_335c4a543e41` failed after `313s` because `minterpolate=mi_mode=mci` ran pre-`scale`/`crop` across many micro-cuts without emitting `out_time_us=` progress.
- **[BUG-30-3] `job_id` Filter Mismatch in `All System Logs`:** `timeline_renderer.py` imports `log_context` but does not wrap the render method in `with log_context(job_id=job_id):`, so `job_id` filter returns `0` events.
- **[BUG-30-4] Contradictory Trace Message on Stalled Jobs:** `job_335c4a543e41` logged `"Job completed successfully."` immediately before `"ERROR: Job stalled: no worker heartbeat or progress update for 313s."`.
- **[BUG-30-5] Creative Studio Inline Music Dropdown Missing `Auto` Option:** Only `None` + specific tracks appear inline (unlike the `Generate Video / Short` modal).
- **[BUG-30-6] `/processes` UI Glitches:** `Actions` column overflows horizontally at `1440×900`; `Escape` does not close `SystemLogsModal`; `All Logs` button inside `Process Details` was occluded in DOM hit-testing.
- **[BUG-30-7] Duplicate Track in `/music`:** `Imagine Dragons & JID - Enemy` appears twice in library and dropdowns.
- **[BUG-30-8] Partial Analysis (`36/261` scenes inspected) & `camera_shot='medium'` Default:** Causes upstream shot-scale (`hero_reaction_closeup`) and clip-understanding quality gaps that affect all 33 styles' clip selection accuracy.
- **[BUG-30-9] Song Hook Rotation / Multi-Video Variety:** When multiple generations use `music_mode=auto`, verify songs/hooks rotate (e.g. using `7–11s`, `46–53s`, `73–80s`, `123–126s`) rather than picking `Hook 2` / `Noragami` identically on every run.
- **[BUG-30-10] Stale Backend Test Mock:** `test_ze_18_5_server_batch_and_peaks.py::_fake_submit_render()` lacks `parent_job_id` kwarg.
