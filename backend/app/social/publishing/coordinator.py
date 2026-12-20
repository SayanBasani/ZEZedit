"""Stage 6 Multi-Destination Publishing Coordinator & Execution Engine."""

import json
import logging
import random
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError, ValidationError
from app.db.connection import sqlite_session
from app.social.config import SocialSubsystemConfig, SocialSubsystemDisabledError
from app.social.crypto import SocialCredentialCipher
from app.social.duplicates import DuplicateDetector, get_or_compute_export_sha256
from app.social.history import SocialHistoryRepository
from app.social.metadata.service import SocialMetadataService
from app.social.oauth import SocialOAuthManager
from app.social.publishing.base import PublishContext, PublishExecutionResult, PublishingConnector
from app.social.publishing.errors import PublishingPlatformError
from app.social.publishing.facebook import FacebookPublishingConnector
from app.social.publishing.instagram import InstagramPublishingConnector
from app.social.publishing.repository import SocialPublishingRepository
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
from app.social.publishing.storage import ScopedMediaDeliveryManager, resolve_safe_export_file
from app.social.publishing.sync import PublishStatusSynchronizer
from app.social.publishing.youtube import YouTubePublishingConnector, validate_and_normalize_publish_at

logger = logging.getLogger("zezedit.social.publishing")


def compute_backoff_delay_seconds(
    attempt: int,
    retry_after_seconds: Optional[float] = None,
    *,
    base_seconds: float = 1.0,
    max_seconds: float = 30.0,
) -> float:
    """Compute bounded exponential backoff with jitter, respecting Retry-After when provided."""
    if retry_after_seconds is not None and retry_after_seconds > 0:
        return min(max_seconds, float(retry_after_seconds))
    exp = min(max_seconds, base_seconds * (2 ** max(0, attempt)))
    jitter = random.uniform(0.0, min(1.0, exp * 0.25))
    return round(min(max_seconds, exp + jitter), 3)
_UPLOAD_CONCURRENCY_SEMAPHORE = threading.BoundedSemaphore(2)


class MultiPublishCoordinator:
    """Orchestrates pre-publish revalidation, idempotent job creation, and isolated execution."""

    def __init__(
        self,
        settings: Settings,
        db_path: Path,
        *,
        http_client: Optional[httpx.Client] = None,
    ) -> None:
        self.settings = settings
        self.db_path = db_path
        self.config = SocialSubsystemConfig.from_settings(settings)
        self.cipher = SocialCredentialCipher(self.config)
        self.repo = SocialPublishingRepository(db_path)
        self.history = SocialHistoryRepository(db_path)
        self.metadata_service = SocialMetadataService(settings, db_path, http_client=http_client)
        self.oauth = SocialOAuthManager(self.config, db_path)
        self.media_delivery = ScopedMediaDeliveryManager(settings, self.config, db_path)
        self.duplicates = DuplicateDetector(db_path, settings.storage_root)
        self.synchronizer = PublishStatusSynchronizer(settings, db_path, http_client=http_client)
        self.http_client = http_client

    def _require_enabled(self) -> None:
        if not self.config.enabled:
            raise SocialSubsystemDisabledError()

    def _connector_for(self, platform: str) -> PublishingConnector:
        if platform == "youtube":
            return YouTubePublishingConnector(http_client=self.http_client)
        if platform == "instagram":
            return InstagramPublishingConnector(http_client=self.http_client)
        if platform == "facebook":
            return FacebookPublishingConnector(http_client=self.http_client)
        raise ValidationError(f"Unsupported publishing platform '{platform}'.")

    def submit_publish_request(
        self,
        req: MultiPublishSubmitRequest,
        *,
        owner_key: str = "default",
        run_async: bool = True,
    ) -> PublishRequestResponse:
        """Revalidate export, destinations, metadata, and review gate, then create parent/child jobs."""
        self._require_enabled()

        # Idempotent replay protection
        existing = self.repo.get_request_by_idempotency(
            owner_key=owner_key,
            idempotency_key=req.idempotency_key,
        )
        if existing:
            return existing

        if not req.confirmed_by_user:
            raise ValidationError("Explicit user confirmation is required before publishing.")

        # 1. Validate export ownership, completion, and safe local file
        with sqlite_session(self.db_path) as conn:
            exp = conn.execute(
                "SELECT * FROM exports WHERE id = ? AND project_id = ?",
                (req.export_id, req.project_id),
            ).fetchone()
        if not exp:
            raise NotFoundError(f"Export '{req.export_id}' does not belong to project '{req.project_id}'.")
        if exp["status"] != "completed":
            raise ValidationError("Only completed exports can be published.")

        video_file = resolve_safe_export_file(
            storage_root=self.settings.storage_root,
            output_path=exp["output_path"],
        )
        file_size_bytes = video_file.stat().st_size

        with sqlite_session(self.db_path) as conn:
            file_sha256 = get_or_compute_export_sha256(conn, req.export_id, self.settings.storage_root)

        # Duplicate detection check: reject if duplicate detected and allow_reupload is not True
        if not req.allow_reupload:
            dup_check = self.duplicates.check_duplicates(req.export_id, owner_key=owner_key)
            if dup_check.has_duplicates:
                raise ValidationError(
                    "Duplicate upload detected: This video or similar content has already been published. Confirm re-upload to proceed.",
                    details=dup_check.model_dump(),
                )

        # 2. Revalidate every selected account (never trust frontend eligibility flags!)
        deduped_ids = list(dict.fromkeys(req.selected_account_ids))
        account_rows: List[Any] = []
        with sqlite_session(self.db_path) as conn:
            for acc_id in deduped_ids:
                row = conn.execute(
                    "SELECT * FROM social_accounts WHERE id = ? AND owner_key = ?",
                    (acc_id, owner_key),
                ).fetchone()
                if not row:
                    raise ValidationError(f"Selected social account '{acc_id}' was not found or belongs to another user.")
                account_rows.append(row)

        # Validate decryption & expiry for each selected account
        for row in account_rows:
            fmt = self.cipher.inspect_format(row["access_token_enc"])
            if fmt != "enc_v2":
                raise ValidationError(
                    f"Account '{row['account_name']}' requires reconnection before publishing."
                )
            self.cipher.decrypt(row["access_token_enc"], account_id=row["id"], platform=row["platform"])

            exp_str = row["token_expires_at"]
            if exp_str:
                try:
                    exp_dt = datetime.fromisoformat(exp_str)
                    if exp_dt.tzinfo is None:
                        exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                    if datetime.now(timezone.utc) > exp_dt and not row["refresh_token_enc"]:
                        raise ValidationError(
                            f"Account '{row['account_name']}' ({row['platform']}) token has expired and cannot be refreshed. Reconnect it first."
                        )
                except ValueError:
                    pass

        # 3. Revalidate Stage 4 metadata & Stage 5 review gate for every target platform
        target_platforms = list(dict.fromkeys(r["platform"] for r in account_rows))
        contract = self.metadata_service.get_review_contract(
            req.export_id,
            req.project_id,
            platforms=target_platforms,  # type: ignore[arg-type]
            owner_key=owner_key,
        )
        drafts_by_plat = {
            d.platform: d
            for d in self.metadata_service.list_drafts(req.export_id, owner_key=owner_key)
        }
        contract_by_plat = {c.platform: c for c in contract.platforms}

        for plat in target_platforms:
            c = contract_by_plat.get(plat)
            if not c or not c.review_exists:
                raise ValidationError(f"Metadata draft and safety review are missing for '{plat}'.")
            if c.is_stale:
                raise ValidationError(
                    f"Safety review for '{plat}' is stale after recent edits or evidence changes. Re-run review first."
                )
            if c.has_blocking_issues:
                raise ValidationError(
                    f"Publishing is blocked for '{plat}': {'; '.join(c.blocking_reasons) or 'blocking policy/validation issue'}."
                )
            if c.needs_review_count > 0 and not (c.acknowledgement_valid or req.acknowledged_warnings):
                raise ValidationError(
                    f"'{plat}' has {c.needs_review_count} item(s) requiring human review acknowledgement before publishing."
                )

        # 4. Build snapshots & create parent + child jobs atomically
        metadata_versions: Dict[str, str] = {}
        review_versions: Dict[str, str] = {}
        child_specs: List[Dict[str, Any]] = []

        for row in account_rows:
            plat = row["platform"]
            draft = drafts_by_plat[plat]
            c = contract_by_plat[plat]
            metadata_versions[plat] = c.current_metadata_hash
            review_versions[plat] = draft.validation.review_cache_key
            privacy = (
                req.privacy_settings.get(row["id"])
                or req.privacy_settings.get(plat)
                or "private"
            )
            if plat == "youtube" and privacy not in ("private", "unlisted", "public"):
                raise ValidationError(f"Unsupported YouTube privacy status '{privacy}'. Must be private, unlisted, or public.")
            meta_snapshot = dict(draft.current)
            if req.publish_at:
                if plat != "youtube":
                    raise ValidationError("Native publishAt scheduling in Phase 2 is supported for YouTube only.")
                normalized_pa = validate_and_normalize_publish_at(req.publish_at)
                if normalized_pa:
                    if privacy != "private":
                        raise ValidationError(
                            "YouTube scheduled publishing (publishAt) requires privacy_status='private' during initial upload."
                        )
                    meta_snapshot["publish_at"] = normalized_pa
            child_specs.append(
                {
                    "account_id": row["id"],
                    "platform": plat,
                    "metadata_snapshot": meta_snapshot,
                    "review_snapshot": {
                        "status": draft.validation.status,
                        "metadata_hash": c.current_metadata_hash,
                        "review_cache_key": draft.validation.review_cache_key,
                        "acknowledged": bool(c.acknowledgement_valid or req.acknowledged_warnings),
                    },
                    "privacy_status": privacy,
                    "file_size_bytes": file_size_bytes,
                    "sha256": file_sha256,
                }
            )

        parent = self.repo.create_request_with_jobs(
            owner_key=owner_key,
            project_id=req.project_id,
            export_id=req.export_id,
            idempotency_key=req.idempotency_key,
            selected_account_ids=deduped_ids,
            metadata_versions=metadata_versions,
            review_versions=review_versions,
            privacy_settings=req.privacy_settings,
            child_specs=child_specs,
            allow_reupload=req.allow_reupload,
        )

        if run_async:
            t = threading.Thread(
                target=self.execute_request_jobs,
                args=(parent.id,),
                kwargs={"owner_key": owner_key},
                daemon=True,
            )
            t.start()

        return parent

    def execute_request_jobs(self, request_id: str, *, owner_key: str = "default") -> PublishRequestResponse:
        req_obj = self.repo.get_request(request_id=request_id, owner_key=owner_key)
        if not req_obj:
            raise NotFoundError(f"Publishing request '{request_id}' not found.")
        for job in req_obj.jobs:
            if job.status == "queued":
                self.execute_job(job.id, owner_key=owner_key)
        updated = self.repo.get_request(request_id=request_id, owner_key=owner_key)
        assert updated is not None
        return updated

    def execute_job(self, job_id: str, *, owner_key: str = "default") -> PublishJobResponse:
        """Atomically claim and execute one independent destination publishing job under bounded concurrency."""
        with _UPLOAD_CONCURRENCY_SEMAPHORE:
            return self._execute_job_inner(job_id, owner_key=owner_key)

    def _execute_job_inner(self, job_id: str, *, owner_key: str = "default") -> PublishJobResponse:
        worker_token = f"wrk_{uuid.uuid4().hex[:10]}"
        if not self.repo.claim_job(job_id=job_id, worker_token=worker_token):
            existing = self.repo.get_job(job_id=job_id, owner_key=owner_key)
            if not existing:
                raise NotFoundError(f"Publish job '{job_id}' not found.")
            return existing

        job = self.repo.get_job(job_id=job_id, owner_key=owner_key)
        assert job is not None
        connector = self._connector_for(job.platform)
        media_token_id: Optional[str] = None

        try:
            with sqlite_session(self.db_path) as conn:
                acc = conn.execute(
                    "SELECT * FROM social_accounts WHERE id = ? AND owner_key = ?",
                    (job.account_id, owner_key),
                ).fetchone()
                exp = conn.execute(
                    "SELECT * FROM exports WHERE id = ? AND project_id = ?",
                    (job.export_id, job.project_id),
                ).fetchone()
            if not acc or not exp:
                raise PublishingPlatformError(
                    category="account_ineligible",
                    code="ACCOUNT_OR_EXPORT_MISSING",
                    message="Social account or export record no longer exists.",
                    retry_strategy="permanent_failure",
                )

            video_file = resolve_safe_export_file(
                storage_root=self.settings.storage_root,
                output_path=exp["output_path"],
            )
            file_size = video_file.stat().st_size

            # Refresh token if expired and refresh_token exists
            access_token = self._get_fresh_access_token(acc)

            # Prepare temporary HTTPS URL for Instagram if needed
            media_url: Optional[str] = None
            if job.platform == "instagram":
                try:
                    media_token_id, media_url = self.media_delivery.issue_media_url(
                        owner_key=owner_key,
                        export_id=job.export_id,
                        job_id=job.id,
                    )
                except AppError as exc:
                    raise PublishingPlatformError(
                        category="platform_unavailable",
                        code=exc.code,
                        message=exc.message,
                        retry_strategy="manual_intervention_required",
                    ) from exc

            ctx = PublishContext(
                job_id=job.id,
                request_id=job.request_id,
                owner_key=owner_key,
                account_id=acc["id"],
                account_external_id=acc["account_id"] or "",
                account_type=acc["account_type"] if "account_type" in acc.keys() else None,
                scopes=json.loads(acc["scopes_json"] or "[]") if "scopes_json" in acc.keys() else [],
                access_token=access_token,
                video_file=video_file,
                file_size_bytes=file_size,
                metadata=job.metadata_snapshot,
                privacy_status=job.privacy_status,
                publish_at=job.metadata_snapshot.get("publish_at"),
                remote_session_id=job.remote_session_id,
                remote_media_id=job.remote_media_id,
                media_url=media_url,
                poll_interval_seconds=5.0 if self.http_client is None else 0.0,
                max_poll_attempts=24 if self.http_client is None else 12,
                max_poll_interval_seconds=20.0,
                poll_timeout_seconds=180.0 if self.http_client is None else None,
            )

            connector.validate_capabilities(ctx)
            connector.validate_metadata(ctx)

            def _on_progress(sent: int, total: int, pct: Optional[float], stage: str) -> None:
                self.repo.update_job_progress(
                    job_id=job.id,
                    status=stage if stage in ("uploading", "processing", "publishing") else "uploading",  # type: ignore[arg-type]
                    current_stage=stage,
                    upload_bytes_sent=sent,
                    upload_total_bytes=total,
                    upload_progress_pct=pct,
                )

            try:
                result = self._run_connector_pipeline_with_backoff(connector, ctx, _on_progress)
            except PublishingPlatformError as first_err:
                if first_err.retry_strategy == "refresh_token_and_retry" and acc["refresh_token_enc"]:
                    refreshed = self._force_refresh_token(acc)
                    ctx.access_token = refreshed
                    result = self._run_connector_pipeline_with_backoff(connector, ctx, _on_progress)
                else:
                    raise

            self._finalize_job_result(job, result)

        except PublishingPlatformError as exc:
            status: Any = "failed"
            if exc.category == "outcome_unknown" or exc.retry_strategy == "reconcile_remote_status_first":
                status = "outcome_unknown"
            elif exc.retry_strategy == "manual_intervention_required" or exc.category in (
                "authentication_required",
                "permission_denied",
                "account_ineligible",
                "quota_exceeded",
            ):
                status = "requires_user_action"

            next_retry_at: Optional[str] = None
            if exc.retry_strategy == "safe_automatic_retry" and not exc.quota_reset_required:
                delay_s = compute_backoff_delay_seconds(job.retry_count, exc.retry_after_seconds)
                next_retry_at = (datetime.now(timezone.utc) + timedelta(seconds=delay_s)).isoformat()
            elif exc.quota_reset_required:
                # Daily quota resets at midnight PT (~24h max); expose explicit wait guidance without auto-retrying
                next_retry_at = (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat()

            with sqlite_session(self.db_path) as conn:
                rev_snap = dict(job.review_snapshot or {})
                rev_snap["next_retry_at"] = next_retry_at
                rev_snap["retry_reason"] = exc.message
                rev_snap["quota_reset_required"] = bool(exc.quota_reset_required)
                if exc.api_operation:
                    rev_snap["api_operation"] = exc.api_operation
                conn.execute(
                    "UPDATE social_publish_jobs SET review_snapshot_json = ? WHERE id = ?",
                    (json.dumps(rev_snap), job.id),
                )

            self.repo.update_job_progress(
                job_id=job.id,
                status=status,
                current_stage=status,
                remote_session_id=exc.remote_session_id,
                remote_media_id=exc.remote_media_id,
                retry_strategy=exc.retry_strategy,
                error_category=exc.category,
                error_code=exc.code,
                error_message=exc.message,
                release_claim=True,
                mark_completed=(status != "outcome_unknown"),
            )
        except Exception as exc:
            logger.error("Unexpected publishing error for job=%s: %s", job.id, type(exc).__name__)
            self.repo.update_job_progress(
                job_id=job.id,
                status="failed",
                current_stage="failed",
                retry_strategy="manual_intervention_required",
                error_category="internal_error",
                error_code="UNEXPECTED_PUBLISHING_ERROR",
                error_message=f"Publishing failed unexpectedly ({type(exc).__name__}).",
                release_claim=True,
                mark_completed=True,
            )
        finally:
            if media_token_id:
                self.media_delivery.revoke_for_job(job.id)

        final_job = self.repo.get_job(job_id=job.id, owner_key=owner_key)
        assert final_job is not None
        return final_job

    def _run_connector_pipeline_with_backoff(
        self,
        connector: PublishingConnector,
        ctx: PublishContext,
        progress_cb,
        *,
        max_transient_retries: int = 2,
    ) -> PublishExecutionResult:
        """Execute connector pipeline with bounded exponential backoff for transient rate/network errors."""
        attempt = 0
        while True:
            try:
                return self._run_connector_pipeline(connector, ctx, progress_cb)
            except PublishingPlatformError as exc:
                if (
                    exc.category == "rate_limited"
                    and exc.retry_strategy == "safe_automatic_retry"
                    and not exc.quota_reset_required
                    and attempt < max_transient_retries
                ):
                    if exc.remote_session_id:
                        ctx.remote_session_id = exc.remote_session_id
                    if exc.remote_media_id:
                        ctx.remote_media_id = exc.remote_media_id
                    delay_s = compute_backoff_delay_seconds(
                        attempt,
                        exc.retry_after_seconds,
                        base_seconds=0.05 if self.http_client is not None else 1.0,
                        max_seconds=0.25 if self.http_client is not None else 30.0,
                    )
                    if delay_s > 0:
                        time.sleep(delay_s)
                    attempt += 1
                    continue
                raise

    def _run_connector_pipeline(
        self,
        connector: PublishingConnector,
        ctx: PublishContext,
        progress_cb,
    ) -> PublishExecutionResult:
        self.repo.update_job_progress(job_id=ctx.job_id, status="uploading", current_stage="initializing")
        session_id = connector.init_upload(ctx)
        self.repo.update_job_progress(job_id=ctx.job_id, remote_session_id=session_id)

        media_id = connector.execute_upload(ctx, session_id, progress_cb=progress_cb)
        self.repo.update_job_progress(
            job_id=ctx.job_id,
            status="processing",
            current_stage="processing",
            remote_media_id=media_id,
            upload_progress_pct=None,
        )

        return connector.complete_publication(ctx, session_id, media_id, progress_cb=progress_cb)

    def _finalize_job_result(self, job: PublishJobResponse, result: PublishExecutionResult) -> None:
        if result.status in ("published", "scheduled"):
            is_scheduled = result.status == "scheduled"
            target_status: Any = "scheduled" if is_scheduled else "published"
            now_iso = datetime.now(timezone.utc).isoformat()
            actual_vis = result.actual_privacy_status or job.privacy_status or "unknown"
            mismatch_err: Optional[str] = None
            if result.privacy_mismatch and result.actual_privacy_status:
                mismatch_err = (
                    f"Privacy mismatch: requested '{job.privacy_status}', "
                    f"but YouTube reported '{result.actual_privacy_status}'."
                )
            self.repo.update_job_progress(
                job_id=job.id,
                status=target_status,
                current_stage=target_status,
                upload_bytes_sent=job.upload_total_bytes,
                upload_progress_pct=100.0,
                remote_session_id=result.remote_session_id,
                remote_media_id=result.remote_media_id,
                remote_publication_id=result.remote_publication_id,
                published_url=result.published_url,
                release_claim=True,
                mark_completed=True,
            )
            self.repo.update_job_sync_status(
                job_id=job.id,
                remote_processing_status="processed",
                remote_publication_status=target_status,
                visibility_status=actual_vis,
                last_synced_at=now_iso,
                sync_error=mismatch_err,
            )
            self.history.record_publication(
                pub_id=f"pub_{uuid.uuid4().hex[:12]}",
                export_id=job.export_id,
                project_id=job.project_id,
                platform=job.platform,
                external_post_id=result.remote_publication_id,
                post_url=result.published_url,
                title=str(job.metadata_snapshot.get("title") or ""),
                caption=str(job.metadata_snapshot.get("caption") or job.metadata_snapshot.get("description") or ""),
                status=target_status,
                error_message=mismatch_err,
                published_at=result.publish_at or now_iso,
                sha256=job.sha256,
                metadata={
                    "account_id": job.account_id,
                    "job_id": job.id,
                    "request_id": job.request_id,
                    "requested_privacy": job.privacy_status,
                    "actual_privacy": actual_vis,
                    "privacy_mismatch": bool(result.privacy_mismatch),
                    "publish_at": result.publish_at,
                },
            )
        else:
            self.repo.update_job_progress(
                job_id=job.id,
                status="outcome_unknown",
                current_stage="reconciliation_required",
                remote_session_id=result.remote_session_id,
                remote_media_id=result.remote_media_id,
                retry_strategy="reconcile_remote_status_first",
                error_category="outcome_unknown",
                error_code="REMOTE_PROCESSING_UNCERTAIN",
                error_message="Upload completed, but final remote processing status could not be confirmed yet.",
                release_claim=True,
            )

    def _get_fresh_access_token(self, acc_row) -> str:
        exp_str = acc_row["token_expires_at"]
        if exp_str:
            try:
                exp_dt = datetime.fromisoformat(exp_str)
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                if datetime.now(timezone.utc) > exp_dt and acc_row["refresh_token_enc"]:
                    return self._force_refresh_token(acc_row)
            except ValueError:
                pass
        return self.cipher.decrypt(
            acc_row["access_token_enc"],
            account_id=acc_row["id"],
            platform=acc_row["platform"],
        )

    def _force_refresh_token(self, acc_row) -> str:
        if not acc_row["refresh_token_enc"]:
            raise PublishingPlatformError(
                category="authentication_required",
                code="REFRESH_TOKEN_MISSING",
                message="Access token expired and no refresh token is stored. Please reconnect this account.",
                retry_strategy="manual_intervention_required",
            )
        try:
            self.oauth.validate_and_refresh_account(
                acc_row["id"],
                owner_key=acc_row["owner_key"],
                http_client=self.http_client,
                force=True,
            )
        except AppError as exc:
            if exc.code == "TOKEN_REFRESH_TEMPORARY_ERROR":
                raise PublishingPlatformError(
                    category="platform_unavailable",
                    code=exc.code,
                    message=exc.message,
                    retry_strategy="safe_automatic_retry",
                ) from exc
            raise PublishingPlatformError(
                category="authentication_required",
                code=exc.code,
                message=exc.message,
                retry_strategy="manual_intervention_required",
            ) from exc
        except Exception as exc:
            raise PublishingPlatformError(
                category="authentication_required",
                code="TOKEN_REFRESH_FAILED",
                message="Failed to refresh OAuth token; please reconnect this account.",
                retry_strategy="manual_intervention_required",
            ) from exc

        with sqlite_session(self.db_path) as conn:
            fresh_row = conn.execute(
                "SELECT access_token_enc FROM social_accounts WHERE id = ?",
                (acc_row["id"],),
            ).fetchone()
        if not fresh_row:
            raise PublishingPlatformError(
                category="account_ineligible",
                code="ACCOUNT_MISSING_AFTER_REFRESH",
                message="Social account no longer exists.",
                retry_strategy="permanent_failure",
            )
        return self.cipher.decrypt(
            fresh_row["access_token_enc"],
            account_id=acc_row["id"],
            platform=acc_row["platform"],
        )

    def retry_job(self, job_id: str, *, owner_key: str = "default", run_async: bool = False) -> PublishJobResponse:
        self._require_enabled()
        job = self.repo.get_job(job_id=job_id, owner_key=owner_key)
        if not job:
            raise NotFoundError(f"Publish job '{job_id}' not found.")

        eligibility = self.repo.evaluate_retry_eligibility(
            job_id=job.id,
            status=job.status,
            retry_strategy=job.retry_strategy,
            error_category=job.error_category,
            error_code=job.error_code,
            error_message=job.error_message,
            is_job=True,
        )
        if not eligibility.eligible:
            raise ValidationError(f"Job '{job_id}' cannot be retried: {eligibility.reason} Action: {eligibility.recommended_action}")

        # Check remote status if remote_media_id exists to prevent duplicate upload
        if job.remote_media_id:
            try:
                sync_res = self.synchronizer.sync_job(job.id, owner_key=owner_key)
                if sync_res.job.status == "published":
                    raise ValidationError(f"Job '{job_id}' is already published on {job.platform}. Retry blocked to prevent duplicate upload.")
            except ValidationError:
                raise
            except Exception as e:
                logger.warning("Pre-retry status sync warning for job %s: %s", job_id, e)

        if not self.repo.reset_job_for_retry(job_id=job_id, owner_key=owner_key):
            raise ValidationError(f"Job '{job_id}' in status '{job.status}' cannot be retried.")
        if run_async:
            t = threading.Thread(target=self.execute_job, args=(job_id,), kwargs={"owner_key": owner_key}, daemon=True)
            t.start()
            refreshed = self.repo.get_job(job_id=job_id, owner_key=owner_key)
            assert refreshed is not None
            return refreshed
        return self.execute_job(job_id, owner_key=owner_key)

    def get_publishing_history(
        self,
        *,
        project_id: Optional[str] = None,
        export_id: Optional[str] = None,
        platform: Optional[str] = None,
        status: Optional[str] = None,
        account_id: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
        owner_key: str = "default",
    ) -> PublishingHistoryListResponse:
        self._require_enabled()
        return self.repo.list_publishing_history(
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

    def get_job_detail(self, job_id: str, *, owner_key: str = "default") -> PublishingJobDetailResponse:
        self._require_enabled()
        detail = self.repo.get_job_detail(job_id=job_id, owner_key=owner_key)
        if not detail:
            raise NotFoundError(f"Publication item '{job_id}' not found.")
        return detail

    def get_job_retry_eligibility(self, job_id: str, *, owner_key: str = "default") -> RetryEligibilityResponse:
        self._require_enabled()
        job = self.repo.get_job(job_id=job_id, owner_key=owner_key)
        if not job:
            pub = None
            if owner_key == "default":
                with sqlite_session(self.db_path) as conn:
                    pub = conn.execute("SELECT * FROM social_publications WHERE id = ?", (job_id,)).fetchone()
            if not pub:
                raise NotFoundError(f"Publication item '{job_id}' not found.")
            return self.repo.evaluate_retry_eligibility(
                job_id=pub["id"],
                status=pub["status"],
                is_job=False,
            )

        return self.repo.evaluate_retry_eligibility(
            job_id=job.id,
            status=job.status,
            retry_strategy=job.retry_strategy,
            error_category=job.error_category,
            error_code=job.error_code,
            error_message=job.error_message,
            is_job=True,
        )

    def reconcile_job(self, job_id: str, *, owner_key: str = "default") -> PublishJobResponse:
        self._require_enabled()
        job = self.repo.get_job(job_id=job_id, owner_key=owner_key)
        if not job:
            raise NotFoundError(f"Publish job '{job_id}' not found.")
        if job.status != "outcome_unknown":
            return job
        with sqlite_session(self.db_path) as conn:
            acc = conn.execute(
                "SELECT * FROM social_accounts WHERE id = ? AND owner_key = ?",
                (job.account_id, owner_key),
            ).fetchone()
        if not acc:
            raise NotFoundError("Associated social account no longer exists.")

        token = self._get_fresh_access_token(acc)
        connector = self._connector_for(job.platform)
        ctx = PublishContext(
            job_id=job.id,
            request_id=job.request_id,
            owner_key=owner_key,
            account_id=acc["id"],
            account_external_id=acc["account_id"] or "",
            account_type=acc["account_type"] if "account_type" in acc.keys() else None,
            scopes=[],
            access_token=token,
            video_file=Path("."),
            file_size_bytes=job.upload_total_bytes,
            metadata=job.metadata_snapshot,
            privacy_status=job.privacy_status,
            publish_at=job.metadata_snapshot.get("publish_at"),
            remote_session_id=job.remote_session_id,
            remote_media_id=job.remote_media_id,
        )
        res = connector.reconcile_status(ctx)
        if res and res.status in ("published", "scheduled"):
            self._finalize_job_result(job, res)
        else:
            self.repo.update_job_progress(
                job_id=job.id,
                status="requires_user_action",
                current_stage="requires_user_action",
                retry_strategy="manual_intervention_required",
                error_category="outcome_unknown",
                error_code="RECONCILE_UNCONFIRMED",
                error_message="Remote publication status could not be confirmed automatically. Check your account before retrying.",
                release_claim=True,
                mark_completed=True,
            )
        updated = self.repo.get_job(job_id=job.id, owner_key=owner_key)
        assert updated is not None
        return updated

    def sync_job(self, job_id: str, *, owner_key: str = "default") -> JobSyncResponse:
        self._require_enabled()
        return self.synchronizer.sync_job(job_id, owner_key=owner_key)

    def sync_request(self, request_id: str, *, owner_key: str = "default") -> RequestSyncResponse:
        self._require_enabled()
        return self.synchronizer.sync_request(request_id, owner_key=owner_key)

    def cancel_job(self, job_id: str, *, owner_key: str = "default") -> PublishJobResponse:
        self._require_enabled()
        job = self.repo.get_job(job_id=job_id, owner_key=owner_key)
        if not job:
            raise NotFoundError(f"Publish job '{job_id}' not found.")
        if not self.repo.cancel_queued_job(job_id=job_id, owner_key=owner_key):
            raise ValidationError(
                f"Job '{job_id}' in stage '{job.status}' cannot be safely cancelled because transfer may already be in progress."
            )
        updated = self.repo.get_job(job_id=job_id, owner_key=owner_key)
        assert updated is not None
        return updated

    def confirm_manual_upload(self, req: ManualPublishConfirmRequest, *, owner_key: str = "default") -> Dict[str, Any]:
        self._require_enabled()
        with sqlite_session(self.db_path) as conn:
            exp = conn.execute(
                "SELECT id, title FROM exports WHERE id = ? AND project_id = ?",
                (req.export_id, req.project_id),
            ).fetchone()
        if not exp:
            raise NotFoundError(f"Export '{req.export_id}' not found in project '{req.project_id}'.")
        file_sha256 = get_or_compute_export_sha256(conn, req.export_id, self.settings.storage_root)
        pub_id = f"pub_{uuid.uuid4().hex[:12]}"
        now_iso = datetime.now(timezone.utc).isoformat()
        self.history.record_publication(
            pub_id=pub_id,
            export_id=req.export_id,
            project_id=req.project_id,
            platform=req.platform,
            external_post_id=None,
            post_url=None,
            title=exp["title"],
            caption=req.notes or "User-confirmed manual upload",
            status="manual_confirmed",
            error_message=None,
            published_at=now_iso,
            sha256=file_sha256,
            metadata={"manual_confirmed": True, "account_id": req.account_id, "owner_key": owner_key},
        )
        return {
            "publication_id": pub_id,
            "status": "manual_confirmed",
            "published_at": now_iso,
        }
