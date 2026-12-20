"""FastAPI routes for ZEZ Voice Studio (Phase 8)."""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError, ValidationError
from app.core.storage import StorageLayout
from app.voice_studio.schemas import (
    AudioInspectionRequest,
    AudioInspectionResponse,
    VoiceJobCreateRequest,
    VoiceJobResponse,
    VoicePreflightRequest,
    VoicePreflightResponse,
    VoiceProfileCreateRequest,
    VoiceProfileResponse,
    VoiceProviderInfo,
)
from app.voice_studio.service import VoiceStudioService

router = APIRouter(prefix="/voice-studio", tags=["voice-studio"])


def get_voice_studio_service(request: Request) -> VoiceStudioService:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    return VoiceStudioService(settings=settings, db_path=layout.db_file)


@router.get("/providers", response_model=List[VoiceProviderInfo])
def list_voice_providers(service: VoiceStudioService = Depends(get_voice_studio_service)):
    return service.list_providers()


@router.get("/profiles", response_model=List[VoiceProfileResponse])
def list_voice_profiles(
    project_id: Optional[str] = Query(default=None),
    service: VoiceStudioService = Depends(get_voice_studio_service),
):
    return service.list_voice_profiles(project_id=project_id)


@router.post("/profiles", response_model=VoiceProfileResponse, status_code=201)
def create_voice_profile(
    req: VoiceProfileCreateRequest,
    service: VoiceStudioService = Depends(get_voice_studio_service),
):
    try:
        return service.create_voice_profile(req)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/inspect", response_model=AudioInspectionResponse)
def inspect_voice_audio(
    req: AudioInspectionRequest,
    service: VoiceStudioService = Depends(get_voice_studio_service),
):
    try:
        return service.inspect_audio(project_id=req.project_id, source_asset_id=req.source_asset_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/preflight", response_model=VoicePreflightResponse)
def preflight_voice_job(
    req: VoicePreflightRequest,
    service: VoiceStudioService = Depends(get_voice_studio_service),
):
    try:
        return service.preflight(req)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/jobs", response_model=VoiceJobResponse, status_code=201)
def create_voice_job(
    req: VoiceJobCreateRequest,
    service: VoiceStudioService = Depends(get_voice_studio_service),
):
    try:
        return service.create_job(req, run_async=True)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/jobs", response_model=List[VoiceJobResponse])
def list_voice_jobs(
    project_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    service: VoiceStudioService = Depends(get_voice_studio_service),
):
    return service.list_jobs(project_id=project_id, limit=limit)


@router.get("/jobs/{job_id}", response_model=VoiceJobResponse)
def get_voice_job(
    job_id: str,
    service: VoiceStudioService = Depends(get_voice_studio_service),
):
    job = service.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Voice Studio job '{job_id}' not found.")
    return job


@router.post("/jobs/{job_id}/cancel", response_model=VoiceJobResponse)
def cancel_voice_job(
    job_id: str,
    service: VoiceStudioService = Depends(get_voice_studio_service),
):
    try:
        return service.cancel_job(job_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
