# ZEZEdit 2.0 — Documentation Index

**Repository:** `SayanBasani/ZEZedit` (`main` @ `5c910de`)  
**Platform:** Windows 11 64-bit · CPU-First Local NLE & Shorts Studio  
**Server:** `http://127.0.0.1:8000` (`Start-ZEZEdit.ps1` / `Stop-ZEZEdit.ps1`)

---

## Documentation Map (6 Core Guides)

| Document | Purpose |
| :--- | :--- |
| **[SETUP_AND_OPERATIONS.md](./SETUP_AND_OPERATIONS.md)** | Installation (`setup.ps1`), `.env` configuration reference, hardware profiles, diagnostics, and SQLite backup & disaster recovery. |
| **[SYSTEM_ARCHITECTURE.md](./SYSTEM_ARCHITECTURE.md)** | Backend & frontend architecture, media pipeline, Shorts Master Editor (Multi-Segment Montage, Visual-First Scoring, Artistic Styles), job orchestration, SQLite schema, and security boundaries. |
| **[SOCIAL_PUBLISHING.md](./SOCIAL_PUBLISHING.md)** | YouTube, Instagram & Facebook setup (DB-first UI credentials), AES-256-GCM encryption, YouTube Daily Quota Guard, bulk scheduling, and SEO metadata engine. |
| **[REQUIREMENTS_AND_FEATURES.md](./REQUIREMENTS_AND_FEATURES.md)** | Complete product requirements, implemented feature matrix, UI/UX layout, and verification coverage. |
| **[RELEASES_AND_ROADMAP.md](./RELEASES_AND_ROADMAP.md)** | RC1/RC2 release history, external platform limitations, and the completed 6-Phase Simplification & Master Editor Roadmap. |
| **[Root README](../README.md)** | Project overview and quick launch commands. |

---

## Product Surfaces

1. **Shorts Generator, Creative Studio & Video Workspace** (`/projects`, `/videos`, `/videos/:assetId`, `/creative-studio`, `/timeline`): Video ingestion, multi-stage AI/visual analysis, **Master Edit Montage** & **Single-Cut** Shorts discovery, **25-Style Creative Studio** (custom prompts, saved presets, beat-sync music, AI voice/presenter, pre-render preview), smart reframing, timeline editing, and recoverable FFmpeg MP4 exports.
2. **Social Publishing** (`/social/accounts`, `/social/settings`): Guided OAuth connection wizard (with inline Meta & Google app credential setup), multi-destination scheduling, YouTube Daily Quota Guard, and AI/SEO metadata generation.
3. **Operations, Settings & Diagnostics** (`/processes`, `/settings`, `/setup`): Background job queue, consolidated **Settings** (General, AI Providers, Processing & Performance, Storage Management, Backups & Recovery), **Setup & Diagnostics**, and **Documentation** (Quick-Start & Technical).
