"""API v1 router aggregation."""

from typing import Optional

from fastapi import APIRouter

from app.api.v1.ai_providers import router as ai_providers_router
from app.api.v1.analysis import global_analysis_router, router as analysis_router
from app.api.v1.backups import router as backups_router
from app.api.v1.characters import global_characters_router, router as characters_router
from app.api.v1.clip_edits import router as clip_edits_router
from app.api.v1.docs_center import router as docs_router
from app.api.v1.exports import global_exports_router, router as exports_router
from app.api.v1.health import router as health_router
from app.api.v1.highlights import global_highlights_router, router as highlights_router
from app.api.v1.jobs import processes_router, router as jobs_router
from app.api.v1.logs import router as logs_router
from app.api.v1.maintenance import router as maintenance_router
from app.api.v1.media import global_media_router, router as media_router
from app.api.v1.music import project_music_router, router as music_router
from app.api.v1.projects import router as projects_router
from app.api.v1.reframing import global_reframing_router, router as reframing_router
from app.api.v1.settings import router as settings_router
from app.api.v1.setup import router as setup_router
from app.api.v1.styles import project_plans_router as style_project_plans_router, router as styles_router
from app.api.v1.voice_studio import router as voice_studio_router
from app.api.v1.timeline import global_timeline_router, global_waveform_router, router as timeline_router
from app.core.config import Settings, get_settings
from app.social.config import is_social_publishing_enabled


def build_api_v1_router(settings: Optional[Settings] = None) -> APIRouter:
    """Build API v1 router, mounting optional subsystems only when enabled."""
    cfg = settings or get_settings()
    router = APIRouter()
    router.include_router(health_router, tags=["health"])
    router.include_router(projects_router)
    router.include_router(media_router)
    router.include_router(global_media_router)
    router.include_router(project_music_router)
    router.include_router(music_router)
    router.include_router(global_waveform_router)
    router.include_router(global_timeline_router)
    router.include_router(analysis_router)
    router.include_router(global_analysis_router)
    router.include_router(highlights_router)
    router.include_router(global_highlights_router)
    router.include_router(clip_edits_router)
    router.include_router(reframing_router)
    router.include_router(global_reframing_router)
    router.include_router(exports_router)
    router.include_router(global_exports_router)
    router.include_router(timeline_router)
    router.include_router(characters_router)
    router.include_router(global_characters_router)
    router.include_router(jobs_router)
    router.include_router(processes_router)
    router.include_router(logs_router)
    router.include_router(ai_providers_router)
    router.include_router(docs_router)
    router.include_router(settings_router)
    router.include_router(setup_router)
    router.include_router(styles_router)
    router.include_router(style_project_plans_router)
    router.include_router(voice_studio_router)
    router.include_router(backups_router)
    router.include_router(maintenance_router)

    if is_social_publishing_enabled(cfg):
        from app.social.router import router as social_router

        router.include_router(social_router)

    return router


api_v1_router = build_api_v1_router()
