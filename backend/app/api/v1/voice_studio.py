"""FastAPI routes for ZEZ Voice Studio (Phase 8)."""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError, ValidationError
from app.core.storage import StorageLayout
from app.voice_studio.avatar_presenter import (
    AvatarPresenterService,
    PresenterRenderRequest,
    PresenterRenderResponse,
)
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
from app.voice_studio.tts_service import (
    ScriptGenerateRequest,
    ScriptGenerateResponse,
    TtsProviderCapability,
    TtsSynthesizeRequest,
    TtsSynthesizeResponse,
    TtsVoiceService,
)

router = APIRouter(prefix="/voice-studio", tags=["voice-studio"])


def get_voice_studio_service(request: Request) -> VoiceStudioService:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    return VoiceStudioService(settings=settings, db_path=layout.db_file)


def get_tts_service(request: Request) -> TtsVoiceService:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    return TtsVoiceService(settings=settings, db_path=layout.db_file)


def get_presenter_service(request: Request) -> AvatarPresenterService:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    return AvatarPresenterService(settings=settings, db_path=layout.db_file)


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


@router.get("/tts/providers", response_model=List[TtsProviderCapability])
def list_tts_providers(tts: TtsVoiceService = Depends(get_tts_service)):
    """List available local/optional TTS providers and installed voices honestly."""
    return tts.list_capabilities()


@router.post("/tts/script", response_model=ScriptGenerateResponse)
def generate_narration_script(
    req: ScriptGenerateRequest,
    tts: TtsVoiceService = Depends(get_tts_service),
):
    """Generate an editable AI voiceover script from source scenes / topic."""
    return tts.generate_script(req)


@router.post("/tts/synthesize", response_model=TtsSynthesizeResponse)
def synthesize_tts_audio(
    req: TtsSynthesizeRequest,
    tts: TtsVoiceService = Depends(get_tts_service),
):
    """Synthesize spoken audio WAV and register reusable voiceover asset."""
    return tts.synthesize(req)


@router.get("/presenter/presets")
def list_presenter_presets(presenter: AvatarPresenterService = Depends(get_presenter_service)):
    """List built-in clearly synthetic 2D virtual presenter presets."""
    return presenter.list_presets()


@router.post("/presenter/render", response_model=PresenterRenderResponse)
def render_virtual_presenter(
    req: PresenterRenderRequest,
    presenter: AvatarPresenterService = Depends(get_presenter_service),
):
    """Render an optional lip-synced synthetic 2D presenter MP4 synced to narration WAV."""
    return presenter.render_presenter(req)
