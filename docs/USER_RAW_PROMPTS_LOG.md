# ZEZEdit 2.0 — User Raw Prompts & Requirements Log

> **Purpose:** Permanent record of raw user requirements and feedback so future releases can always be re-verified directly against what was requested, in addition to `docs/RELEASES_AND_ROADMAP.md`.

---

## Logged Requirements (2026-12-27)

1. **Batch Generation & Live Render Progress Cards**
   - *"When I try to generate 3 (or 5) videos from 33 Creative Styles, it should actually render all of them instead of stopping at 1."*
   - *"After hitting Generate, any videos still rendering should appear in Generated Videos with a loading bar and exact percentage (1%, 10%, 60%, etc.)."*

2. **Uncapped Target Duration**
   - *"By default, length around 30–45s (not fixed/restricted to 30s or 90s); we should be able to customize and increase or decrease it to any length."*

3. **Generated Scripts Count Accuracy**
   - *"Don't show fake/preview scripts when none were generated — only show real saved/generated items so there is no confusion."*

4. **Processes Sidebar → Direct Video Navigation**
   - *"In Processes, show clear running status/details and let me click a task to go directly to that project/video and its rendered outputs."*

5. **Audio Echo / Overlap Fix**
   - *"Some clips in rendered shorts had the same sound playing twice with a 1–2s delay/echo. Fix it."*

6. **Multi-Theme Engine (Including OLED Pitch Black)**
   - *"In Settings → General, add more eye-friendly theme options beyond Dark/Light/System, including the darkest true black mode, working cleanly across every page."*

7. **From-Scratch Visual Redesign & Character Studio Theme Sync (Phase 24)**
   - *"Video Dashboard Home looks oldish; redesign Home, Creative Studio, Timeline Editor, Generated Videos, and Backups & Recovery with a fresh layout."*
   - *"Character Studio stays navy blue regardless of theme — sync it with all themes."*
   - *"Add a 1-click Voice Preview inside Generate Video / Short so I can hear the selected voice before rendering."*

8. **3D Avatar Quality**
   - *"Fix the hairline (was covering eyes), egg-shaped head/flat bowl hair, and stiff shoulders/neck. If procedural 3D can't match expressive reference styles without a GPU/model file, keep expectations honest."*

9. **Always Maintain Raw Prompts**
   - *"Save my actual raw prompt requirements alongside the roadmap — even when I don't remind you — and re-verify against them before claiming everything is complete."*

10. **Visual-First UI (Replace Text-Heavy Screens)**
    - *"In our project UI, multiple things are messy or not attractive because everything is text."*
    - *"When replacing text with visual elements or icons, show the actual text cleanly in a small hover tooltip so users don't have to read everything one by one — interactive and visual instead of walls of text."*
    - *"Wanted natural Hindi narration with multiple Male/Female voices and tones"* → Installed `edge-tts` (`10` HD Hindi/Hinglish/Indian-EN voices + `4` offline Kokoro Hindi fallbacks), fixed `lang="hi"`, defaulted modal **Language** to Hindi.
    - *"Generated Videos tab should show only rendered MP4s by default (not stack Discovered Candidates above them)."* → Fixed in `VideoEditDashboard.tsx`.

11. **Stop "AI Slop" Visuals — Benchmark Real Video Studio UIs First (2026-12-27)**
    - *"Previously, what things you are already created, they are not properly I like. Multiple things are bad or worse than the previous. Check other websites or present things who already solved those problems and take inspiration from them. Diagnose and prepare a better thing — what you are creating is looking like too much AI slop. Replacing text with visuals is okay compared to before, but not good enough for our needs; we need a better visual."*

12. **High-Precision Anime Action, Lighting & Sakuga Analysis (2026-12-27)**
    - *"Mainly I upload anime — fighting scenes, action scenes with lighting, flashes, visuals, and complex fast animation. I want to analyze those scenes much more precisely so montages and generated shorts come out significantly better."*

13. **Specific People / Character Tracking + Full Pipeline Audit (2026-12-28)**
    - *"Check the whole video generating/analyzing pipeline (sound + video) — is it efficient and proper? I don't only need action scenes; I also need accurate tracking/focus on specific people/characters."*

14. **Pre-Phase 26 Hotfixes & Action-vs-Dialogue Investigation (2026-12-28)**
    - *"Fix the 3 failed jobs caused by running Action Compilation Edit on an audio-only MP3 and fix FFmpeg error-tail truncation before starting Phase 26."*
    - *"Also check why Action & Music Sync / SFX AMV Flash Edit picked talking scenes instead of action scenes."*

15. **Preserve Full Roadmap + Add All Discovered Precision Fixes Before Executing Phase 26 (2026-12-28)**
    - *"Before starting Phase 26, record all corrections and improvements on the roadmap — don't delete, remove, or skip any earlier items."*


### 16. Pause, Play/Resume, Restart & Cancel for Analysis & Short Generation (Phase 27)
- **Raw Request:**
  - *"Which is for backup, means let's say I need those options for a particular time for... then I want to use them."*
  - *"Yes, you have to implement those things and also you have to make sure that everything are properly working. In multiple time I see that pause and play these things are not properly working. multiple time"*
- **Requirement:** Add **Pause, Play/Resume, Restart, and Cancel** controls across **video analysis**, **short video batch generation**, and **live FFmpeg timeline renders** (Processes view, Video Dashboard analysis progress, Generated Videos live render cards), ensuring repeated pause/play cycles never hang, time out, or fail.


### 17. Full-System Deep Audit & Pro Benchmark Cross-Check — Roadmap & Architecture Only (Phase 28)
- **Raw Request (2026-12-28):**
  - *"I don't need to execute anything, only I need details for now... If anything we have to implement, please add those things in the roadmap only, don't starting implement anything."*
  - *"আমাদের এই ফুল প্রজেক্টটাতে কোন কোন সিস্টেমগুলো বেটার করতে হবে আরও? ... সাবটাইটেল জেনারেটর, ভিডিওটাকে আরও বোঝার জন্য যে সিস্টেমটা আছে, গান বোঝার জন্য যে সিস্টেমটা আছে, ভিডিও থেকে সং এক্সট্রাক্ট করে সেটাকে বোঝার জন্য যে সিস্টেম আছে ... এবং যে সিন সিলেকশনটা ... আর্টিস্টিক স্টাইলগুলো আমরা সিলেক্ট করছি সেই সিনগুলো আরও প্রিসাইজলি কোনটা কোনটা বেটার সিন, কোন সিনটা স্পেসিফিকলি কাটা উচিত, কোন গান থেকে কোন ডিউরেশনটা একচুয়ালি আমাদের প্রপার ভালো সিন ... কোনো কিছু ইমপ্লিমেন্টেশন ছাড়া এবং যে কটা জিনিস তুমি পাবে যেগুলো এই বেটার করা উচিত সেগুলোকে তুমি নোটিফাই করবে এবং প্রপারলি রোডম্যাপে অ্যাড করবে..."*
- **Requirement:** Perform a thorough, non-invasive read-only audit of every backend & frontend subsystem against pro open-source pipelines (**TransNetV2, Demucs, WhisperX, ByteTrack, -14 LUFS mastering, safe-zone captions**), record all verified faults and target architectures in `docs/SYSTEM_AUDIT_AND_ARCHITECTURE_UPGRADE.md`, and add `Phase 28 (ZE-28.1–ZE-28.9)` to `docs/RELEASES_AND_ROADMAP.md` without modifying any application code yet.



### 18. Collapsible Fixed-Height Video Analysis Logs Panel (Added to `ZE-28.8`)
- **Raw Request (2026-12-28):**
  - *"One more thing, can we add multiple more things for logs, like let's say any video is analyzing? ... Okay, so it has to be collapsible so that it won't take up too much space, and whenever I need, I only check; otherwise, I don't have to see anything. And a particular size has to be placed."*
- **Requirement:** Add a structured, **collapsible-by-default** video analysis logs drawer/accordion with a **fixed maximum height** (scrollable) inside the Video Dashboard / Processes view so users only expand and inspect per-stage timings/events when needed without cluttering the UI.


### #19 — Single-Shot Setup File + Future Dependency Manager UI Page (2026-12-28)
- **Immediate requirement (before `ZE-28.5`):** Update `backend/pyproject.toml`, `manifests/setup_profiles.json`, `setup.ps1`, and `setup.bat` so a single setup run installs/verifies **all** internal Python packages and external tools (`ffmpeg`, `ffprobe`, `node`, `npm`, `git`, `ollama`, `deno`, `bun`, `yt-dlp`, `edge-tts`, `kokoro-onnx` w/ bundled `espeakng-loader`, `onnxruntime`, `soundfile`, `numpy`, optional `demucs`), handles errors gracefully with retries and clear recovery guidance, and passes all setup/readiness tests.
- **Future roadmap addition (appended at end — `ZE-29.2`):** Dedicated **Dependency & External Tool Manager** page with Install, Upgrade, Reinstall, and Delete controls plus real-time download/install percentage progress bars.
