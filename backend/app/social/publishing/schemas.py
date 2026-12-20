"""Pydantic schemas for Stage 6 multi-destination social publishing."""

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

from app.social.publishing.base import (
    RemoteProcessingStatus,
    RemotePublicationStatus,
    VisibilityStatus,
)
from app.social.publishing.errors import ErrorCategory, RetryStrategy

PublishJobStatus = Literal[
    "queued",
    "validating",
    "uploading",
    "processing",
    "publishing",
    "scheduled",
    "published",
    "failed",
    "cancelled",
    "requires_user_action",
    "outcome_unknown",
]


class MultiPublishSubmitRequest(BaseModel):
    project_id: str = Field(..., min_length=1)
    export_id: str = Field(..., min_length=1)
    selected_account_ids: List[str] = Field(..., min_length=1)
    idempotency_key: str = Field(..., min_length=8, max_length=128)
    confirmed_by_user: bool = Field(
        ...,
        description="Must be explicitly true after the user reviews destinations, metadata, and safety review.",
    )
    privacy_settings: Dict[str, str] = Field(
        default_factory=dict,
        description="Optional per-account or per-platform privacy (public, unlisted, private).",
    )
    acknowledged_warnings: bool = False
    is_test_upload: bool = False
    allow_reupload: bool = Field(
        default=False,
        description="Explicit user confirmation to proceed even if duplicate upload was detected.",
    )
    publish_at: Optional[str] = Field(
        default=None,
        description="Optional ISO-8601 timezone-aware timestamp for native YouTube scheduled publishing (requires private initial upload).",
    )


class PublishJobResponse(BaseModel):
    id: str
    request_id: str
    account_id: str
    account_name: Optional[str] = None
    user_label: Optional[str] = None
    platform: str
    project_id: str
    export_id: str
    privacy_status: str
    status: PublishJobStatus
    current_stage: str
    upload_bytes_sent: int = 0
    upload_total_bytes: int = 0
    upload_progress_pct: Optional[float] = None
    remote_session_id: Optional[str] = None
    remote_media_id: Optional[str] = None
    remote_publication_id: Optional[str] = None
    published_url: Optional[str] = None
    retry_count: int = 0
    retry_strategy: Optional[RetryStrategy] = None
    error_category: Optional[ErrorCategory] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    metadata_snapshot: Dict[str, Any] = Field(default_factory=dict)
    review_snapshot: Dict[str, Any] = Field(default_factory=dict)
    can_retry: bool = False
    can_cancel: bool = False
    can_reconcile: bool = False
    manual_fallback_recommended: bool = False
    sha256: Optional[str] = None
    remote_processing_status: RemoteProcessingStatus = "not_submitted"
    remote_publication_status: RemotePublicationStatus = "not_published"
    visibility_status: VisibilityStatus = "unknown"
    last_synced_at: Optional[str] = None
    sync_error: Optional[str] = None
    publish_at: Optional[str] = None
    next_retry_at: Optional[str] = None
    retry_reason: Optional[str] = None
    quota_reset_required: bool = False
    requires_reconciliation: bool = False
    api_operation: Optional[str] = None
    observed_remote_privacy: Optional[str] = None
    created_at: str
    updated_at: str
    completed_at: Optional[str] = None


class PublishRequestResponse(BaseModel):
    id: str
    project_id: str
    export_id: str
    idempotency_key: str
    selected_account_ids: List[str]
    overall_status: PublishJobStatus
    confirmed_by_user: bool
    confirmed_at: str
    allow_reupload: bool = False
    created_at: str
    updated_at: str
    completed_at: Optional[str] = None
    jobs: List[PublishJobResponse] = Field(default_factory=list)


class ManualPublishConfirmRequest(BaseModel):
    project_id: str = Field(..., min_length=1)
    export_id: str = Field(..., min_length=1)
    platform: Literal["youtube", "instagram", "facebook"]
    account_id: Optional[str] = None
    notes: Optional[str] = Field(None, max_length=300)


class JobSyncResponse(BaseModel):
    job: PublishJobResponse
    synced: bool
    message: str


class RequestSyncResponse(BaseModel):
    request: PublishRequestResponse
    synced_count: int
    failed_count: int
    message: str


# =============================================================================
# Stage 8 Part C Phase 2: Publishing History, Management & Detail Schemas
# =============================================================================


class PublishingHistoryItemResponse(BaseModel):
    id: str
    request_id: Optional[str] = None
    export_id: str
    project_id: str
    export_title: Optional[str] = None
    export_filename: Optional[str] = None
    export_duration_seconds: Optional[float] = None
    export_file_size_bytes: Optional[int] = None
    export_created_at: Optional[str] = None
    platform: str
    account_id: Optional[str] = None
    account_name: Optional[str] = None
    user_label: Optional[str] = None
    privacy_status: str = "unknown"
    status: str
    current_stage: str = "completed"
    upload_bytes_sent: int = 0
    upload_total_bytes: int = 0
    upload_progress_pct: Optional[float] = None
    remote_session_id: Optional[str] = None
    remote_media_id: Optional[str] = None
    remote_publication_id: Optional[str] = None
    published_url: Optional[str] = None
    remote_processing_status: RemoteProcessingStatus = "not_submitted"
    remote_publication_status: RemotePublicationStatus = "not_published"
    visibility_status: VisibilityStatus = "unknown"
    last_synced_at: Optional[str] = None
    sync_error: Optional[str] = None
    retry_count: int = 0
    retry_strategy: Optional[str] = None
    can_retry: bool = False
    can_reconcile: bool = False
    can_cancel: bool = False
    error_category: Optional[str] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    is_intentional_reupload: bool = False
    published_at: Optional[str] = None
    created_at: str
    updated_at: str
    completed_at: Optional[str] = None


class PublishingHistoryListResponse(BaseModel):
    items: List[PublishingHistoryItemResponse]
    total_count: int
    limit: int
    offset: int


class RetryEligibilityResponse(BaseModel):
    job_id: str
    eligible: bool
    status: str
    retry_strategy: Optional[str] = None
    reason: str
    recommended_action: str


class AuditLifecycleEvent(BaseModel):
    stage: str
    status: str
    timestamp: str
    message: str


class PublishingJobDetailResponse(BaseModel):
    job: PublishingHistoryItemResponse
    export: Dict[str, Any] = Field(default_factory=dict)
    account: Optional[Dict[str, Any]] = None
    request: Optional[Dict[str, Any]] = None
    previous_attempts: List[PublishingHistoryItemResponse] = Field(default_factory=list)
    retry_eligibility: RetryEligibilityResponse
    audit_lifecycle: List[AuditLifecycleEvent] = Field(default_factory=list)


