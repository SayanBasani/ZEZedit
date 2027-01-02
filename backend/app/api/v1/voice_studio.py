"""FastAPI routes for ZEZ Voice Studio (Phase 8)."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse

from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError, ValidationError
from app.core.storage import StorageLayout
from app.voice_studio.avatar_generator import (
    AvatarGeneratorService,
    AvatarProviderCapability,
    GeneratePackRequest,
    GeneratePackResponse,
)
from app.voice_studio.avatar_presenter import (
    AvatarPresenterService,
    PresenterRenderRequest,
    PresenterRenderResponse,
)
from app.voice_studio.presenter_profiles import (
    PresenterProfileCreateRequest,
    PresenterProfileResponse,
    PresenterProfileService,
    PresenterProfileUpdateRequest,
    PresenterProfileUploadResponse,
)
from app.voice_studio.reference_voice import (
    AutoMatchVoiceRequest,
    AutoMatchVoiceResponse,
    ReferenceVoiceAnalysisResult,
    ReferenceVoiceService,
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
    delete_kokoro_weights,
    download_kokoro_weights,
    get_unified_ai_voice_models_status,
    verify_kokoro_checksums,
)
from pydantic import BaseModel, Field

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


def get_presenter_profile_service(request: Request) -> PresenterProfileService:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    return PresenterProfileService(settings=settings, db_path=layout.db_file)


def get_avatar_generator_service(request: Request) -> AvatarGeneratorService:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    return AvatarGeneratorService(settings=settings, db_path=layout.db_file)


def get_reference_voice_service(request: Request) -> ReferenceVoiceService:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    return ReferenceVoiceService(settings=settings, db_path=layout.db_file)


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


@router.post("/profiles/analyze-reference", response_model=ReferenceVoiceAnalysisResult)
async def analyze_reference_voice(
    project_id: str = Form(...),
    file: UploadFile = File(...),
    save_profile: bool = Form(default=False),
    name: Optional[str] = Form(default=None),
    speaker_label: str = Form(default="speaker_0"),
    owner_authorized: bool = Form(default=False),
    authorization_note: str = Form(default=""),
    ref_service: ReferenceVoiceService = Depends(get_reference_voice_service),
):
    """Analyze a 5–30s reference audio clip locally on CPU and optionally register a voice profile."""
    content = await file.read()
    try:
        return ref_service.analyze_and_optionally_register(
            project_id=project_id,
            content=content,
            filename=file.filename or "reference.wav",
            save_profile=save_profile,
            name=name,
            speaker_label=speaker_label,
            owner_authorized=owner_authorized,
            authorization_note=authorization_note,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/profiles/{voice_profile_id}/analysis", response_model=ReferenceVoiceAnalysisResult)
def get_voice_profile_analysis(
    voice_profile_id: str,
    ref_service: ReferenceVoiceService = Depends(get_reference_voice_service),
):
    try:
        return ref_service.get_profile_analysis(voice_profile_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/tts/auto-match", response_model=AutoMatchVoiceResponse)
def auto_match_tts_voice(
    req: AutoMatchVoiceRequest,
    ref_service: ReferenceVoiceService = Depends(get_reference_voice_service),
    tts: TtsVoiceService = Depends(get_tts_service),
):
    """Auto-match a verified local TTS voice, delivery tone, and rate to a presenter or reference voice."""
    try:
        return ref_service.auto_match_tts_voice(req, tts_service=tts)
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


class TtsPreviewRequest(BaseModel):
    text: str = Field(default="Welcome to ZezEdit. Watch how natural this offline voice sounds!", min_length=2, max_length=240)
    provider_id: Optional[str] = None
    voice_id: Optional[str] = None
    delivery_style: str = "storytelling"
    speaking_rate: float = Field(default=1.0, ge=0.65, le=1.5)


@router.get("/tts/models")
def get_offline_voice_models_status(request: Request):
    """Return unified status for offline TTS weights (Kokoro-82M), Whisper, SAPI, and Ollama."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    return get_unified_ai_voice_models_status(settings)


@router.post("/tts/models/kokoro/verify")
def verify_kokoro_model(request: Request):
    """Verify Kokoro-82M ONNX file sizes and SHA-256 digests against manifest.json."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    weights_dir = settings.storage_root / "models" / "tts" / "kokoro"
    return verify_kokoro_checksums(weights_dir)


@router.post("/tts/models/kokoro/download")
def download_kokoro_model(
    request: Request,
    force: bool = Query(default=False),
):
    """Download or re-download official Apache-2.0 Kokoro-82M v1.0 ONNX weights."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    weights_dir = settings.storage_root / "models" / "tts" / "kokoro"
    return download_kokoro_weights(weights_dir, force=force)


@router.delete("/tts/models/kokoro")
def remove_kokoro_model(request: Request):
    """Safely delete downloaded Kokoro-82M ONNX model weights to reclaim disk space."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    weights_dir = settings.storage_root / "models" / "tts" / "kokoro"
    return delete_kokoro_weights(weights_dir)


@router.post("/tts/preview")
def preview_tts_voice(
    req: TtsPreviewRequest,
    tts: TtsVoiceService = Depends(get_tts_service),
):
    """Synthesize a short disposable preview WAV for Settings live voice playback."""
    try:
        wav_path = tts.synthesize_preview(
            text=req.text,
            provider_id=req.provider_id,
            voice_id=req.voice_id,
            delivery_style=req.delivery_style,
            speaking_rate=req.speaking_rate,
        )
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return FileResponse(str(wav_path), media_type="audio/wav", filename=wav_path.name)


@router.get("/presenter/providers", response_model=List[AvatarProviderCapability])
def list_avatar_providers(
    generator: AvatarGeneratorService = Depends(get_avatar_generator_service),
):
    """Report honest hardware/API availability for every avatar presenter provider."""
    return generator.list_providers()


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


# --- Persistent Custom Presenter Profiles (ZE-13.2) ---


@router.get("/presenters", response_model=List[PresenterProfileResponse])
def list_presenter_profiles(
    project_id: Optional[str] = Query(default=None),
    service: PresenterProfileService = Depends(get_presenter_profile_service),
):
    """List reusable global and project-scoped presenter profiles."""
    return service.list_profiles(project_id=project_id)


@router.post("/presenters", response_model=PresenterProfileResponse, status_code=201)
def create_presenter_profile(
    req: PresenterProfileCreateRequest,
    service: PresenterProfileService = Depends(get_presenter_profile_service),
):
    """Create a locked custom presenter identity profile."""
    try:
        return service.create_profile(req)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/presenters/{profile_id}", response_model=PresenterProfileResponse)
def get_presenter_profile(
    profile_id: str,
    service: PresenterProfileService = Depends(get_presenter_profile_service),
):
    try:
        return service.get_profile(profile_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.patch("/presenters/{profile_id}", response_model=PresenterProfileResponse)
def update_presenter_profile(
    profile_id: str,
    req: PresenterProfileUpdateRequest,
    service: PresenterProfileService = Depends(get_presenter_profile_service),
):
    try:
        return service.update_profile(profile_id, req)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/presenters/{profile_id}")
def delete_presenter_profile(
    profile_id: str,
    service: PresenterProfileService = Depends(get_presenter_profile_service),
):
    try:
        return service.delete_profile(profile_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/presenters/{profile_id}/reference-image", response_model=PresenterProfileUploadResponse)
async def upload_presenter_reference_image(
    profile_id: str,
    file: UploadFile = File(...),
    consent_confirmed: bool = Form(default=False),
    service: PresenterProfileService = Depends(get_presenter_profile_service),
):
    """Upload and validate an exact master reference photo with SHA-256 identity lock."""
    content = await file.read()
    try:
        return service.upload_reference_image(
            profile_id=profile_id,
            content=content,
            filename=file.filename or "reference.png",
            consent_confirmed=consent_confirmed,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/presenters/{profile_id}/reference-image")
def get_presenter_reference_image(
    profile_id: str,
    service: PresenterProfileService = Depends(get_presenter_profile_service),
):
    """Serve the locked master reference photo stored inside managed storage."""
    try:
        path = service.resolve_reference_image_path(profile_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return FileResponse(str(path))


@router.post("/presenters/{profile_id}/generate-pack", response_model=GeneratePackResponse)
def generate_presenter_expression_pack(
    profile_id: str,
    req: GeneratePackRequest = Body(default_factory=GeneratePackRequest),
    generator: AvatarGeneratorService = Depends(get_avatar_generator_service),
):
    """Generate an identity-locked multi-expression card pack using a ready provider."""
    try:
        return generator.generate_expression_pack(profile_id=profile_id, req=req)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/presenters/{profile_id}/pack/{mood}")
def get_presenter_expression_image(
    profile_id: str,
    mood: str,
    generator: AvatarGeneratorService = Depends(get_avatar_generator_service),
):
    """Serve one generated expression card PNG from managed presenter storage."""
    try:
        path = generator.resolve_pack_image_path(profile_id=profile_id, mood=mood)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return FileResponse(str(path))


# ---------------------------------------------------------------------------
# Optional, cleanly removable Modular 3D Avatar Engine endpoints (ZE-21.1)
# ---------------------------------------------------------------------------

@router.get("/avatar-3d/status")
def get_avatar_3d_status():
    """Probe the isolated Modular 3D Avatar Engine without hard-coupling core startup."""
    try:
        from app.voice_studio.avatar_3d import get_avatar_3d_capability

        return get_avatar_3d_capability()
    except ImportError:
        return {"enabled": False, "removable_module": True, "reason": "avatar_3d module not installed"}


@router.get("/avatar-3d/presets")
def get_avatar_3d_presets():
    """List available 3D avatar host presets."""
    try:
        from app.voice_studio.avatar_3d import list_3d_presets

        return list_3d_presets()
    except ImportError:
        raise HTTPException(status_code=503, detail="Modular 3D Avatar Engine is not installed.")


@router.post("/avatar-3d/render")
def render_avatar_3d(
    payload: Dict[str, Any] = Body(...),
    request: Request = None,  # type: ignore[assignment]
):
    """Render an articulated 3D avatar MP4 synced to a narration WAV (or silent observer mode)."""
    try:
        from app.voice_studio.avatar_3d import Avatar3DRenderRequest, render_3d_avatar_video
    except ImportError:
        raise HTTPException(status_code=503, detail="Modular 3D Avatar Engine is not installed.")

    settings = getattr(request.app.state, "settings", None) if request is not None else None
    try:
        req_model = Avatar3DRenderRequest.model_validate(payload)
        return render_3d_avatar_video(req_model, settings=settings)
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
