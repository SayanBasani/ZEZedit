"""Common connector interface and error-classification helpers for official platform APIs."""

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional

import httpx

from app.social.publishing.errors import PublishingPlatformError

ProgressCallback = Callable[[int, int, Optional[float], str], None]

RemoteProcessingStatus = Literal[
    "not_submitted",
    "processing",
    "processed",
    "processing_failed",
    "unknown",
    "not_applicable",
]

RemotePublicationStatus = Literal[
    "not_published",
    "scheduled",
    "published",
    "rejected",
    "deleted",
    "unknown",
]

VisibilityStatus = Literal[
    "private",
    "unlisted",
    "public",
    "restricted",
    "unknown",
]


@dataclass
class StatusSyncResult:
    """Normalized multi-dimensional status snapshot from a remote platform check."""

    remote_processing_status: str  # RemoteProcessingStatus
    remote_publication_status: str  # RemotePublicationStatus
    visibility_status: str  # VisibilityStatus
    remote_session_id: Optional[str] = None
    remote_media_id: Optional[str] = None
    remote_publication_id: Optional[str] = None
    published_url: Optional[str] = None
    sync_error: Optional[str] = None
    requires_reconciliation: bool = False
    details: Optional[Dict[str, Any]] = None


@dataclass
class PublishContext:
    """Validated execution context passed to a platform connector for one child job."""

    job_id: str
    request_id: str
    owner_key: str
    account_id: str
    account_external_id: str
    account_type: Optional[str]
    scopes: List[str]
    access_token: str
    video_file: Path
    file_size_bytes: int
    metadata: Dict[str, Any]
    privacy_status: str
    publish_at: Optional[str] = None
    remote_session_id: Optional[str] = None
    remote_media_id: Optional[str] = None
    media_url: Optional[str] = None
    chunk_size_bytes: int = 4 * 1024 * 1024
    poll_interval_seconds: float = 0.0  # 0 in tests; coordinator sets production backoff
    max_poll_attempts: int = 12
    max_poll_interval_seconds: float = 20.0
    poll_timeout_seconds: Optional[float] = None
    cancel_check: Optional[Callable[[], bool]] = None


@dataclass
class PublishExecutionResult:
    """Normalized outcome returned by any platform connector."""

    status: str  # "published" | "outcome_unknown"
    remote_session_id: Optional[str] = None
    remote_media_id: Optional[str] = None
    remote_publication_id: Optional[str] = None
    published_url: Optional[str] = None
    processing_state: Optional[str] = None
    actual_privacy_status: Optional[str] = None
    privacy_mismatch: bool = False
    publish_at: Optional[str] = None


def _extract_error_detail(body_text: str) -> str:
    """Extract a safe, human-readable error detail message from platform JSON responses."""
    if not body_text:
        return ""
    try:
        data = json.loads(body_text)
        if isinstance(data, dict):
            # Google YouTube API format: {"error": {"message": "...", "errors": [...]}}
            if "error" in data:
                err = data["error"]
                if isinstance(err, dict):
                    msg = err.get("message")
                    if msg:
                        return str(msg).strip()
                    errors = err.get("errors")
                    if isinstance(errors, list) and errors and isinstance(errors[0], dict):
                        return str(errors[0].get("message") or "").strip()
                elif isinstance(err, str):
                    return err.strip()
            # Meta Graph API format: {"error": {"message": "...", "type": "...", "code": 123}}
            if "message" in data:
                return str(data["message"]).strip()
    except Exception:
        pass
    return ""


def _extract_meta_error_code(body_text: str) -> Optional[int]:
    try:
        data = json.loads(body_text or "{}")
        if isinstance(data, dict) and isinstance(data.get("error"), dict):
            code = data["error"].get("code")
            if isinstance(code, int):
                return code
            if isinstance(code, str) and code.isdigit():
                return int(code)
    except Exception:
        pass
    return None


def _parse_retry_after(headers: Optional[Any]) -> Optional[float]:
    if not headers:
        return None
    val = headers.get("Retry-After") or headers.get("retry-after")
    if not val:
        return None
    try:
        secs = float(str(val).strip())
        return max(0.0, secs)
    except ValueError:
        return None


def classify_http_failure(
    *,
    platform: str,
    status_code: int,
    body_text: str,
    during_final_commit: bool = False,
    remote_session_id: Optional[str] = None,
    remote_media_id: Optional[str] = None,
    headers: Optional[Any] = None,
    api_operation: Optional[str] = None,
) -> PublishingPlatformError:
    """Map HTTP status & safe body snippets into structured, secret-free error categories."""
    low = (body_text or "").lower()
    detail = _extract_error_detail(body_text)
    retry_after = _parse_retry_after(headers)
    meta_code = _extract_meta_error_code(body_text) if platform in ("facebook", "instagram") else None

    if meta_code == 190:
        msg = f"{platform.title()} OAuth token is expired or revoked (Meta code 190): {detail}" if detail else f"{platform.title()} OAuth token is expired or revoked. Reconnect your account."
        return PublishingPlatformError(
            category="authentication_required",
            code=f"{platform.upper()}_AUTH_EXPIRED",
            message=msg,
            retry_strategy="refresh_token_and_retry",
            platform_error_code="190",
            remote_session_id=remote_session_id,
            remote_media_id=remote_media_id,
            api_operation=api_operation,
        )
    if meta_code in (10, 200, 299):
        msg = f"{platform.title()} denied permission (Meta code {meta_code}): {detail}" if detail else f"{platform.title()} denied permission (Meta code {meta_code}). Verify Page role, App Review, and granted scopes."
        return PublishingPlatformError(
            category="permission_denied",
            code=f"{platform.upper()}_PERMISSION_DENIED",
            message=msg,
            retry_strategy="manual_intervention_required",
            platform_error_code=str(meta_code),
            remote_session_id=remote_session_id,
            remote_media_id=remote_media_id,
            api_operation=api_operation,
        )
    if meta_code in (4, 17, 32, 341, 613):
        msg = f"{platform.title()} rate limit reached (Meta code {meta_code}): {detail}" if detail else f"{platform.title()} rate limit reached (Meta code {meta_code}). Retry after cooldown."
        return PublishingPlatformError(
            category="rate_limited",
            code=f"{platform.upper()}_RATE_LIMITED",
            message=msg,
            retry_strategy="safe_automatic_retry",
            platform_error_code=str(meta_code),
            remote_session_id=remote_session_id,
            remote_media_id=remote_media_id,
            retry_after_seconds=retry_after,
            api_operation=api_operation,
        )
    if meta_code == 368:
        msg = f"{platform.title()} temporarily blocked this action (Meta code 368): {detail}" if detail else f"{platform.title()} temporarily blocked this action (Meta code 368)."
        return PublishingPlatformError(
            category="publication_rejected",
            code=f"{platform.upper()}_POLICY_BLOCKED",
            message=msg,
            retry_strategy="manual_intervention_required",
            platform_error_code="368",
            remote_session_id=remote_session_id,
            remote_media_id=remote_media_id,
            api_operation=api_operation,
        )
    if meta_code in (6000, 6001, 1363030):
        if during_final_commit:
            return PublishingPlatformError(
                category="outcome_unknown",
                code=f"{platform.upper()}_COMMIT_UNCERTAIN",
                message=f"{platform.title()} returned Meta error {meta_code} during final publication: {detail}".strip(),
                retry_strategy="reconcile_remote_status_first",
                platform_error_code=str(meta_code),
                remote_session_id=remote_session_id,
                remote_media_id=remote_media_id,
                api_operation=api_operation,
            )
        msg = f"{platform.title()} video upload error (Meta code {meta_code}): {detail}" if detail else f"{platform.title()} video upload error (Meta code {meta_code})."
        return PublishingPlatformError(
            category="upload_interrupted",
            code=f"{platform.upper()}_UPLOAD_ERROR",
            message=msg,
            retry_strategy="safe_automatic_retry",
            platform_error_code=str(meta_code),
            remote_session_id=remote_session_id,
            remote_media_id=remote_media_id,
            api_operation=api_operation,
        )
    if status_code == 401:
        msg = f"{platform.title()} rejected the access token (HTTP 401): {detail}" if detail else f"{platform.title()} rejected the access token (HTTP 401). Reconnect or refresh the account."
        return PublishingPlatformError(
            category="authentication_required",
            code=f"{platform.upper()}_AUTH_EXPIRED",
            message=msg,
            retry_strategy="refresh_token_and_retry",
            platform_error_code="401",
            remote_session_id=remote_session_id,
            remote_media_id=remote_media_id,
            api_operation=api_operation,
        )
    if status_code == 403:
        if any(k in low for k in ("quotaexceeded", "dailylimitexceeded", "quota")):
            msg = f"{platform.title()} daily API quota exceeded: {detail}" if detail else f"{platform.title()} daily API quota exceeded. Wait for quota reset or use Manual Upload Fallback."
            return PublishingPlatformError(
                category="quota_exceeded",
                code=f"{platform.upper()}_QUOTA_EXCEEDED",
                message=msg,
                retry_strategy="manual_intervention_required",
                platform_error_code="403_quota",
                api_operation=api_operation,
                quota_reset_required=True,
            )
        if any(k in low for k in ("ratelimitexceeded", "userratelimitexceeded")):
            msg = f"{platform.title()} rate limit exceeded (HTTP 403): {detail}" if detail else f"{platform.title()} rate limit exceeded. Retry after cooldown."
            return PublishingPlatformError(
                category="rate_limited",
                code=f"{platform.upper()}_RATE_LIMITED",
                message=msg,
                retry_strategy="safe_automatic_retry",
                platform_error_code="403_rate_limit",
                remote_session_id=remote_session_id,
                remote_media_id=remote_media_id,
                retry_after_seconds=retry_after,
                api_operation=api_operation,
            )
        msg = f"{platform.title()} denied permission (HTTP 403): {detail}" if detail else f"{platform.title()} denied permission (HTTP 403). Verify account scopes and publishing role."
        return PublishingPlatformError(
            category="permission_denied",
            code=f"{platform.upper()}_PERMISSION_DENIED",
            message=msg,
            retry_strategy="manual_intervention_required",
            platform_error_code="403",
            api_operation=api_operation,
        )
    if status_code == 429:
        msg = f"{platform.title()} rate limit reached (HTTP 429): {detail}" if detail else f"{platform.title()} rate limit reached (HTTP 429). Retry after a short cooldown."
        return PublishingPlatformError(
            category="rate_limited",
            code=f"{platform.upper()}_RATE_LIMITED",
            message=msg,
            retry_strategy="safe_automatic_retry",
            platform_error_code="429",
            remote_session_id=remote_session_id,
            remote_media_id=remote_media_id,
            retry_after_seconds=retry_after,
            api_operation=api_operation,
        )
    if status_code == 400:
        cat = "invalid_media" if ("video" in low or "codec" in low or "media" in low) else "invalid_metadata"
        msg = f"{platform.title()} rejected the request (HTTP 400): {detail}" if detail else f"{platform.title()} rejected the request (HTTP 400). Check metadata and video specs."
        return PublishingPlatformError(
            category=cat,
            code=f"{platform.upper()}_BAD_REQUEST",
            message=msg,
            retry_strategy="permanent_failure",
            platform_error_code="400",
        )
    if status_code >= 500:
        if during_final_commit:
            return PublishingPlatformError(
                category="outcome_unknown",
                code=f"{platform.upper()}_COMMIT_UNCERTAIN",
                message=(
                    f"{platform.title()} returned HTTP {status_code} during final publication. "
                    "Reconcile remote status before retrying to avoid duplicate posts."
                ),
                retry_strategy="reconcile_remote_status_first",
                platform_error_code=str(status_code),
                remote_session_id=remote_session_id,
                remote_media_id=remote_media_id,
            )
        msg = f"{platform.title()} API is temporarily unavailable (HTTP {status_code}): {detail}" if detail else f"{platform.title()} API is temporarily unavailable (HTTP {status_code})."
        return PublishingPlatformError(
            category="platform_unavailable",
            code=f"{platform.upper()}_SERVER_ERROR",
            message=msg,
            retry_strategy="safe_automatic_retry",
            platform_error_code=str(status_code),
            remote_session_id=remote_session_id,
            remote_media_id=remote_media_id,
        )
    msg = f"{platform.title()} returned unexpected HTTP {status_code}: {detail}" if detail else f"{platform.title()} returned unexpected HTTP {status_code}."
    return PublishingPlatformError(
        category="publication_rejected",
        code=f"{platform.upper()}_HTTP_{status_code}",
        message=msg,
        retry_strategy="manual_intervention_required",
        platform_error_code=str(status_code),
    )


class PublishingConnector(ABC):
    """Abstract interface implemented by YouTube, Instagram, and Facebook connectors."""

    platform_id: str

    def __init__(self, http_client: Optional[httpx.Client] = None) -> None:
        self.http_client = http_client

    def _client(self) -> httpx.Client:
        return self.http_client if self.http_client is not None else httpx.Client(timeout=60.0)

    def _close_if_owned(self, client: httpx.Client) -> None:
        if self.http_client is None:
            client.close()

    @abstractmethod
    def validate_capabilities(self, ctx: PublishContext) -> None:
        """Validate platform-specific account type, external ID, and required scopes."""

    @abstractmethod
    def validate_metadata(self, ctx: PublishContext) -> None:
        """Validate platform-specific metadata fields before upload."""

    @abstractmethod
    def init_upload(self, ctx: PublishContext) -> str:
        """Initialize remote upload session or container; return remote_session_id."""

    @abstractmethod
    def execute_upload(
        self,
        ctx: PublishContext,
        session_id: str,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> str:
        """Stream video bytes or attach source; return remote_media_id."""

    @abstractmethod
    def complete_publication(
        self,
        ctx: PublishContext,
        session_id: str,
        media_id: str,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> PublishExecutionResult:
        """Poll processing and finalize publication, returning confirmed URL."""

    @abstractmethod
    def reconcile_status(self, ctx: PublishContext) -> Optional[PublishExecutionResult]:
        """Query the remote platform when outcome_unknown to prevent duplicate uploads."""

    @abstractmethod
    def get_remote_status(self, ctx: PublishContext) -> StatusSyncResult:
        """Query platform API for real-time 4D status (processing, publication, visibility)."""
