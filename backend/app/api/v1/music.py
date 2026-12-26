"""REST API routes for Music Import, Full-Track Beat/Section Analysis & Beat-Sync Planning (Phase 3)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile

from app.core.config import Settings, get_settings
from app.services.beat_sync_planner import BeatSyncPlanRequest, BeatSyncPlannerService
from app.services.music_analyzer import MusicAnalyzerService, MusicTrackAnalysis
from app.services.music_import_service import (
    MusicImportFromLibraryRequest,
    MusicImportFromUrlRequest,
    MusicImportService,
    MusicTrackRecord,
)

project_music_router = APIRouter(prefix="/projects/{project_id}/music", tags=["music"])
router = APIRouter(prefix="/music", tags=["music"])


def _resolve_settings(request: Request) -> Settings:
    return getattr(request.app.state, "settings", None) or get_settings()


def _get_importer(request: Request) -> MusicImportService:
    return MusicImportService(settings=_resolve_settings(request))


def _get_analyzer(request: Request) -> MusicAnalyzerService:
    return MusicAnalyzerService(settings=_resolve_settings(request))


def _get_beat_planner(request: Request) -> BeatSyncPlannerService:
    return BeatSyncPlannerService(settings=_resolve_settings(request))


@project_music_router.get("", response_model=List[MusicTrackRecord])
def list_project_music(
    project_id: str,
    importer: MusicImportService = Depends(_get_importer),
) -> List[MusicTrackRecord]:
    """List reusable music tracks registered for a project."""
    return importer.list_tracks(project_id)


@project_music_router.post("/upload", response_model=MusicTrackRecord, status_code=201)
async def upload_project_music(
    project_id: str,
    file: UploadFile = File(...),
    title: Optional[str] = Form(default=None),
    artist: Optional[str] = Form(default=None),
    attribution_text: Optional[str] = Form(default=None),
    rights_note: Optional[str] = Form(default=None),
    importer: MusicImportService = Depends(_get_importer),
) -> MusicTrackRecord:
    """Upload a music/audio file into managed project storage."""
    return await importer.import_uploaded_audio(
        project_id=project_id,
        upload_file=file,
        title=title,
        artist=artist,
        attribution_text=attribution_text,
        rights_note=rights_note,
    )


@project_music_router.post("/from-library", response_model=MusicTrackRecord, status_code=201)
def import_music_from_library(
    project_id: str,
    request: MusicImportFromLibraryRequest,
    importer: MusicImportService = Depends(_get_importer),
) -> MusicTrackRecord:
    """Reuse an existing audio asset or extract MP3 audio from a project video asset."""
    return importer.register_from_library_asset(project_id, request)


@project_music_router.post("/from-url", response_model=MusicTrackRecord, status_code=201)
def import_music_from_url(
    project_id: str,
    request: MusicImportFromUrlRequest,
    importer: MusicImportService = Depends(_get_importer),
) -> MusicTrackRecord:
    """Import music from a permitted HTTP audio URL or publicly accessible YouTube URL."""
    return importer.import_from_url(project_id, request)


@router.post("/{music_track_id}/analyze", response_model=MusicTrackAnalysis)
def analyze_music_track(
    music_track_id: str,
    window_duration: float = Query(default=30.0, ge=3.0, le=90.0),
    force_refresh: bool = Query(default=False),
    analyzer: MusicAnalyzerService = Depends(_get_analyzer),
) -> MusicTrackAnalysis:
    """Analyze BPM, beats, downbeats, drops, sections, and style recommendations."""
    return analyzer.analyze_track(
        music_track_id,
        window_duration=window_duration,
        force_refresh=force_refresh,
    )


@router.post("/beat-sync-plan")
def create_beat_synced_plan(
    request: BeatSyncPlanRequest,
    planner: BeatSyncPlannerService = Depends(_get_beat_planner),
) -> Dict[str, Any]:
    """Match candidate clips to musical sections and compile into an editable timeline."""
    analysis, plan, timeline = planner.build_beat_synced_plan(request)
    return {
        "analysis": analysis.model_dump(),
        "plan": plan.model_dump(),
        "timeline": timeline.model_dump() if timeline else None,
    }
