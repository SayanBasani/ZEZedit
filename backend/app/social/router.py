"""Isolated FastAPI router for the Social Publishing & Account Connection subsystem."""

import logging
from typing import List, Optional
from urllib.parse import urlencode

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, StreamingResponse

from app.core.config import Settings, get_settings
from app.core.errors import AppError, NotFoundError, ValidationError
from app.core.storage import StorageLayout
from app.social.config import is_social_publishing_enabled
from app.social.schemas import (
    DestinationPreferencesResponse,
    DestinationPreferencesUpdateRequest,
    DestinationSelectionValidationRequest,
    DestinationSelectionValidationResponse,
    DestinationSessionResponse,
    ManualFallbackDataRequest,
    ManualFallbackDataResponse,
    OAuthFinalizeRequest,
    OAuthFinalizeResponse,
    OAuthSessionStatusResponse,
    OAuthStartRequest,
    OAuthStartResponse,
    SocialAccountConnectRequest,
    SocialAccountResponse,
    SocialAccountUpdateRequest,
    SocialConfigStatusResponse,
    SocialPlatformInfo,
    SocialPublicationRecordResponse,
    SocialPublishRequest,
    SocialPublishResponse,
    TroubleshootingItemResponse,
    YouTubePreflightResponse,
    PlatformPreflightResponse,
    ConfigurationCenterStatusResponse,
    EnvImportRequest,
    EnvImportResultResponse,
    PlatformConfigSummary,
    PlatformCredentialSaveRequest,
    PlatformRemovalImpactResponse,
    PlatformToggleRequest,
    PlatformValidationResponse,
    SetupGuideSection,
    DuplicateCheckResponse,
)
from app.social.service import SocialService
from app.social.configuration import SocialConfigurationService
from app.social.metadata.schemas import (
    ExportReviewContractResponse,
    MetadataAcknowledgeRequest,
    MetadataDraftUpdateRequest,
    MetadataGenerateRequest,
    MetadataPlatform,
    MetadataRegenerateRequest,
    MetadataReviewRequest,
    MetadataSelectVariantRequest,
    SocialMetadataDraftResponse,
)
from app.social.metadata.service import SocialMetadataService
from app.social.publishing.coordinator import MultiPublishCoordinator
from app.social.publishing.schemas import (
    JobSyncResponse,
    ManualPublishConfirmRequest,
    MultiPublishSubmitRequest,
    PublishJobResponse,
    PublishRequestResponse,
    PublishingHistoryItemResponse,
    PublishingHistoryListResponse,
    PublishingJobDetailResponse,
    RequestSyncResponse,
    RetryEligibilityResponse,
)
from app.social.publishing.scheduler import (
    BulkBatchCreateRequest,
    BulkBatchValidateRequest,
    BulkBatchValidateResponse,
    BulkReorderRequest,
    BulkRescheduleRequest,
    BulkSchedulerService,
    OverdueRecoverRequest,
    PublicationBatchResponse,
    ScheduledPublicationResponse,
)
from app.social.publishing.storage import stream_file_chunks

logger = logging.getLogger("zezedit.social.api")

router = APIRouter(prefix="/social", tags=["social-publishing"])


def get_social_service(request: Request) -> SocialService:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    if not is_social_publishing_enabled(settings):
        raise HTTPException(
            status_code=404,
            detail="Social publishing subsystem is disabled.",
        )
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    return SocialService(settings=settings, db_path=layout.db_file)


def get_bulk_scheduler(request: Request) -> BulkSchedulerService:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    if not is_social_publishing_enabled(settings):
        raise HTTPException(
            status_code=404,
            detail="Social publishing subsystem is disabled.",
        )
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    return BulkSchedulerService(settings=settings, db_path=layout.db_file)


def get_metadata_service(request: Request) -> SocialMetadataService:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    if not is_social_publishing_enabled(settings):
        raise HTTPException(
            status_code=404,
            detail="Social publishing subsystem is disabled.",
        )
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    return SocialMetadataService(settings=settings, db_path=layout.db_file)


def get_publish_coordinator(request: Request) -> MultiPublishCoordinator:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    if not is_social_publishing_enabled(settings):
        raise HTTPException(
            status_code=404,
            detail="Social publishing subsystem is disabled.",
        )
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    return MultiPublishCoordinator(settings=settings, db_path=layout.db_file)


def get_social_configuration_service(request: Request) -> SocialConfigurationService:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    if not is_social_publishing_enabled(settings):
        raise HTTPException(
            status_code=404,
            detail="Social publishing subsystem is disabled.",
        )
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    return SocialConfigurationService(settings=settings, db_path=layout.db_file)


def get_owner_key(x_zezedit_owner: Optional[str] = Header(default="default")) -> str:
    cleaned = (x_zezedit_owner or "default").strip()
    return cleaned or "default"


# -----------------------------------------------------------------------------
# Configuration, Platforms & Troubleshooting
# -----------------------------------------------------------------------------

@router.get("/config/status", response_model=SocialConfigStatusResponse)
def get_social_config_status(
    service: SocialService = Depends(get_social_service),
) -> SocialConfigStatusResponse:
    """Return non-sensitive OAuth configuration readiness per platform."""
    return service.get_config_status()


@router.get("/config/preflight/youtube", response_model=YouTubePreflightResponse)
def get_youtube_preflight(
    service: SocialService = Depends(get_social_service),
) -> YouTubePreflightResponse:
    """Return comprehensive non-sensitive preflight validation for YouTube OAuth."""
    return service.get_youtube_preflight()


@router.get("/config/preflight/instagram", response_model=PlatformPreflightResponse)
def get_instagram_preflight(
    export_id: Optional[str] = Query(None),
    owner_key: str = Depends(get_owner_key),
    service: SocialService = Depends(get_social_service),
) -> PlatformPreflightResponse:
    """Return comprehensive non-sensitive preflight validation for Instagram Reels publishing."""
    return service.get_instagram_preflight(owner_key=owner_key, export_id=export_id)


@router.get("/config/preflight/facebook", response_model=PlatformPreflightResponse)
def get_facebook_preflight(
    export_id: Optional[str] = Query(None),
    owner_key: str = Depends(get_owner_key),
    service: SocialService = Depends(get_social_service),
) -> PlatformPreflightResponse:
    """Return comprehensive non-sensitive preflight validation for Facebook Reels publishing."""
    return service.get_facebook_preflight(owner_key=owner_key, export_id=export_id)


@router.get("/config/preflight/{platform}", response_model=PlatformPreflightResponse)
def get_platform_preflight(
    platform: str,
    export_id: Optional[str] = Query(None),
    owner_key: str = Depends(get_owner_key),
    service: SocialService = Depends(get_social_service),
) -> PlatformPreflightResponse:
    """Return unified non-sensitive preflight validation for a specified social platform."""
    try:
        return service.get_platform_preflight(platform=platform, owner_key=owner_key, export_id=export_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/troubleshooting", response_model=List[TroubleshootingItemResponse])
def get_social_troubleshooting(
    service: SocialService = Depends(get_social_service),
) -> List[TroubleshootingItemResponse]:
    """Return guided troubleshooting steps for common social connection errors."""
    return service.get_troubleshooting_guide()


@router.get("/platforms", response_model=List[SocialPlatformInfo])
def list_social_platforms(
    owner_key: str = Depends(get_owner_key),
    service: SocialService = Depends(get_social_service),
) -> List[SocialPlatformInfo]:
    """List supported social publishing platforms with connection counts and readiness."""
    return service.list_platforms(owner_key=owner_key)


# -----------------------------------------------------------------------------
# Stage 8B: Social Platform Configuration Center Endpoints
# -----------------------------------------------------------------------------

@router.get("/configuration/status", response_model=ConfigurationCenterStatusResponse)
def get_configuration_center_status(
    owner_key: str = Depends(get_owner_key),
    service: SocialConfigurationService = Depends(get_social_configuration_service),
) -> ConfigurationCenterStatusResponse:
    """Return comprehensive non-sensitive configuration center health, precedence, and platform statuses."""
    return service.get_status(owner_key=owner_key)


@router.get("/configuration/platforms", response_model=List[PlatformConfigSummary])
def list_configuration_platforms(
    owner_key: str = Depends(get_owner_key),
    service: SocialConfigurationService = Depends(get_social_configuration_service),
) -> List[PlatformConfigSummary]:
    """List platform application developer credentials and precedence summaries."""
    status = service.get_status(owner_key=owner_key)
    return status.platforms


@router.get("/configuration/platforms/{platform}", response_model=PlatformConfigSummary)
def get_configuration_platform(
    platform: str,
    owner_key: str = Depends(get_owner_key),
    service: SocialConfigurationService = Depends(get_social_configuration_service),
) -> PlatformConfigSummary:
    """Get single platform developer configuration summary without secrets."""
    status = service.get_status(owner_key=owner_key)
    match = next((p for p in status.platforms if p.platform == platform), None)
    if not match:
        raise HTTPException(status_code=404, detail=f"Configuration platform '{platform}' not found.")
    return match


@router.post("/configuration/platforms/{platform}", response_model=PlatformConfigSummary)
def save_platform_credentials(
    platform: str,
    req: PlatformCredentialSaveRequest,
    owner_key: str = Depends(get_owner_key),
    service: SocialConfigurationService = Depends(get_social_configuration_service),
) -> PlatformConfigSummary:
    """Save or update developer credentials for a platform (encrypted at rest with AES-256-GCM)."""
    try:
        return service.save_platform_credentials(owner_key=owner_key, platform=platform, req=req)
    except (ValidationError, AppError) as exc:
        raise HTTPException(status_code=getattr(exc, "status_code", 400), detail=getattr(exc, "message", str(exc)))


@router.patch("/configuration/platforms/{platform}/toggle", response_model=PlatformConfigSummary)
def toggle_platform_configuration(
    platform: str,
    req: PlatformToggleRequest,
    owner_key: str = Depends(get_owner_key),
    service: SocialConfigurationService = Depends(get_social_configuration_service),
) -> PlatformConfigSummary:
    """Enable or disable an individual social platform integration."""
    try:
        return service.toggle_platform(owner_key=owner_key, platform=platform, is_enabled=req.is_enabled)
    except (ValidationError, AppError) as exc:
        raise HTTPException(status_code=getattr(exc, "status_code", 400), detail=getattr(exc, "message", str(exc)))


@router.get("/configuration/platforms/{platform}/removal-impact", response_model=PlatformRemovalImpactResponse)
def inspect_platform_removal_impact(
    platform: str,
    owner_key: str = Depends(get_owner_key),
    service: SocialConfigurationService = Depends(get_social_configuration_service),
) -> PlatformRemovalImpactResponse:
    """Inspect dependent accounts and consequences before removing platform credentials."""
    return service.inspect_removal_impact(owner_key=owner_key, platform=platform)


@router.delete("/configuration/platforms/{platform}", response_model=PlatformRemovalImpactResponse)
def remove_platform_credentials(
    platform: str,
    force: bool = Query(False, description="Force removal even if dependent accounts exist"),
    owner_key: str = Depends(get_owner_key),
    service: SocialConfigurationService = Depends(get_social_configuration_service),
) -> PlatformRemovalImpactResponse:
    """Remove stored application credentials (preserves connected accounts, videos, and history)."""
    try:
        return service.remove_credentials(owner_key=owner_key, platform=platform, force=force)
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)



@router.post("/configuration/platforms/{platform}/test", response_model=PlatformValidationResponse)
def test_platform_configuration(
    platform: str,
    owner_key: str = Depends(get_owner_key),
    service: SocialConfigurationService = Depends(get_social_configuration_service),
) -> PlatformValidationResponse:
    """Validate platform credentials, encryption cipher, format, and redirect URIs."""
    try:
        return service.test_platform_configuration(owner_key=owner_key, platform=platform)
    except (ValidationError, AppError) as exc:
        raise HTTPException(status_code=getattr(exc, "status_code", 400), detail=getattr(exc, "message", str(exc)))


@router.post("/configuration/import-env", response_model=EnvImportResultResponse)
def import_credentials_from_env(
    req: EnvImportRequest = Body(default_factory=EnvImportRequest),
    owner_key: str = Depends(get_owner_key),
    service: SocialConfigurationService = Depends(get_social_configuration_service),
) -> EnvImportResultResponse:
    """Safely import existing recognized .env social credentials into encrypted database storage."""
    try:
        return service.import_from_env(owner_key=owner_key, overwrite=req.overwrite)
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)



@router.get("/configuration/guides", response_model=List[SetupGuideSection])
def get_configuration_guides(
    service: SocialConfigurationService = Depends(get_social_configuration_service),
) -> List[SetupGuideSection]:
    """Retrieve permanent, structured setup instructions for Google and Meta."""
    return service.get_setup_guides()


# -----------------------------------------------------------------------------
# Guided OAuth Connection Flows (Stage 2)
# -----------------------------------------------------------------------------

@router.post("/oauth/start", response_model=OAuthStartResponse)
def start_oauth_flow(
    req: OAuthStartRequest,
    owner_key: str = Depends(get_owner_key),
    service: SocialService = Depends(get_social_service),
) -> OAuthStartResponse:
    """Start an official OAuth 2.0 connection session with state and PKCE."""
    try:
        return service.start_oauth(req.platform, owner_key=owner_key, redirect_uri=req.redirect_uri)
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)



@router.get("/oauth/callback/{platform}")
def oauth_callback_redirect(
    platform: str,
    state: str = Query(""),
    code: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
    error_description: Optional[str] = Query(None),
    service: SocialService = Depends(get_social_service),
):
    """Handle browser OAuth callback from Google/Meta and redirect cleanly to the frontend wizard."""
    try:
        session = service.handle_oauth_callback(
            platform,
            state=state,
            code=code,
            error=error,
            error_description=error_description,
        )
        qs = urlencode(
            {
                "oauth_session": session.session_id,
                "platform": platform,
                "status": session.status,
            }
        )
        return RedirectResponse(url=f"{service.config.frontend_base_url}/social/accounts?{qs}", status_code=302)
    except AppError as exc:
        qs = urlencode(
            {
                "platform": platform,
                "status": "failed",
                "error_code": exc.code,
                "error_message": exc.message,
            }
        )
        return RedirectResponse(url=f"{service.config.frontend_base_url}/social/accounts?{qs}", status_code=302)


@router.post("/oauth/callback/{platform}", response_model=OAuthSessionStatusResponse)
def oauth_callback_api(
    platform: str,
    state: str = Query(...),
    code: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
    error_description: Optional[str] = Query(None),
    service: SocialService = Depends(get_social_service),
) -> OAuthSessionStatusResponse:
    """JSON OAuth callback endpoint for programmatic/API verification."""
    try:
        return service.handle_oauth_callback(
            platform,
            state=state,
            code=code,
            error=error,
            error_description=error_description,
        )
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)



@router.get("/oauth/sessions/{session_id}", response_model=OAuthSessionStatusResponse)
def get_oauth_session_status(
    session_id: str,
    owner_key: str = Depends(get_owner_key),
    service: SocialService = Depends(get_social_service),
) -> OAuthSessionStatusResponse:
    """Inspect safe OAuth session status and discovered accounts (never returns tokens)."""
    try:
        return service.get_oauth_session(session_id, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/oauth/sessions/{session_id}/finalize", response_model=OAuthFinalizeResponse)
def finalize_oauth_session(
    session_id: str,
    req: OAuthFinalizeRequest,
    owner_key: str = Depends(get_owner_key),
    service: SocialService = Depends(get_social_service),
) -> OAuthFinalizeResponse:
    """Save user-selected discovered channels/Pages/accounts with AES-256-GCM encryption."""
    try:
        return service.finalize_oauth_session(
            session_id,
            selected_account_ids=req.selected_account_ids,
            labels=req.labels,
            owner_key=owner_key,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)



# -----------------------------------------------------------------------------
# Account Management
# -----------------------------------------------------------------------------

@router.get("/accounts", response_model=List[SocialAccountResponse])
def list_connected_accounts(
    owner_key: str = Depends(get_owner_key),
    service: SocialService = Depends(get_social_service),
) -> List[SocialAccountResponse]:
    """List connected social accounts with token expiry status and safe metadata."""
    return service.list_connected_accounts(owner_key=owner_key)


@router.post("/accounts/connect", response_model=SocialAccountResponse, status_code=201)
def connect_social_account(
    req: SocialAccountConnectRequest,
    owner_key: str = Depends(get_owner_key),
    service: SocialService = Depends(get_social_service),
) -> SocialAccountResponse:
    """Store social account credentials with AES-256-GCM authenticated encryption at rest."""
    try:
        return service.connect_account(req, owner_key=owner_key)
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    except Exception as exc:
        logger.error("Failed to connect social account: %s", type(exc).__name__)
        raise HTTPException(status_code=500, detail="Failed to connect social account.")


@router.patch("/accounts/{account_id}", response_model=SocialAccountResponse)
def update_social_account(
    account_id: str,
    req: SocialAccountUpdateRequest,
    owner_key: str = Depends(get_owner_key),
    service: SocialService = Depends(get_social_service),
) -> SocialAccountResponse:
    """Update user-defined display label for a connected account."""
    try:
        return service.update_account(account_id, req, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/accounts/{account_id}/validate", response_model=SocialAccountResponse)
def validate_social_account(
    account_id: str,
    owner_key: str = Depends(get_owner_key),
    service: SocialService = Depends(get_social_service),
) -> SocialAccountResponse:
    """Validate credentials and refresh expired YouTube tokens where supported."""
    try:
        return service.validate_account(account_id, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)



@router.delete("/accounts/{account_id}")
def disconnect_social_account(
    account_id: str,
    owner_key: str = Depends(get_owner_key),
    service: SocialService = Depends(get_social_service),
):
    """Revoke provider token where supported and delete stored credentials (preserving history)."""
    try:
        service.disconnect_account(account_id, owner_key=owner_key)
        return {"account_id": account_id, "deleted": True}
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


# -----------------------------------------------------------------------------
# Destination Preferences, Default Session & Validation (Stage 3)
# -----------------------------------------------------------------------------

@router.get("/destinations/preferences", response_model=DestinationPreferencesResponse)
def get_destination_preferences(
    owner_key: str = Depends(get_owner_key),
    service: SocialService = Depends(get_social_service),
) -> DestinationPreferencesResponse:
    """Get user-specific default publishing destination preferences."""
    return service.get_destination_preferences(owner_key=owner_key)


@router.put("/destinations/preferences", response_model=DestinationPreferencesResponse)
def update_destination_preferences(
    req: DestinationPreferencesUpdateRequest,
    owner_key: str = Depends(get_owner_key),
    service: SocialService = Depends(get_social_service),
) -> DestinationPreferencesResponse:
    """Update user-specific default publishing destination preferences."""
    return service.update_destination_preferences(req, owner_key=owner_key)


@router.get("/destinations/session", response_model=DestinationSessionResponse)
def get_destination_session(
    owner_key: str = Depends(get_owner_key),
    service: SocialService = Depends(get_social_service),
) -> DestinationSessionResponse:
    """Fetch live account eligibility and default selected destinations for a publishing session."""
    return service.get_destination_session(owner_key=owner_key)


@router.post("/destinations/validate", response_model=DestinationSelectionValidationResponse)
def validate_destination_selection(
    req: DestinationSelectionValidationRequest,
    owner_key: str = Depends(get_owner_key),
    service: SocialService = Depends(get_social_service),
) -> DestinationSelectionValidationResponse:
    """Validate selected destination accounts, video ownership, duplicates, and live eligibility."""
    try:
        return service.validate_destination_selection(req, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# -----------------------------------------------------------------------------
# AI Social Metadata Assistant (Stage 4)
# -----------------------------------------------------------------------------

@router.post("/metadata/generate", response_model=List[SocialMetadataDraftResponse])
def generate_social_metadata(
    req: MetadataGenerateRequest,
    owner_key: str = Depends(get_owner_key),
    service: SocialMetadataService = Depends(get_metadata_service),
) -> List[SocialMetadataDraftResponse]:
    """Generate clip-grounded, platform-specific metadata drafts for an export."""
    try:
        return service.generate_metadata(req, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.post("/metadata/bulk-generate")
def bulk_generate_social_metadata(
    req: dict,
    owner_key: str = Depends(get_owner_key),
    service: SocialMetadataService = Depends(get_metadata_service),
):
    from app.social.metadata.schemas import BulkMetadataGenerateRequest

    try:
        parsed = BulkMetadataGenerateRequest(**req)
        return service.generate_bulk_metadata(parsed, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.post("/metadata/generate-fields")
def generate_independent_metadata_fields(
    req: dict,
    owner_key: str = Depends(get_owner_key),
    service: SocialMetadataService = Depends(get_metadata_service),
):
    from app.social.metadata.schemas import IndependentFieldsGenerateRequest

    try:
        parsed = IndependentFieldsGenerateRequest(**req)
        return service.generate_fields(parsed, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.post("/metadata/bulk-validate")
def bulk_validate_social_metadata(
    req: dict,
    service: SocialMetadataService = Depends(get_metadata_service),
):
    from app.social.metadata.schemas import BulkValidateRequest

    try:
        parsed = BulkValidateRequest(**req)
        return service.validate_bulk_metadata(parsed)
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("/metadata/{export_id}/unified")
def get_unified_social_metadata(
    export_id: str,
    project_id: Optional[str] = Query(default=None),
    owner_key: str = Depends(get_owner_key),
    service: SocialMetadataService = Depends(get_metadata_service),
):
    try:
        return service.get_unified_bundle(export_id, project_id=project_id, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.put("/metadata/{export_id}/shared")
def update_shared_social_metadata(
    export_id: str,
    req: dict,
    owner_key: str = Depends(get_owner_key),
    service: SocialMetadataService = Depends(get_metadata_service),
):
    from app.social.metadata.schemas import SharedMetadataUpdateRequest

    try:
        parsed = SharedMetadataUpdateRequest(**req)
        return service.update_shared_context(export_id, parsed, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)



@router.get("/metadata/{export_id}", response_model=List[SocialMetadataDraftResponse])
def list_social_metadata_drafts(
    export_id: str,
    owner_key: str = Depends(get_owner_key),
    service: SocialMetadataService = Depends(get_metadata_service),
) -> List[SocialMetadataDraftResponse]:
    """Retrieve saved metadata drafts for an export."""
    return service.list_drafts(export_id, owner_key=owner_key)


@router.put("/metadata/{export_id}/{platform}", response_model=SocialMetadataDraftResponse)
def update_social_metadata_draft(
    export_id: str,
    platform: str,
    req: MetadataDraftUpdateRequest,
    owner_key: str = Depends(get_owner_key),
    service: SocialMetadataService = Depends(get_metadata_service),
) -> SocialMetadataDraftResponse:
    """Save user edits to a platform metadata draft and re-run validation/risk review."""
    try:
        return service.update_draft(export_id, platform, req, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/metadata/{export_id}/{platform}/select-variant", response_model=SocialMetadataDraftResponse)
def select_social_metadata_variant(
    export_id: str,
    platform: str,
    req: MetadataSelectVariantRequest,
    owner_key: str = Depends(get_owner_key),
    service: SocialMetadataService = Depends(get_metadata_service),
) -> SocialMetadataDraftResponse:
    """Switch active draft variant (recommended, alt_1, alt_2)."""
    try:
        return service.select_variant(export_id, platform, req, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/metadata/{export_id}/{platform}/regenerate", response_model=SocialMetadataDraftResponse)
def regenerate_social_metadata(
    export_id: str,
    platform: str,
    req: MetadataRegenerateRequest,
    owner_key: str = Depends(get_owner_key),
    service: SocialMetadataService = Depends(get_metadata_service),
) -> SocialMetadataDraftResponse:
    """Regenerate one platform or a single field while preserving other platforms."""
    try:
        return service.regenerate(export_id, platform, req, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)



@router.post("/metadata/{export_id}/{platform}/restore", response_model=SocialMetadataDraftResponse)
def restore_recommended_social_metadata(
    export_id: str,
    platform: str,
    project_id: str = Query(..., min_length=1),
    owner_key: str = Depends(get_owner_key),
    service: SocialMetadataService = Depends(get_metadata_service),
) -> SocialMetadataDraftResponse:
    """Restore the recommended AI-generated draft for a platform."""
    try:
        return service.restore_recommended(export_id, platform, project_id, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/metadata/{export_id}/{platform}/review", response_model=SocialMetadataDraftResponse)
def review_social_metadata(
    export_id: str,
    platform: str,
    project_id: Optional[str] = Query(None, min_length=1),
    req: Optional[MetadataReviewRequest] = Body(None),
    owner_key: str = Depends(get_owner_key),
    service: SocialMetadataService = Depends(get_metadata_service),
) -> SocialMetadataDraftResponse:
    """Run validation and conservative Stage 5 risk review on the current draft."""
    resolved_project_id = (req.project_id if req else None) or project_id
    if not resolved_project_id:
        raise HTTPException(status_code=400, detail="project_id is required.")
    try:
        return service.review_draft(
            export_id,
            platform,
            resolved_project_id,
            run_ai_review=bool(req.run_ai_review) if req else False,
            force_refresh=bool(req.force_refresh) if req else False,
            owner_key=owner_key,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/metadata/{export_id}/{platform}/acknowledge", response_model=SocialMetadataDraftResponse)
def acknowledge_social_metadata_review(
    export_id: str,
    platform: str,
    req: MetadataAcknowledgeRequest,
    owner_key: str = Depends(get_owner_key),
    service: SocialMetadataService = Depends(get_metadata_service),
) -> SocialMetadataDraftResponse:
    """Record or clear user acknowledgement of human-review warnings for the current draft."""
    try:
        return service.acknowledge_review(export_id, platform, req, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/metadata/{export_id}/review-contract", response_model=ExportReviewContractResponse)
def get_social_metadata_review_contract(
    export_id: str,
    project_id: str = Query(..., min_length=1),
    platforms: Optional[List[MetadataPlatform]] = Query(None),
    owner_key: str = Depends(get_owner_key),
    service: SocialMetadataService = Depends(get_metadata_service),
) -> ExportReviewContractResponse:
    """Return reusable publishing-readiness review contract across selected platforms."""
    try:
        return service.get_review_contract(
            export_id,
            project_id,
            platforms=platforms,
            owner_key=owner_key,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# -----------------------------------------------------------------------------
# Publishing & Manual Fallback (Existing Stage 1 boundary)
# -----------------------------------------------------------------------------

@router.post("/publish", response_model=SocialPublishResponse)
def publish_video_to_social(
    req: SocialPublishRequest,
    owner_key: str = Depends(get_owner_key),
    service: SocialService = Depends(get_social_service),
) -> SocialPublishResponse:
    """Publish a rendered video export to YouTube, Instagram, or Facebook."""
    try:
        return service.publish_video(req, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    except Exception as exc:
        logger.error("Social publishing request failed: %s", type(exc).__name__)
        raise HTTPException(status_code=500, detail="Social publishing request failed.")


@router.post("/manual-fallback", response_model=ManualFallbackDataResponse)
def get_manual_fallback(
    req: ManualFallbackDataRequest,
    service: SocialService = Depends(get_social_service),
) -> ManualFallbackDataResponse:
    """Generate ready-to-copy title, caption, hashtags, and official upload portal link."""
    try:
        return service.get_manual_fallback_data(
            project_id=req.project_id,
            export_id=req.export_id,
            platform=req.platform,
            custom_title=req.custom_title,
            custom_caption=req.custom_caption,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/history", response_model=List[SocialPublicationRecordResponse])
def get_publication_history(
    project_id: Optional[str] = Query(None),
    export_id: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    owner_key: str = Depends(get_owner_key),
    service: SocialService = Depends(get_social_service),
) -> List[SocialPublicationRecordResponse]:
    """Retrieve audit history of direct API and manual social publications."""
    return service.list_publications(project_id=project_id, export_id=export_id, limit=limit, owner_key=owner_key)


# -----------------------------------------------------------------------------
# Stage 6: Multi-Destination Publishing Execution & Scoped Media Delivery
# -----------------------------------------------------------------------------

@router.post("/publishing/submit", response_model=PublishRequestResponse)
def submit_multi_destination_publish(
    req: MultiPublishSubmitRequest,
    owner_key: str = Depends(get_owner_key),
    coordinator: MultiPublishCoordinator = Depends(get_publish_coordinator),
) -> PublishRequestResponse:
    """Validate all selected destinations, metadata, and review gate, then start independent child jobs."""
    try:
        return coordinator.submit_publish_request(req, owner_key=owner_key, run_async=True)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)



@router.get("/publishing/requests/{request_id}", response_model=PublishRequestResponse)
def get_publish_request_status(
    request_id: str,
    owner_key: str = Depends(get_owner_key),
    coordinator: MultiPublishCoordinator = Depends(get_publish_coordinator),
) -> PublishRequestResponse:
    req_obj = coordinator.repo.get_request(request_id=request_id, owner_key=owner_key)
    if not req_obj:
        raise HTTPException(status_code=404, detail=f"Publishing request '{request_id}' not found.")
    return req_obj


@router.get("/publishing/exports/{export_id}/requests", response_model=List[PublishRequestResponse])
def list_export_publish_requests(
    export_id: str,
    limit: int = Query(20, ge=1, le=100),
    owner_key: str = Depends(get_owner_key),
    coordinator: MultiPublishCoordinator = Depends(get_publish_coordinator),
) -> List[PublishRequestResponse]:
    return coordinator.repo.list_requests_for_export(owner_key=owner_key, export_id=export_id, limit=limit)


@router.post("/publishing/jobs/{job_id}/retry", response_model=PublishJobResponse)
def retry_publish_job(
    job_id: str,
    owner_key: str = Depends(get_owner_key),
    coordinator: MultiPublishCoordinator = Depends(get_publish_coordinator),
) -> PublishJobResponse:
    try:
        return coordinator.retry_job(job_id, owner_key=owner_key, run_async=True)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)



@router.post("/publishing/jobs/{job_id}/reconcile", response_model=PublishJobResponse)
def reconcile_publish_job(
    job_id: str,
    owner_key: str = Depends(get_owner_key),
    coordinator: MultiPublishCoordinator = Depends(get_publish_coordinator),
) -> PublishJobResponse:
    try:
        return coordinator.reconcile_job(job_id, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/publishing/jobs/{job_id}/sync", response_model=JobSyncResponse)
def sync_publish_job_status(
    job_id: str,
    owner_key: str = Depends(get_owner_key),
    coordinator: MultiPublishCoordinator = Depends(get_publish_coordinator),
) -> JobSyncResponse:
    """Trigger an on-demand 4D status sync against the remote platform API."""
    try:
        return coordinator.sync_job(job_id, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)



@router.get("/publishing/jobs/{job_id}/sync-status", response_model=JobSyncResponse)
def get_publish_job_sync_status(
    job_id: str,
    owner_key: str = Depends(get_owner_key),
    coordinator: MultiPublishCoordinator = Depends(get_publish_coordinator),
) -> JobSyncResponse:
    """Retrieve the latest synchronized status for a job."""
    try:
        return coordinator.sync_job(job_id, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)



@router.post("/publishing/requests/{request_id}/sync", response_model=RequestSyncResponse)
def sync_publish_request_status(
    request_id: str,
    owner_key: str = Depends(get_owner_key),
    coordinator: MultiPublishCoordinator = Depends(get_publish_coordinator),
) -> RequestSyncResponse:
    """Trigger an on-demand status sync across all child jobs in a publish request."""
    try:
        return coordinator.sync_request(request_id, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)




@router.post("/publishing/jobs/{job_id}/cancel", response_model=PublishJobResponse)
def cancel_publish_job(
    job_id: str,
    owner_key: str = Depends(get_owner_key),
    coordinator: MultiPublishCoordinator = Depends(get_publish_coordinator),
) -> PublishJobResponse:
    try:
        return coordinator.cancel_job(job_id, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/publishing/duplicate-check", response_model=DuplicateCheckResponse)
def check_publishing_duplicates(
    export_id: str = Query(..., description="Export ID to check for previous or similar uploads"),
    project_id: Optional[str] = Query(None, description="Optional project ID"),
    owner_key: str = Depends(get_owner_key),
    coordinator: MultiPublishCoordinator = Depends(get_publish_coordinator),
) -> DuplicateCheckResponse:
    """Check whether a video export or similar content has already been published across connected channels."""
    try:
        return coordinator.duplicates.check_duplicates(export_id, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)



@router.get("/publishing/history", response_model=PublishingHistoryListResponse)
def get_publishing_history(
    project_id: Optional[str] = Query(None, description="Optional project ID filter"),
    export_id: Optional[str] = Query(None, description="Optional export ID filter"),
    platform: Optional[str] = Query(None, description="Optional platform filter"),
    status: Optional[str] = Query(None, description="Optional status filter"),
    account_id: Optional[str] = Query(None, description="Optional account ID filter"),
    search: Optional[str] = Query(None, description="Search term for title, filename, account name, user label, ID, or URL"),
    limit: int = Query(50, ge=1, le=200, description="Page size limit"),
    offset: int = Query(0, ge=0, description="Offset for pagination"),
    owner_key: str = Depends(get_owner_key),
    coordinator: MultiPublishCoordinator = Depends(get_publish_coordinator),
) -> PublishingHistoryListResponse:
    """List and filter historical publishing records across jobs and publications with search and pagination."""
    try:
        return coordinator.get_publishing_history(
            project_id=project_id,
            export_id=export_id,
            platform=platform,
            status=status,
            account_id=account_id,
            search=search,
            limit=limit,
            offset=offset,
            owner_key=owner_key,
        )
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)



@router.get("/publishing/jobs/{job_id}/details", response_model=PublishingJobDetailResponse)
def get_publishing_job_detail(
    job_id: str,
    owner_key: str = Depends(get_owner_key),
    coordinator: MultiPublishCoordinator = Depends(get_publish_coordinator),
) -> PublishingJobDetailResponse:
    """Retrieve complete publication details including export metadata, account context, lifecycle audit, and retry eligibility."""
    try:
        return coordinator.get_job_detail(job_id, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)



@router.get("/publishing/jobs/{job_id}/retry-eligibility", response_model=RetryEligibilityResponse)
def get_publishing_job_retry_eligibility(
    job_id: str,
    owner_key: str = Depends(get_owner_key),
    coordinator: MultiPublishCoordinator = Depends(get_publish_coordinator),
) -> RetryEligibilityResponse:
    """Evaluate whether a publishing job can be safely retried without risk of duplicate upload or conflict."""
    try:
        return coordinator.get_job_retry_eligibility(job_id, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)



@router.post("/publishing/manual-confirm")
def confirm_manual_social_upload(
    req: ManualPublishConfirmRequest,
    owner_key: str = Depends(get_owner_key),
    coordinator: MultiPublishCoordinator = Depends(get_publish_coordinator),
):
    try:
        return coordinator.confirm_manual_upload(req, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/media-delivery/{token}")
def deliver_scoped_social_media(
    token: str,
    coordinator: MultiPublishCoordinator = Depends(get_publish_coordinator),
):
    """Serve an export video over a short-lived, single-job signed token for platform fetch."""
    try:
        file_path = coordinator.media_delivery.validate_and_consume(token)
        file_size = file_path.stat().st_size
        return StreamingResponse(
            stream_file_chunks(file_path),
            media_type="video/mp4",
            headers={
                "Content-Length": str(file_size),
                "Cache-Control": "no-store",
            },
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)



# ---------------------------------------------------------------------------
# Phase 5: Bulk Scheduling Endpoints (BP-01 to BP-10)
# ---------------------------------------------------------------------------


@router.get("/publishing/youtube-quota")
def get_youtube_daily_quota_status(
    x_zezedit_owner: Optional[str] = Header(default=None),
    scheduler: BulkSchedulerService = Depends(get_bulk_scheduler),
):
    """Return remaining daily YouTube Data API v3 upload capacity (~6 videos/day)."""
    owner_key = (x_zezedit_owner or "default").strip() or "default"
    return scheduler.get_youtube_daily_quota_status(owner_key=owner_key)


@router.post("/publishing/bulk/validate", response_model=BulkBatchValidateResponse)
def validate_bulk_schedule_items(
    req: BulkBatchValidateRequest,
    x_zezedit_owner: Optional[str] = Header(default=None),
    scheduler: BulkSchedulerService = Depends(get_bulk_scheduler),
):
    """Validate eligibility of asset/account/platform combinations before bulk scheduling."""
    owner_key = (x_zezedit_owner or "default").strip() or "default"
    return scheduler.validate_items(req, owner_key=owner_key)


@router.post("/publishing/bulk/batches", response_model=PublicationBatchResponse)
def create_bulk_schedule_batch(
    req: BulkBatchCreateRequest,
    x_zezedit_owner: Optional[str] = Header(default=None),
    scheduler: BulkSchedulerService = Depends(get_bulk_scheduler),
):
    """Create a persistent bulk publishing batch with deterministic schedule timestamps."""
    owner_key = (x_zezedit_owner or "default").strip() or "default"
    try:
        return scheduler.create_batch(req, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/publishing/bulk/batches", response_model=List[PublicationBatchResponse])
def list_bulk_schedule_batches(
    limit: int = Query(default=25, ge=1, le=100),
    x_zezedit_owner: Optional[str] = Header(default=None),
    scheduler: BulkSchedulerService = Depends(get_bulk_scheduler),
):
    """List persistent bulk publishing batches and their scheduled jobs."""
    owner_key = (x_zezedit_owner or "default").strip() or "default"
    return scheduler.list_batches(owner_key=owner_key, limit=limit)


@router.get("/publishing/bulk/batches/{batch_id}", response_model=PublicationBatchResponse)
def get_bulk_schedule_batch(
    batch_id: str,
    x_zezedit_owner: Optional[str] = Header(default=None),
    scheduler: BulkSchedulerService = Depends(get_bulk_scheduler),
):
    owner_key = (x_zezedit_owner or "default").strip() or "default"
    batch = scheduler.get_batch(batch_id, owner_key=owner_key)
    if not batch:
        raise HTTPException(status_code=404, detail=f"Batch '{batch_id}' not found.")
    return batch


@router.post("/publishing/bulk/batches/{batch_id}/pause", response_model=PublicationBatchResponse)
def pause_bulk_schedule_batch(
    batch_id: str,
    x_zezedit_owner: Optional[str] = Header(default=None),
    scheduler: BulkSchedulerService = Depends(get_bulk_scheduler),
):
    owner_key = (x_zezedit_owner or "default").strip() or "default"
    try:
        return scheduler.pause_batch(batch_id, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/publishing/bulk/batches/{batch_id}/resume", response_model=PublicationBatchResponse)
def resume_bulk_schedule_batch(
    batch_id: str,
    x_zezedit_owner: Optional[str] = Header(default=None),
    scheduler: BulkSchedulerService = Depends(get_bulk_scheduler),
):
    owner_key = (x_zezedit_owner or "default").strip() or "default"
    try:
        return scheduler.resume_batch(batch_id, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/publishing/bulk/batches/{batch_id}/reorder", response_model=PublicationBatchResponse)
def reorder_bulk_schedule_batch(
    batch_id: str,
    req: BulkReorderRequest,
    x_zezedit_owner: Optional[str] = Header(default=None),
    scheduler: BulkSchedulerService = Depends(get_bulk_scheduler),
):
    owner_key = (x_zezedit_owner or "default").strip() or "default"
    try:
        return scheduler.reorder_batch_jobs(batch_id, req.ordered_job_ids, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/publishing/bulk/jobs/{job_id}/pause", response_model=ScheduledPublicationResponse)
def pause_bulk_schedule_job(
    job_id: str,
    x_zezedit_owner: Optional[str] = Header(default=None),
    scheduler: BulkSchedulerService = Depends(get_bulk_scheduler),
):
    owner_key = (x_zezedit_owner or "default").strip() or "default"
    try:
        return scheduler.pause_job(job_id, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/publishing/bulk/jobs/{job_id}/resume", response_model=ScheduledPublicationResponse)
def resume_bulk_schedule_job(
    job_id: str,
    x_zezedit_owner: Optional[str] = Header(default=None),
    scheduler: BulkSchedulerService = Depends(get_bulk_scheduler),
):
    owner_key = (x_zezedit_owner or "default").strip() or "default"
    try:
        return scheduler.resume_job(job_id, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/publishing/bulk/jobs/{job_id}/cancel", response_model=ScheduledPublicationResponse)
def cancel_bulk_schedule_job(
    job_id: str,
    x_zezedit_owner: Optional[str] = Header(default=None),
    scheduler: BulkSchedulerService = Depends(get_bulk_scheduler),
):
    owner_key = (x_zezedit_owner or "default").strip() or "default"
    try:
        return scheduler.cancel_job(job_id, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/publishing/bulk/jobs/{job_id}/reschedule", response_model=ScheduledPublicationResponse)
def reschedule_bulk_schedule_job(
    job_id: str,
    req: BulkRescheduleRequest,
    x_zezedit_owner: Optional[str] = Header(default=None),
    scheduler: BulkSchedulerService = Depends(get_bulk_scheduler),
):
    owner_key = (x_zezedit_owner or "default").strip() or "default"
    try:
        return scheduler.reschedule_job(job_id, req, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/publishing/bulk/jobs/{job_id}/recover-overdue", response_model=ScheduledPublicationResponse)
def recover_overdue_bulk_job(
    job_id: str,
    req: OverdueRecoverRequest,
    x_zezedit_owner: Optional[str] = Header(default=None),
    scheduler: BulkSchedulerService = Depends(get_bulk_scheduler),
):
    owner_key = (x_zezedit_owner or "default").strip() or "default"
    try:
        return scheduler.recover_overdue_job(job_id, req, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/publishing/bulk/jobs/{job_id}/retry", response_model=ScheduledPublicationResponse)
def retry_bulk_schedule_job(
    job_id: str,
    x_zezedit_owner: Optional[str] = Header(default=None),
    scheduler: BulkSchedulerService = Depends(get_bulk_scheduler),
):
    owner_key = (x_zezedit_owner or "default").strip() or "default"
    try:
        return scheduler.retry_job(job_id, owner_key=owner_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))