"""REST API routes for Music Import, Full-Track Beat/Section Analysis & Beat-Sync Planning (Phase 3)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response, StreamingResponse

from app.core.config import Settings, get_settings
from app.services.beat_sync_planner import BeatSyncPlanRequest, BeatSyncPlannerService
from app.services.music_analyzer import MusicAnalyzerService, MusicTrackAnalysis
from app.services.music_hooks_service import (
    CreateMusicHookRequest,
    MusicHookRecord,
    MusicHooksService,
    UpdateMusicHookRequest,
)
from app.services.music_import_service import (
    MusicImportFromLibraryRequest,
    MusicImportFromUrlRequest,
    MusicImportService,
    MusicTrackDeleteResult,
    MusicTrackRecord,
    MusicTrackUpdateRequest,
)
from app.services.viral_assets_service import (
    StyleMusicMatchItem,
    StyleMusicMatchRequest,
    match_songs_for_style,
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


def _get_hooks_service(request: Request) -> MusicHooksService:
    return MusicHooksService(settings=_resolve_settings(request))


@project_music_router.get("", response_model=List[MusicTrackRecord])
def list_project_music(
    project_id: str,
    include_global: bool = Query(default=False),
    mood: Optional[str] = Query(default=None),
    query: Optional[str] = Query(default=None),
    importer: MusicImportService = Depends(_get_importer),
) -> List[MusicTrackRecord]:
    """List reusable music tracks registered for a project (optionally including global tracks)."""
    return importer.list_tracks(
        project_id,
        include_global=include_global,
        mood=mood,
        query=query,
    )


@project_music_router.post("/upload", response_model=MusicTrackRecord, status_code=201)
async def upload_project_music(
    project_id: str,
    file: UploadFile = File(...),
    title: Optional[str] = Form(default=None),
    artist: Optional[str] = Form(default=None),
    description: Optional[str] = Form(default=None),
    tags: Optional[str] = Form(default=None, description="Comma-separated tags"),
    mood_tags: Optional[str] = Form(default=None, description="Comma-separated mood tags"),
    genre_hint: Optional[str] = Form(default=None),
    user_notes: Optional[str] = Form(default=None),
    is_global: bool = Form(default=True),
    attribution_text: Optional[str] = Form(default=None),
    rights_note: Optional[str] = Form(default=None),
    importer: MusicImportService = Depends(_get_importer),
) -> MusicTrackRecord:
    """Upload a music/audio file into managed project storage with automatic mood/tag extraction."""
    parsed_tags = [t.strip() for t in (tags or "").split(",") if t.strip()] if tags else None
    parsed_moods = [m.strip() for m in (mood_tags or "").split(",") if m.strip()] if mood_tags else None
    return await importer.import_uploaded_audio(
        project_id=project_id,
        upload_file=file,
        title=title,
        artist=artist,
        description=description,
        tags=parsed_tags,
        mood_tags=parsed_moods,
        genre_hint=genre_hint,
        user_notes=user_notes,
        is_global=is_global,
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


@project_music_router.post("/match-style", response_model=List[StyleMusicMatchItem])
def match_project_music_for_style(
    project_id: str,
    body: StyleMusicMatchRequest,
    request: Request,
) -> List[StyleMusicMatchItem]:
    """Score & recommend the best uploaded music track + drop window for a style (ZE-15.5)."""
    from app.core.storage import StorageLayout
    settings = _resolve_settings(request)
    db_path = StorageLayout.from_root(settings.storage_root).db_file
    return match_songs_for_style(
        settings,
        db_path,
        project_id=project_id,
        style_id=body.style_id,
        target_duration_sec=body.target_duration_sec,
        preferred_mood=body.preferred_mood,
        context_text=body.context_text,
        include_global=body.include_global,
        exclude_track_ids=body.exclude_track_ids,
    )


@router.get("", response_model=List[MusicTrackRecord])
def list_global_music_library(
    project_id: Optional[str] = Query(default=None),
    include_global: bool = Query(default=True),
    mood: Optional[str] = Query(default=None),
    query: Optional[str] = Query(default=None),
    importer: MusicImportService = Depends(_get_importer),
) -> List[MusicTrackRecord]:
    """List global and project music library tracks with optional mood & text filtering (ZE-16.1)."""
    return importer.list_tracks(
        project_id=project_id,
        include_global=include_global,
        mood=mood,
        query=query,
    )


@router.get("/{music_track_id}", response_model=MusicTrackRecord)
def get_music_track(
    music_track_id: str,
    importer: MusicImportService = Depends(_get_importer),
) -> MusicTrackRecord:
    """Get a single music library track record (ZE-16.1)."""
    return importer.get_track(music_track_id)


@router.patch("/{music_track_id}", response_model=MusicTrackRecord)
def update_music_track(
    music_track_id: str,
    body: MusicTrackUpdateRequest,
    importer: MusicImportService = Depends(_get_importer),
) -> MusicTrackRecord:
    """Update track metadata, mood tags, genre hint, notes, or global visibility (ZE-16.1)."""
    return importer.update_track(music_track_id, body)


@router.delete("/{music_track_id}", response_model=MusicTrackDeleteResult)
def delete_music_track(
    music_track_id: str,
    delete_file: bool = Query(default=True),
    importer: MusicImportService = Depends(_get_importer),
) -> MusicTrackDeleteResult:
    """Safely delete a music track and its analyses/hooks with orphan-safe disk cleanup (ZE-16.1)."""
    return importer.delete_track(music_track_id, delete_file=delete_file)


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


@router.get("/{music_track_id}/analysis", response_model=MusicTrackAnalysis)
def get_music_track_analysis(
    music_track_id: str,
    window_duration: float = Query(default=30.0, ge=3.0, le=90.0),
    analyzer: MusicAnalyzerService = Depends(_get_analyzer),
) -> MusicTrackAnalysis:
    """Return cached (or freshly computed) multi-mood analysis and bar-quality hooks (ZE-16.3)."""
    return analyzer.analyze_track(music_track_id, window_duration=window_duration, force_refresh=False)


@router.get("/{music_track_id}/hooks", response_model=List[MusicHookRecord])
def list_music_hooks(
    music_track_id: str,
    mood: Optional[str] = Query(default=None),
    service: MusicHooksService = Depends(_get_hooks_service),
) -> List[MusicHookRecord]:
    """List hooks for a track (manual/pinned hooks always prioritized before AI hooks) (ZE-16.3)."""
    return service.list_hooks(music_track_id, mood=mood)


@router.post("/{music_track_id}/hooks", response_model=MusicHookRecord, status_code=201)
def create_music_hook(
    music_track_id: str,
    body: CreateMusicHookRequest,
    service: MusicHooksService = Depends(_get_hooks_service),
) -> MusicHookRecord:
    """Create a manual pinned hook window with optional mood tag and prompt note (ZE-16.3)."""
    return service.create_hook(music_track_id, body)


@router.patch("/{music_track_id}/hooks/{hook_id}", response_model=MusicHookRecord)
def update_music_hook(
    music_track_id: str,
    hook_id: str,
    body: UpdateMusicHookRequest,
    service: MusicHooksService = Depends(_get_hooks_service),
) -> MusicHookRecord:
    """Edit or pin a hook window (promotes edited AI hooks to manual safely) (ZE-16.3)."""
    return service.update_hook(music_track_id, hook_id, body)


@router.delete("/{music_track_id}/hooks/{hook_id}")
def delete_music_hook(
    music_track_id: str,
    hook_id: str,
    service: MusicHooksService = Depends(_get_hooks_service),
) -> Dict[str, Any]:
    """Delete a hook window from a music track (ZE-16.3)."""
    service.delete_hook(music_track_id, hook_id)
    return {"deleted": True, "id": hook_id, "music_track_id": music_track_id}


def _iter_file_range(file_path, start: int, end: int, chunk_size: int = 65536):
    with open(file_path, "rb") as fh:
        fh.seek(start)
        remaining = end - start + 1
        while remaining > 0:
            data = fh.read(min(chunk_size, remaining))
            if not data:
                break
            remaining -= len(data)
            yield data


@router.get("/{music_track_id}/stream")
def stream_music_track(
    music_track_id: str,
    request: Request,
    service: MusicHooksService = Depends(_get_hooks_service),
):
    """RFC 7233 byte-range audio streaming for instant full-track & hook preview playback (ZE-16.3)."""
    audio_path, mime_type = service.resolve_track_audio_file(music_track_id)
    file_size = audio_path.stat().st_size
    if file_size == 0:
        raise HTTPException(status_code=404, detail="Audio file is empty.")

    range_header = request.headers.get("range") or request.headers.get("Range")
    if not range_header:
        return StreamingResponse(
            _iter_file_range(audio_path, 0, file_size - 1),
            status_code=200,
            media_type=mime_type,
            headers={
                "Accept-Ranges": "bytes",
                "Content-Length": str(file_size),
                "Cache-Control": "no-cache",
            },
        )

    if not range_header.startswith("bytes="):
        raise HTTPException(status_code=416, detail="Invalid Range unit.")

    spec = range_header[len("bytes="):].split(",", 1)[0].strip()
    parts = spec.split("-", 1)
    if len(parts) != 2:
        raise HTTPException(status_code=416, detail="Malformed Range header.")

    try:
        if parts[0] == "":
            # Suffix range: bytes=-N
            suffix = int(parts[1])
            if suffix <= 0:
                raise ValueError("Non-positive suffix")
            start = max(0, file_size - suffix)
            end = file_size - 1
        else:
            start = int(parts[0])
            end = int(parts[1]) if parts[1] != "" else file_size - 1
    except ValueError:
        return Response(
            status_code=416,
            headers={"Content-Range": f"bytes */{file_size}"},
        )

    if start < 0 or start >= file_size or end < start:
        return Response(
            status_code=416,
            headers={"Content-Range": f"bytes */{file_size}"},
        )
    end = min(end, file_size - 1)
    content_length = end - start + 1

    return StreamingResponse(
        _iter_file_range(audio_path, start, end),
        status_code=206,
        media_type=mime_type,
        headers={
            "Accept-Ranges": "bytes",
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Content-Length": str(content_length),
            "Cache-Control": "no-cache",
        },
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
