# ZEZEdit 2.0 — Social Publishing Subsystem Architecture (Stage 1)

This document defines the isolated module boundaries, feature-flag gating, compatibility adapters, database isolation, and removal procedure for the optional Social Publishing subsystem.

---

## 1. Architectural Boundary & Core Isolation

ZEZEdit's core video editor (project management, media storage, analysis, highlight discovery, character studio, timeline editing, rendering, and exports) has **zero runtime or import-time dependency** on the Social Publishing subsystem.

```text
+-------------------------------------------------------------------+
|                        ZEZEdit Core App                           |
|  Projects | Media | Analysis | Timeline | Rendering | Exports     |
+---------------------------------+---------------------------------+
                                  |
         [Gated by ZEZEDIT_SOCIAL_PUBLISHING_ENABLED (default=false)]
                                  |
                                  v
+-------------------------------------------------------------------+
|              Isolated Social Publishing Subsystem                 |
|  Backend: backend/app/social/                                     |
|    - config.py     (Feature flag & 256-bit key validation)        |
|    - crypto.py     (AES-256-GCM enc_v2: with AAD binding)         |
|    - schemas.py    (Pydantic request/response contracts)          |
|    - connectors.py (Platform connector adapters)                  |
|    - history.py    (social_publications repository)               |
|    - jobs.py       (Optional background worker coordinator)       |
|    - service.py    (SocialService orchestration)                  |
|    - router.py     (/api/v1/social/* endpoints)                   |
|                                                                   |
|  Frontend: frontend/src/features/social/                          |
|    - index.ts                                                     |
|    - SocialPublishModal.tsx (gated by health.social_publishing_enabled)
+-------------------------------------------------------------------+
```

---

## 2. Feature Flag Behavior (`ZEZEDIT_SOCIAL_PUBLISHING_ENABLED`)

Defined in `backend/app/core/config.py` (`social_publishing_enabled: bool = False`) and exposed as a boolean-only field in `HealthResponse` (`GET /api/v1/health` and `GET /health`).

| Behavior | Disabled (`false`, default) | Enabled (`true`) |
| :--- | :--- | :--- |
| **Core Startup & Health** | Starts normally; `social_publishing_enabled: false` | Starts normally; `social_publishing_enabled: true` |
| **API Router Mounting** | `/api/v1/social/*` is **not mounted** (returns `404`) | `/api/v1/social/*` is mounted via `build_api_v1_router(settings)` |
| **Background Workers** | `SocialJobCoordinator` is **not initialized** (`social_worker_initialized = False`) | `SocialJobCoordinator` initializes in app lifespan |
| **Encryption Key Required?** | **No** — core operations work without `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` | **Yes** for credential operations (fails closed with `503` if absent) |
| **Frontend Controls** | `Publish` button and `SocialPublishModal` hidden | `Publish` button and `SocialPublishModal` rendered |

---

## 3. Compatibility Adapters

To preserve existing module import paths during incremental isolation without duplicating logic:
- `backend/app/schemas/social.py` re-exports from `app.social.schemas`.
- `backend/app/services/social_service.py` re-exports `SocialService` and `PLATFORM_SPECS` from `app.social.service` / `app.social.connectors`.
- `backend/app/api/v1/social.py` re-exports `router` and `get_social_service` from `app.social.router`.
- `frontend/src/features/videos/SocialPublishModal.tsx` re-exports from `../social/SocialPublishModal`.

No duplicate implementations exist.

---

## 4. Database Isolation

- Social tables (`social_accounts`, `social_publications`) were introduced additively in `backend/migrations/0033_social_publishing_and_accounts.sql`.
- Core tables (`projects`, `media_assets`, `exports`, `timelines`, `analysis_runs`, etc.) do not hold any foreign keys pointing to social tables.
- When `ZEZEDIT_SOCIAL_PUBLISHING_ENABLED=false`, ZEZEdit core never queries or mutates `social_accounts` or `social_publications`.

---

## 5. Future Subsystem Removal Steps

To completely remove the Social Publishing subsystem without affecting core functionality:
1. Set `ZEZEDIT_SOCIAL_PUBLISHING_ENABLED=false`.
2. Remove the conditional `is_social_publishing_enabled` router mount from `backend/app/api/v1/__init__.py` and worker hook from `backend/app/main.py`.
3. Remove `social_publishing_enabled` / `social_encryption_key` from `backend/app/core/config.py` and `backend/app/schemas/health.py` / `backend/app/api/v1/health.py`.
4. Delete `backend/app/social/` and compatibility adapters (`backend/app/api/v1/social.py`, `backend/app/schemas/social.py`, `backend/app/services/social_service.py`).
5. Delete `frontend/src/features/social/`, `frontend/src/types/social.ts`, the `SocialPublishModal` adapter in `frontend/src/features/videos/SocialPublishModal.tsx`, and the `socialPublishingEnabled` props/controls in `App.tsx` and `VideoEditDashboard.tsx`.
6. Optionally drop `social_publications` and `social_accounts` via a dedicated forward-only SQL migration (no core tables are affected).
7. Remove `cryptography` from `backend/pyproject.toml` if no other module uses it.
