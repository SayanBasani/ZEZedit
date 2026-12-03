"""Pydantic schemas for the isolated Social Publishing subsystem."""

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

SocialPlatformType = Literal["youtube", "instagram", "facebook"]

DestinationPreferenceMode = Literal[
    "all_eligible_connected_accounts",
    "remember_last_selected",
]

EligibilityStatusType = Literal[
    "eligible",
    "disconnected",
    "expired",
    "revoked",
    "requires_reconnection",
    "missing_permissions",
    "unsupported_account_type",
    "publishing_capability_unavailable",
    "temporarily_unavailable",
]

ConnectionStatusType = Literal[
    "not_connected",
    "awaiting_authorization",
    "connected",
    "missing_permissions",
    "expired",
    "requires_reconnection",
    "configuration_missing",
    "unsupported_account_type",
    "temporarily_unavailable",
    "revoked",
]


class SocialPlatformSpecs(BaseModel):
    max_duration_seconds: int
    aspect_ratios: List[str]
    max_file_size_mb: int
    recommended_codecs: str
    rate_limits: str
    requirements: List[str]


class SocialPlatformInfo(BaseModel):
    platform: str
    name: str
    description: str
    icon: str
    supported: bool = True
    direct_api_supported: bool = True
    manual_fallback_supported: bool = True
    manual_upload_url: str
    specs: SocialPlatformSpecs
    is_connected: bool = False
    connected_count: int = 0
    connected_account_name: Optional[str] = None
    connected_account_id: Optional[str] = None
    oauth_configured: bool = False
    missing_config_fields: List[str] = Field(default_factory=list)
    redirect_uri: str = ""


class PlatformConfigStatusResponse(BaseModel):
    platform: str
    configured: bool
    encryption_ready: bool
    missing_fields: List[str] = Field(default_factory=list)
    redirect_uri: str
    client_id_configured: bool = False
    client_secret_configured: bool = False
    required_scopes: List[str] = Field(default_factory=list)
    redirect_uri_consistent: bool = True
    callback_route_available: bool = True


class SocialConfigStatusResponse(BaseModel):
    social_publishing_enabled: bool
    encryption_ready: bool
    encryption_key_present: bool = False
    encryption_key_valid: bool = False
    platforms: List[PlatformConfigStatusResponse]


class YouTubePreflightResponse(BaseModel):
    feature_flag_enabled: bool
    encryption_key_present: bool
    encryption_key_valid: bool
    google_client_id_present: bool
    google_client_secret_present: bool
    redirect_uri: str
    redirect_uri_consistent: bool
    required_scopes: List[str]
    callback_route_available: bool
    status: str  # "ready" | "blocked" | "disabled"
    blocking_reasons: List[str] = Field(default_factory=list)
    configuration_source: Optional[str] = "environment"
    google_platform_enabled: bool = True


class MediaCompatibilityResult(BaseModel):
    export_id: str
    compatible: bool
    platform: str
    duration_seconds: Optional[float] = None
    width: Optional[int] = None
    height: Optional[int] = None
    aspect_ratio: Optional[str] = None
    file_size_bytes: Optional[int] = None
    container_format: Optional[str] = None
    video_codec: Optional[str] = None
    audio_codec: Optional[str] = None
    issues: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


class PlatformPreflightResponse(BaseModel):
    platform: str
    status: Literal["ready", "action_required", "blocked", "not_configured", "unknown"]
    feature_flag_enabled: bool
    encryption_key_present: bool
    encryption_key_valid: bool
    app_credentials_present: bool
    client_id_present: bool
    client_secret_present: bool
    platform_enabled: bool
    configuration_source: Optional[str] = "none"
    redirect_uri: str
    redirect_uri_consistent: bool
    required_scopes: List[str] = Field(default_factory=list)
    callback_route_available: bool = True
    public_delivery_url_ready: bool = True
    public_delivery_url: Optional[str] = None
    connected_accounts_count: int = 0
    eligible_accounts_count: int = 0
    ineligible_accounts_count: int = 0
    accounts_readiness_summary: Optional[str] = None
    blocking_reasons: List[str] = Field(default_factory=list)
    actionable_guidance: List[str] = Field(default_factory=list)
    media_compatibility: Optional[MediaCompatibilityResult] = None


class SocialAccountConnectRequest(BaseModel):
    platform: str = Field(..., description="Platform identifier: 'youtube', 'instagram', or 'facebook'")
    account_name: str = Field(..., min_length=1, max_length=100)
    access_token: str = Field(..., min_length=1)
    refresh_token: Optional[str] = None
    account_id: Optional[str] = None
    user_label: Optional[str] = None
    account_type: Optional[str] = None
    scopes: List[str] = Field(default_factory=list)
    expires_in_seconds: Optional[int] = None
    metadata: Optional[Dict[str, Any]] = None


class SocialAccountUpdateRequest(BaseModel):
    user_label: Optional[str] = Field(None, max_length=100)


class SocialAccountResponse(BaseModel):
    id: str
    platform: str
    account_name: str
    user_label: Optional[str] = None
    account_id: Optional[str] = None
    account_type: Optional[str] = None
    scopes: List[str] = Field(default_factory=list)
    has_refresh_token: bool
    token_expires_at: Optional[str] = None
    is_expired: bool = False
    requires_reconnection: bool = False
    connection_status: str = "connected"
    status_reason: Optional[str] = None
    suggested_action: Optional[str] = None
    eligible_for_publishing: bool = True
    eligibility_status: str = "eligible"
    eligibility_reason: Optional[str] = None
    authorized_at: Optional[str] = None
    last_validated_at: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: str
    updated_at: str


class DestinationPreferencesResponse(BaseModel):
    preference_mode: DestinationPreferenceMode = "all_eligible_connected_accounts"
    last_selected_account_ids: List[str] = Field(default_factory=list)
    updated_at: Optional[str] = None


class DestinationPreferencesUpdateRequest(BaseModel):
    preference_mode: Optional[DestinationPreferenceMode] = None
    last_selected_account_ids: Optional[List[str]] = None


class DestinationNotice(BaseModel):
    account_id: str
    account_name: str
    platform: str
    reason: str


class DestinationSessionResponse(BaseModel):
    preference_mode: DestinationPreferenceMode
    accounts: List[SocialAccountResponse]
    default_selected_account_ids: List[str]
    eligible_count: int
    ineligible_count: int
    notices: List[DestinationNotice] = Field(default_factory=list)


class DestinationSelectionValidationRequest(BaseModel):
    project_id: str = Field(..., min_length=1)
    export_id: str = Field(..., min_length=1)
    selected_account_ids: List[str] = Field(..., min_length=1)
    preference_mode: Optional[DestinationPreferenceMode] = None
    idempotency_key: Optional[str] = Field(None, max_length=128)


class DestinationAccountValidationResult(BaseModel):
    account_id: str
    platform: str
    account_name: str
    user_label: Optional[str] = None
    connection_status: str
    eligible: bool
    eligibility_status: str
    reason: Optional[str] = None


class DestinationSelectionValidationResponse(BaseModel):
    valid: bool
    project_id: str
    export_id: str
    preference_mode: DestinationPreferenceMode
    idempotency_key: Optional[str] = None
    total_selected: int
    eligible_count: int
    ineligible_count: int
    results: List[DestinationAccountValidationResult]


class OAuthStartRequest(BaseModel):
    platform: SocialPlatformType
    redirect_uri: Optional[str] = None


class OAuthStartResponse(BaseModel):
    session_id: str
    platform: str
    authorization_url: str
    redirect_uri: str
    scopes: List[str]
    expires_at: str


class DiscoveredAccountItem(BaseModel):
    account_id: str
    account_name: str
    account_type: str
    eligible: bool = True
    eligibility_reason: Optional[str] = None
    thumbnail_url: Optional[str] = None
    granted_scopes: List[str] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class OAuthSessionStatusResponse(BaseModel):
    session_id: str
    platform: str
    status: str  # awaiting_authorization | awaiting_selection | completed | cancelled | denied | failed
    discovered_accounts: List[DiscoveredAccountItem] = Field(default_factory=list)
    connected_account_ids: List[str] = Field(default_factory=list)
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    expires_at: str


class OAuthFinalizeRequest(BaseModel):
    selected_account_ids: List[str] = Field(..., min_length=1)
    labels: Dict[str, str] = Field(default_factory=dict)


class OAuthFinalizeResponse(BaseModel):
    session_id: str
    platform: str
    connected_accounts: List[SocialAccountResponse]


class TroubleshootingItemResponse(BaseModel):
    code: str
    title: str
    platforms: List[str]
    cause: str
    resolution: str


class SocialPublishRequest(BaseModel):
    project_id: str
    export_id: str
    platform: str = Field(..., description="Target platform: 'youtube', 'instagram', or 'facebook'")
    account_id: Optional[str] = None
    title: Optional[str] = None
    caption: Optional[str] = None
    tags: Optional[List[str]] = None
    privacy_status: str = Field(default="private", description="Privacy status: 'private', 'unlisted', or 'public'")
    is_test_mode: bool = Field(default=False, description="Run in simulated test/mock mode without calling external APIs")
    allow_reupload: bool = Field(
        default=False,
        description="Explicit user confirmation to proceed even if duplicate upload was detected.",
    )


class SocialPublishResponse(BaseModel):
    publication_id: str
    export_id: str
    project_id: str
    platform: str
    external_post_id: Optional[str] = None
    post_url: Optional[str] = None
    status: str
    error_message: Optional[str] = None
    published_at: str


class ManualFallbackDataRequest(BaseModel):
    project_id: str
    export_id: str
    platform: str
    custom_title: Optional[str] = None
    custom_caption: Optional[str] = None


class ManualFallbackDataResponse(BaseModel):
    export_id: str
    project_id: str
    platform: str
    download_url: str
    title: str
    caption: str
    hashtags: List[str]
    hashtags_text: str
    manual_upload_url: str
    upload_guidance: List[str]


class SocialPublicationRecordResponse(BaseModel):
    id: str
    export_id: str
    project_id: str
    platform: str
    external_post_id: Optional[str] = None
    post_url: Optional[str] = None
    title: Optional[str] = None
    caption: Optional[str] = None
    status: str
    error_message: Optional[str] = None
    published_at: str
    sha256: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


# =============================================================================
# Duplicate Detection Schemas
# =============================================================================

DuplicateMatchType = Literal["exact_file_match", "similar_content"]


class DuplicateMatchItem(BaseModel):
    publication_id: str
    export_id: str
    platform: str
    account_id: Optional[str] = None
    account_name: Optional[str] = None
    published_at: Optional[str] = None
    status: str
    title: Optional[str] = None
    remote_id: Optional[str] = None
    post_url: Optional[str] = None
    match_type: DuplicateMatchType
    match_reason: str


class DuplicateCheckResponse(BaseModel):
    has_duplicates: bool
    export_id: str
    file_sha256: Optional[str] = None
    matches: List[DuplicateMatchItem] = Field(default_factory=list)
    exact_matches: List[DuplicateMatchItem] = Field(default_factory=list)
    similar_matches: List[DuplicateMatchItem] = Field(default_factory=list)


# =============================================================================
# Stage 8B: Platform Configuration Center Schemas
# =============================================================================

class PlatformCredentialSaveRequest(BaseModel):
    client_id: str = Field(..., min_length=1, max_length=255, description="Client ID or App ID")
    client_secret: Optional[str] = Field(None, max_length=500, description="Replacement secret (empty keeps existing)")
    is_enabled: Optional[bool] = Field(None, description="Platform enabled status")


class PlatformToggleRequest(BaseModel):
    is_enabled: bool = Field(..., description="Enable or disable platform integration")


class PlatformConfigSummary(BaseModel):
    platform: str
    name: str
    client_id: Optional[str] = None
    has_secret: bool
    is_enabled: bool
    config_source: str  # "database" | "imported_env" | "environment" | "none"
    last_validated_at: Optional[str] = None
    validation_status: str = "not_validated"  # "valid" | "invalid" | "not_validated"
    validation_error: Optional[str] = None
    dependent_accounts_count: int = 0
    redirect_uri: str = ""
    required_scopes: List[str] = Field(default_factory=list)
    updated_at: Optional[str] = None


class ConfigurationCenterStatusResponse(BaseModel):
    social_publishing_enabled: bool
    encryption_key_status: str  # "valid" | "missing" | "invalid"
    encryption_key_present: bool
    encryption_key_valid: bool
    platforms: List[PlatformConfigSummary]
    has_env_credentials: bool
    env_platforms_available: List[str] = Field(default_factory=list)
    callback_url_match: bool = True
    overall_status: str = "ready"  # "ready" | "partially_configured" | "missing_credentials" | "disabled" | "blocked"
    required_actions: List[str] = Field(default_factory=list)


class EnvImportRequest(BaseModel):
    overwrite: bool = Field(False, description="Whether to overwrite existing database credentials on conflict")


class EnvImportConflictItem(BaseModel):
    platform: str
    existing_source: str
    env_client_id: str


class EnvImportResultResponse(BaseModel):
    imported_platforms: List[str] = Field(default_factory=list)
    conflicts: List[EnvImportConflictItem] = Field(default_factory=list)
    skipped_platforms: List[str] = Field(default_factory=list)
    message: str


class PlatformValidationResponse(BaseModel):
    platform: str
    status: str  # "valid" | "invalid"
    message: str
    checks: Dict[str, bool] = Field(default_factory=dict)
    last_validated_at: str


class PlatformRemovalImpactResponse(BaseModel):
    platform: str
    affected_accounts_count: int
    warning_message: str
    can_remove: bool = True


class SetupGuideStep(BaseModel):
    step_number: int
    title: str
    instructions: str
    target_field: Optional[str] = None
    copyable_value: Optional[str] = None


class SetupGuideSection(BaseModel):
    platform: str
    title: str
    portal_name: str
    portal_url: str
    steps: List[SetupGuideStep]
    redirect_uri: str
    scopes: List[str]
    common_errors: List[Dict[str, str]]

