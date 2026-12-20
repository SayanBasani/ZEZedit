"""Structured error classification and retry taxonomy for Stage 6 social publishing."""

from typing import Literal, Optional

ErrorCategory = Literal[
    "authentication_required",
    "permission_denied",
    "account_ineligible",
    "invalid_metadata",
    "invalid_media",
    "quota_exceeded",
    "rate_limited",
    "network_error",
    "platform_unavailable",
    "upload_interrupted",
    "processing_failed",
    "publication_rejected",
    "outcome_unknown",
    "internal_error",
]

RetryStrategy = Literal[
    "safe_automatic_retry",
    "refresh_token_and_retry",
    "resume_upload",
    "reconcile_remote_status_first",
    "manual_intervention_required",
    "permanent_failure",
]


class PublishingPlatformError(Exception):
    """Structured, secret-free error raised by platform publishing adapters."""

    def __init__(
        self,
        *,
        category: ErrorCategory,
        code: str,
        message: str,
        retry_strategy: RetryStrategy,
        platform_error_code: Optional[str] = None,
        remote_session_id: Optional[str] = None,
        remote_media_id: Optional[str] = None,
        retry_after_seconds: Optional[float] = None,
        api_operation: Optional[str] = None,
        quota_reset_required: bool = False,
    ) -> None:
        super().__init__(message)
        self.category = category
        self.code = code
        self.message = message
        self.retry_strategy = retry_strategy
        self.platform_error_code = platform_error_code
        self.remote_session_id = remote_session_id
        self.remote_media_id = remote_media_id
        self.retry_after_seconds = retry_after_seconds
        self.api_operation = api_operation
        self.quota_reset_required = quota_reset_required
