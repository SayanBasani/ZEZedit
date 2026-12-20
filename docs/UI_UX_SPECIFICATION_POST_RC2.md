# ZEZEdit 2.0 — Post-RC2 Unified UI/UX Specification

**Phase:** 13 (Architecture Rebaseline)  
**Baseline:** `feat/bulk-media-social-publishing` @ `918311a8359ab6388fdf6b3bda3528055468aaa4`  
**Status:** Authoritative UI/UX Specification (Preserves existing Post-RC2 requirements while simplifying navigation, density, and progressive disclosure).

---

## 1. Existing UI Audit & Problems Identified

Inspection of `frontend/src/app/App.tsx` and feature views identified key usability issues:
1. **Navigation Sprawl:** `App.tsx` defines `25` `NavSection` targets (`dashboard`, `videos`, `video-dashboard`, `projects`, `media`, `studio`, `workspace`, `analysis`, `highlights`, `reframing`, `timeline`, `ai-editor`, `queue`, `ai-providers`, `docs`, `characters`, `exports`, `social-accounts`, `social-settings`, `stylizer`, `voice-studio`, `production-studio`, `settings`, `diagnostics`, `setup`). Beginners cannot tell which view is primary.
2. **Card-in-Card Nesting & Competing Accents:** Multiple nested bordered boxes, excessive status badges, and competing accent colors obscure the single primary action.
3. **Overcrowded Toolbars & Hidden Actions:** Bulk selection toolbars and metadata modals mix advanced AI/JSON controls with basic actions.
4. **Progressive Disclosure Missing:** Beginners see GPU/VRAM/chunking/timezone internals before selecting a video or style.

---

## 2. Unified Design System

- **Surface & Palette:** Dark neutral canvas (`bg-slate-950`), elevated panel (`bg-zinc-900/70`), hairline border (`border-zinc-800`), **one primary accent** (indigo/blue) for primary actions, semantic statuses (`emerald` ready/passed, `amber` warning/CPU fallback, `rose` error/blocked). Avoid decorative gradients and nested cards.
- **Typography & Spacing:** `14px` base body, `16–18px` section headers, `22–24px` page titles, `12px` minimum helper/badge text (avoid tiny `10px` unreadable text), consistent `16px`/`24px` grid gaps, `tabular-nums` for durations/sizes/metrics.
- **Controls & Accessibility:** Consistent button hierarchy (`Primary`, `Secondary`, `Danger`, `Ghost`), minimum `44x44px` mobile touch targets, keyboard navigation + visible focus rings, `Escape` closes modals, status conveyed by **icon + text** (never color alone), `0` horizontal overflow at `390x844` mobile and `1280x900`/`1920x1080` desktop.
- **Progressive Disclosure:** Each screen shows **Essential Controls** by default and places technical overrides (chunk size, custom FPS, JSON payload preview, raw telemetry) inside a collapsed **"Advanced Options"** accordion.

---

## 3. Consolidated Sidebar Navigation (Implemented in Phase 14)

- **Workspace:** `Dashboard`, `Projects`, `Short Video Generator`, `Timeline Editor`
- **Operations:** `Processes`, `AI Providers`, `Social Accounts`, `Social Config`, **`Video Transformation`** (`/video-transformation`)
- **System:** `Settings`, `Documentation`, `Diagnostics`, `ZEZ Setup`
- **Legacy Compatibility:** `/stylizer`, `/voice-studio`, and `/production-studio` redirect cleanly to `/video-transformation` with a dismissible consolidation notice.

### Phase 14 Video Transformation Screen (`VideoTransformationView.tsx`)
Asymmetric split layout (`7:5` desktop, stacked `1-col` mobile):
- **Left (`7` cols):** `1. Input video` → `2. Visual style` (real CPU/GPU availability) → `3. Optional sound adjustment` (default preserved audio; optional EBU R128 + tone preset + collapsed subtle pitch slider; zero voice cloning/stem separation) → `4. Quality and processing` (collapsed advanced engine details).
- **Right (`5` cols):** `5. Quality audit & status` (`Run A/V Quality Audit` + `passed`/`warning`/`failed`/`blocked` cards) → `6. Transformed exports` (progress, cancel, `Send to Bulk Publish`).

---

## 4. Screen-by-Screen Specifications

### 4.1 Dashboard (`dashboard`)
- **Primary Goal:** Orient user, show hardware profile (`Lite`/`Balanced`/`Performance`), and jump straight into creating or publishing videos.
- **Layout Hierarchy:** Top welcome + 3 quick-start cards (*Import Video → Generate Shorts*, *Stylize Video*, *Bulk Publish*) + Recent Projects list + Active Jobs summary.
- **Main Action:** `New Project / Import Video`. **Secondary:** Open recent project, view queue.
- **States:** *Loading* (skeleton rows), *Empty* (guided first-project CTA), *Error* (backend offline banner + retry).
- **Responsive:** 3-col cards → 1-col stack on `390x844`.

### 4.2 Generated Shorts (`videos` / `exports`)
- **Primary Goal:** Browse, preview, select, and bulk-publish or download generated Shorts.
- **Layout Hierarchy:** Filter bar (Search, Aspect Ratio, Status) → Sticky Selection Bar (when `>=1` selected) → Responsive video grid (`3–4` cols desktop, `1` col mobile).
- **Main Action:** `Bulk Publish Selected` (when selected) / `Generate More Shorts`. **Secondary:** Play, Download ZIP, Delete Selected.
- **States:** *Loading* (card skeletons), *Empty* (link to Short Video Studio), *Error* (retry fetch).

### 4.3 Bulk Publish (`social-accounts` / `BulkArchivePublishModal`)
- **Primary Goal:** Configure per-video metadata (`title`, `description`, `tags`, `thumbnail`), verify **`Public`** visibility, schedule or publish immediately, and monitor live upload progress.
- **Layout Hierarchy:**
  ```text
  [1. Batch Summary & Schedule (Now / Interval / Custom)] [Default Visibility: PUBLIC]
  +------------------------------------------------------------------------+
  | Video #1: clip_01.mp4                                  [PUBLIC v] [Del]|
  |  Title:       [_________________________] [Ready]   [Regen]            |
  |  Description: [_________________________] [Failed!] [Retry Description]|
  |  Tags:        [_________________________] [Edited]  [Locked]           |
  |  Thumbnail:   [Frame 00:04]               [Ready]                      |
  +------------------------------------------------------------------------+
  [ Primary CTA: Review & Confirm Public Batch (N Videos) ]
  ```
- **Main Action:** `Review & Confirm Batch` → Final Confirmation Modal showing exact title, description, tags, thumbnail, and visibility per video → Live Batch Progress view (`Total`, `Completed`, `Uploading`, `Remaining`, `Failed`, `Retry Failed`, `Reconcile Unknown`).
- **Secondary:** Generate All Metadata, Retry Failed Fields, Lock/Unlock field.
- **States:** *Empty* (no videos selected), *Partial Metadata Failure* (shows failed field inline without hiding successful fields), *Blocked Platform* (IG/FB marked `Blocked / Manual Fallback`), *Upload Error* (per-row retry/reconcile).

### 4.4 Stylizer (`stylizer`)
- **Primary Goal:** Transform a `30s–2m` video into a selected visual style while preserving motion and audio.
- **Layout Hierarchy:** Left Rail (Source Video selector, Style Category + 10 MVP Style Cards with engine badge `CPU Filter` vs `AI GPU`, Quality Preset, collapsed `Advanced` options) + Center Canvas (Before/After preview player + Audio-preserved badge) + Bottom Bar (`Stylize Video` CTA + chunk progress).
- **Main Action:** `Start Stylization` (or `Render 5s Preview`). **Secondary:** Cancel, Export, Send to Production/Publish.
- **States:** *Empty* (select video), *Hardware Notice* (explains CPU filter vs GPU AI availability honestly), *Blocked* (if GPU-only style selected on CPU without Remote GPU), *Error* (resumable from last chunk).

### 4.5 Voice Studio (`voice-studio`)
- **Primary Goal:** Extract/normalize audio (EBU R128), optionally separate stems or convert authorized speaker voices, with guaranteed original-audio fallback.
- **Layout Hierarchy:** Source Video/Audio selector → Mode (`EBU R128 Normalize [CPU Ready]` vs `Voice Conversion [Requires GPU/Envs]`) → Speaker/Authorization panel → Waveform & **One-Click Original Audio Fallback** toggle.
- **Main Action:** `Process Audio`. **Secondary:** Preview, Restore Original Audio.
- **States:** *Empty* (no audio stream), *Processing* (stage progress), *Blocked/Fallback* (clear CPU/GPU notice).

### 4.6 Production Studio (`production-studio`)
- **Primary Goal:** Chain Stylizer + Voice Studio + A/V Sync + Quality Audit into one canonical export ready for Bulk Publish.
- **Layout Hierarchy:** 1. Source Video & Stage Order (`Stylizer → Voice` enforced) → 2. Stage Readiness Cards → 3. `Run A/V Quality Audit` & `A/V Quality & Sync Audit` results card (`passed`/`warning`/`failed`/`blocked` with tool/method/threshold) → 4. Lineage & `Share / Publish` handoff.
- **Main Action:** `Run A/V Quality Audit` / `Start Production Pipeline`.
- **States:** *Loading*, *Warning/Blocked* (explicit hardware blockers), *Completed* (lineage + publish button).

### 4.7 Setup and Diagnostics (`setup`)
- **Primary Goal:** Let users verify system readiness, inspect hardware/GPU/FFmpeg/Ollama health, and manage optional isolated `envs/*` profiles.
- **Layout Hierarchy:** System Health Banner (`Ready` / `Action Needed`) → Hardware & Runtime Summary → Profile Checklist (`Core`, `Video`, `AIAnalysis`, `Stylizer`, `VoiceStudio`, `Social`) → Diagnostics Log & Copy/Export (secrets redacted).
- **Main Action:** `Run Health Check`. **Secondary:** Copy Diagnostics, Inspect Missing Dependencies.

### 4.8 Settings and Resource Manager (`settings`)
- **Primary Goal:** Select active **Resource Profile** (`Lite`, `Balanced`, `Performance`, `Custom`), manage storage/cache limits, and configure optional AI/Remote GPU preferences.
- **Layout Hierarchy:** Resource Profile Selector (with auto-detected recommendation) → Storage & Cache Usage Bar + `Clean Temp Cache` (`media/` & `exports/` protected) → Optional Advanced Limits (`Custom` profile sliders).
- **Main Action:** `Save Settings`. **Secondary:** Reset to Auto-Detected Profile, Clean Temp Cache.
