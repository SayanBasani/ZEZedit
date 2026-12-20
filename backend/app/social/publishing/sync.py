"""Real-Time Publishing Status Synchronization Engine and Progress Monitoring."""

import logging
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Set

import httpx

from app.core.config import Settings
from app.core.errors import NotFoundError, ValidationError
from app.db.connection import sqlite_session
from app.social.config import SocialSubsystemConfig
from app.social.crypto import SocialCredentialCipher
from app.social.oauth import SocialOAuthManager
from app.social.publishing.base import PublishContext, PublishingConnector, StatusSyncResult
from app.social.publishing.facebook import FacebookPublishingConnector
from app.social.publishing.instagram import InstagramPublishingConnector
from app.social.publishing.repository import SocialPublishingRepository
from app.social.publishing.schemas import (
    JobSyncResponse,
    PublishJobResponse,
    PublishRequestResponse,
    RequestSyncResponse,
)
from app.social.publishing.youtube import YouTubePublishingConnector

logger = logging.getLogger("zezedit.social.publishing.sync")

# In-flight synchronization deduplication guard
_ACTIVE_JOB_SYNCS: Set[str] = set()
_ACTIVE_SYNCS_LOCK = threading.Lock()


class PublishStatusSynchronizer:
    """Coordinates on-demand and periodic 4D status synchronization across platforms."""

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
        self.oauth = SocialOAuthManager(self.config, db_path)
        self.http_client = http_client

    def _connector_for(self, platform: str) -> PublishingConnector:
        if platform == "youtube":
            return YouTubePublishingConnector(http_client=self.http_client)
        if platform == "instagram":
            return InstagramPublishingConnector(http_client=self.http_client)
        if platform == "facebook":
            return FacebookPublishingConnector(http_client=self.http_client)
        raise ValidationError(f"Unsupported publishing platform '{platform}'.")

    def _get_fresh_access_token(self, account_row) -> str:
        """Resolve fresh decrypted token, performing OAuth refresh if expired."""
        keys = account_row.keys() if hasattr(account_row, "keys") else []
        exp_str = account_row["token_expires_at"] if "token_expires_at" in keys else None
        ref_enc = account_row["refresh_token_enc"] if "refresh_token_enc" in keys else None
        if exp_str and ref_enc:
            try:
                exp_dt = datetime.fromisoformat(exp_str)
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                if datetime.now(timezone.utc) > exp_dt:
                    try:
                        self.oauth.validate_and_refresh_account(
                            account_row["id"],
                            owner_key=account_row["owner_key"] if "owner_key" in keys else "default",
                            http_client=self.http_client,
                        )
                        with sqlite_session(self.db_path) as conn:
                            fresh_row = conn.execute(
                                "SELECT access_token_enc FROM social_accounts WHERE id = ?",
                                (account_row["id"],),
                            ).fetchone()
                        if fresh_row and fresh_row["access_token_enc"]:
                            return self.cipher.decrypt(
                                fresh_row["access_token_enc"],
                                account_id=account_row["id"],
                                platform=account_row["platform"],
                            )
                    except Exception as exc:
                        logger.warning("Token refresh attempt failed during sync: %s", exc)
            except ValueError:
                pass

        enc = account_row["access_token_enc"] if "access_token_enc" in keys else None
        if not enc:
            raise ValidationError("Social account has no access token.")
        try:
            return self.cipher.decrypt(
                enc,
                account_id=account_row["id"],
                platform=account_row["platform"],
            )
        except Exception as exc:
            raise ValidationError(f"Failed to decrypt social access token: {exc}") from exc

    def sync_job(self, job_id: str, *, owner_key: str = "default") -> JobSyncResponse:
        """Query platform API and synchronize the 4-dimensional status of a single job."""
        job = self.repo.get_job(job_id=job_id, owner_key=owner_key)
        if not job:
            raise NotFoundError(f"Publish job '{job_id}' not found.")

        # Guard against concurrent duplicate syncs for the same job
        with _ACTIVE_SYNCS_LOCK:
            if job_id in _ACTIVE_JOB_SYNCS:
                return JobSyncResponse(
                    job=job,
                    synced=False,
                    message="Synchronization is already running for this job.",
                )
            _ACTIVE_JOB_SYNCS.add(job_id)

        try:
            now_iso = datetime.now(timezone.utc).isoformat()

            # If job has no remote session or media ID yet (e.g. queued or validating),
            # remote status is not_submitted
            if not job.remote_session_id and not job.remote_media_id:
                self.repo.update_job_sync_status(
                    job_id=job.id,
                    remote_processing_status="not_submitted",
                    remote_publication_status="not_published",
                    visibility_status=job.privacy_status or "unknown",
                    last_synced_at=now_iso,
                    sync_error=None,
                )
                refreshed = self.repo.get_job(job_id=job.id, owner_key=owner_key)
                assert refreshed is not None
                return JobSyncResponse(
                    job=refreshed,
                    synced=True,
                    message="Job has not been submitted to remote platform yet.",
                )

            # Retrieve account and fresh token
            with sqlite_session(self.db_path) as conn:
                acc = conn.execute(
                    "SELECT * FROM social_accounts WHERE id = ? AND owner_key = ?",
                    (job.account_id, owner_key),
                ).fetchone()

            if not acc:
                err_msg = f"Connected account '{job.account_id}' was removed."
                self.repo.update_job_sync_status(
                    job_id=job.id,
                    remote_processing_status="unknown",
                    remote_publication_status="unknown",
                    visibility_status="unknown",
                    last_synced_at=now_iso,
                    sync_error=err_msg,
                )
                refreshed = self.repo.get_job(job_id=job.id, owner_key=owner_key)
                assert refreshed is not None
                return JobSyncResponse(job=refreshed, synced=False, message=err_msg)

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
                remote_session_id=job.remote_session_id,
                remote_media_id=job.remote_media_id,
            )

            sync_res: StatusSyncResult = connector.get_remote_status(ctx)

            if (
                job.platform == "youtube"
                and not sync_res.sync_error
                and sync_res.visibility_status in ("private", "unlisted", "public")
                and job.privacy_status
                and sync_res.visibility_status != job.privacy_status
            ):
                sync_res.sync_error = (
                    f"Privacy mismatch: requested '{job.privacy_status}', "
                    f"but YouTube reported '{sync_res.visibility_status}'."
                )
                sync_res.requires_reconciliation = True

            # Persist 4D status dimensions
            self.repo.update_job_sync_status(
                job_id=job.id,
                remote_processing_status=sync_res.remote_processing_status,
                remote_publication_status=sync_res.remote_publication_status,
                visibility_status=sync_res.visibility_status,
                last_synced_at=now_iso,
                sync_error=sync_res.sync_error,
                published_url=sync_res.published_url,
                remote_media_id=sync_res.remote_media_id,
                remote_publication_id=sync_res.remote_publication_id,
            )

            # Lifecycle transitions based on remote ground truth
            if sync_res.remote_publication_status in ("published", "scheduled"):
                target_job_status = "scheduled" if sync_res.remote_publication_status == "scheduled" else "published"
                if job.status in ("processing", "publishing", "outcome_unknown", "uploading", "scheduled") and job.status != target_job_status:
                    self.repo.update_job_progress(
                        job_id=job.id,
                        status=target_job_status,  # type: ignore[arg-type]
                        current_stage=target_job_status,
                        published_url=sync_res.published_url,
                        release_claim=True,
                        mark_completed=True,
                    )
                # Keep matching social_publications record updated
                with sqlite_session(self.db_path) as conn:
                    conn.execute(
                        """
                        UPDATE social_publications
                        SET remote_processing_status = ?,
                            remote_publication_status = ?,
                            visibility_status = ?,
                            last_synced_at = ?,
                            sync_error = ?
                        WHERE export_id = ? AND platform = ?
                        """,
                        (
                            sync_res.remote_processing_status,
                            sync_res.remote_publication_status,
                            sync_res.visibility_status,
                            now_iso,
                            sync_res.sync_error,
                            job.export_id,
                            job.platform,
                        ),
                    )

            elif sync_res.remote_processing_status == "processing_failed" or sync_res.remote_publication_status == "rejected":
                if job.status in ("processing", "publishing", "outcome_unknown"):
                    self.repo.update_job_progress(
                        job_id=job.id,
                        status="failed",
                        current_stage="failed",
                        error_category="processing_failed",
                        error_code=f"{job.platform.upper()}_REMOTE_REJECTED",
                        error_message=sync_res.sync_error or "Remote platform rejected or failed video processing.",
                        release_claim=True,
                        mark_completed=True,
                    )

            refreshed = self.repo.get_job(job_id=job.id, owner_key=owner_key)
            assert refreshed is not None
            return JobSyncResponse(
                job=refreshed,
                synced=sync_res.sync_error is None,
                message=sync_res.sync_error or f"Successfully synced status with {job.platform.title()}.",
            )
        finally:
            with _ACTIVE_SYNCS_LOCK:
                _ACTIVE_JOB_SYNCS.discard(job_id)

    def sync_request(self, request_id: str, *, owner_key: str = "default") -> RequestSyncResponse:
        """Synchronize all non-terminal child jobs in a publish request."""
        req = self.repo.get_request(request_id=request_id, owner_key=owner_key)
        if not req:
            raise NotFoundError(f"Publish request '{request_id}' not found.")

        synced_count = 0
        failed_count = 0
        for job in req.jobs:
            try:
                res = self.sync_job(job.id, owner_key=owner_key)
                if res.synced:
                    synced_count += 1
                else:
                    failed_count += 1
            except Exception as exc:
                logger.warning("Error syncing job %s: %s", job.id, exc)
                failed_count += 1

        refreshed_req = self.repo.get_request(request_id=request_id, owner_key=owner_key)
        assert refreshed_req is not None
        return RequestSyncResponse(
            request=refreshed_req,
            synced_count=synced_count,
            failed_count=failed_count,
            message=f"Synced {synced_count} destinations ({failed_count} errors or pending).",
        )
