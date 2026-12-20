# ZEZEdit 2.0 Documentation Index

**Baseline:** Branch `feat/bulk-media-social-publishing` @ `918311a8359ab6388fdf6b3bda3528055468aaa4`

---

## Core Documentation

| Area | Document | Notes |
|---|---|---|
| **Overview & Setup** | [Root README](../README.md) | System overview, startup scripts, CPU-first requirements, and current workflow support |
| **Setup & Diagnostics** | [SETUP_AND_INSTALLATION.md](./SETUP_AND_INSTALLATION.md), [SETUP_DIAGNOSTICS.md](./SETUP_DIAGNOSTICS.md) | Environment setup, FFmpeg/Whisper/Ollama checks, and isolated runtime diagnostics |
| **Operations & Backups** | [DEPLOYMENT_GUIDE.md](./DEPLOYMENT_GUIDE.md), [BACKUP_AND_RESTORE.md](./BACKUP_AND_RESTORE.md), [CONFIGURATION_REFERENCE.md](./CONFIGURATION_REFERENCE.md) | Local deployment, SQLite backup/restore safety, and environment configuration |
| **Architecture & Specs** | [architecture/SYSTEM_ARCHITECTURE.md](./architecture/SYSTEM_ARCHITECTURE.md), [MASTER_REQUIREMENTS.md](./MASTER_REQUIREMENTS.md) | Core NLE, Shorts Generator, deterministic video transformation, and timeline schemas |
| **Implementation Status** | [feature_status.md](./feature_status.md), [POST_RC2_MASTER_ROADMAP.md](./POST_RC2_MASTER_ROADMAP.md) | Core feature inventory and status |
| **Social Publishing** | [integrations/ZEZEDIT_SOCIAL_SUBSYSTEM_ARCHITECTURE.md](./integrations/ZEZEDIT_SOCIAL_SUBSYSTEM_ARCHITECTURE.md), [releases/ZEZEDIT_2_0_SOCIAL_PUBLISHING_SETUP_AND_OPERATIONS.md](./releases/ZEZEDIT_2_0_SOCIAL_PUBLISHING_SETUP_AND_OPERATIONS.md) | YouTube/Instagram/Facebook credential setup, preflight, and multi-destination publishing |

---

## Product Surfaces

1. **Shorts Generator** (`/projects`, `/videos`, `/videos/:assetId`, `/timeline`): Video ingestion, multi-stage analysis, highlight discovery, smart reframing, NLE timeline editing, and export rendering.
2. **Operations, Settings & Diagnostics** (`/processes`, `/ai-providers`, `/settings`, `/diagnostics`, `/setup`): Background queue management, Ollama/AI provider configuration, storage & backup management, and hardware diagnostics.
3. **Social Publishing** (`/social/accounts`, `/social/settings`): Multi-destination scheduling, metadata SEO generation, and publishing tracking.
