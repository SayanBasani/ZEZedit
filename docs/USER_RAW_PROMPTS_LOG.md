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
