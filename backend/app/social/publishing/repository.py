"""SQLite persistence repository for parent publishing requests and child destination jobs."""

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.db.connection import sqlite_session
from app.social.publishing.schemas import (
    AuditLifecycleEvent,
    PublishJobResponse,
    PublishJobStatus,
    PublishRequestResponse,
    PublishingHistoryItemResponse,
    PublishingHistoryListResponse,
    PublishingJobDetailResponse,
    RetryEligibilityResponse,
)

TERMINAL_STATUSES = {"published", "scheduled", "failed", "cancelled", "requires_user_action", "outcome_unknown"}


def derive_parent_status(jobs: List[PublishJobResponse]) -> PublishJobStatus:
    """Derive parent request status from independent child jobs without overwriting successes."""
    if not jobs:
        return "queued"
    statuses = [j.status for j in jobs]
    active = {"queued", "validating", "uploading", "processing", "publishing"}
    if any(s in active for s in statuses):
        for s in ("uploading", "processing", "publishing", "validating", "queued"):
            if s in statuses:
                return s  # type: ignore[return-value]
    if all(s == "published" for s in statuses):
        return "published"
    if all(s in ("published", "scheduled") for s in statuses):
        return "scheduled"
    if all(s == "cancelled" for s in statuses):
        return "cancelled"
    if "outcome_unknown" in statuses:
        return "outcome_unknown"
    if "requires_user_action" in statuses:
        return "requires_user_action"
    if any(s in ("published", "scheduled") for s in statuses) and any(s in ("failed", "cancelled") for s in statuses):
        # Partial success: surface requires_user_action so user sees partial failures without losing published child
        return "requires_user_action"
    return "failed"


class SocialPublishingRepository:
    """Manages atomic persistence, claiming, and recovery for Stage 6 publishing jobs."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def get_request_by_idempotency(
        self,
        *,
        owner_key: str,
        idempotency_key: str,
    ) -> Optional[PublishRequestResponse]:
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM social_publish_requests WHERE owner_key = ? AND idempotency_key = ?",
                (owner_key, idempotency_key),
            ).fetchone()
            if not row:
                return None
            return self._build_request_response(conn, row)

    def get_request(
        self,
        *,
        request_id: str,
        owner_key: str,
    ) -> Optional[PublishRequestResponse]:
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM social_publish_requests WHERE id = ? AND owner_key = ?",
                (request_id, owner_key),
            ).fetchone()
            if not row:
                return None
            return self._build_request_response(conn, row)

    def list_requests_for_export(
        self,
        *,
        owner_key: str,
        export_id: str,
        limit: int = 20,
    ) -> List[PublishRequestResponse]:
        with sqlite_session(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT * FROM social_publish_requests
                WHERE owner_key = ? AND export_id = ?
                ORDER BY created_at DESC LIMIT ?
                """,
                (owner_key, export_id, limit),
            ).fetchall()
            return [self._build_request_response(conn, r) for r in rows]

    def create_request_with_jobs(
        self,
        *,
        owner_key: str,
        project_id: str,
        export_id: str,
        idempotency_key: str,
        selected_account_ids: List[str],
        metadata_versions: Dict[str, str],
        review_versions: Dict[str, str],
        privacy_settings: Dict[str, str],
        child_specs: List[Dict[str, Any]],
        allow_reupload: bool = False,
    ) -> PublishRequestResponse:
        """Atomically create parent request and 1 child job per destination inside one transaction."""
        now_iso = datetime.now(timezone.utc).isoformat()
        req_id = f"spreq_{uuid.uuid4().hex[:12]}"
        with sqlite_session(self.db_path) as conn:
            existing = conn.execute(
                "SELECT * FROM social_publish_requests WHERE owner_key = ? AND idempotency_key = ?",
                (owner_key, idempotency_key),
            ).fetchone()
            if existing:
                return self._build_request_response(conn, existing)

            conn.execute(
                """
                INSERT INTO social_publish_requests (
                    id, owner_key, project_id, export_id, idempotency_key,
                    selected_account_ids_json, metadata_versions_json, review_versions_json,
                    privacy_settings_json, confirmed_by_user, confirmed_at,
                    allow_reupload, overall_status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, 'queued', ?, ?)
                """,
                (
                    req_id,
                    owner_key,
                    project_id,
                    export_id,
                    idempotency_key,
                    json.dumps(selected_account_ids),
                    json.dumps(metadata_versions),
                    json.dumps(review_versions),
                    json.dumps(privacy_settings),
                    now_iso,
                    1 if allow_reupload else 0,
                    now_iso,
                    now_iso,
                ),
            )

            for spec in child_specs:
                job_id = f"spjob_{uuid.uuid4().hex[:12]}"
                conn.execute(
                    """
                    INSERT INTO social_publish_jobs (
                        id, request_id, owner_key, account_id, platform,
                        project_id, export_id, metadata_snapshot_json, review_snapshot_json,
                        privacy_status, status, current_stage,
                        upload_bytes_sent, upload_total_bytes, upload_progress_pct,
                        sha256, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', 'queued', 0, ?, 0.0, ?, ?, ?)
                    """,
                    (
                        job_id,
                        req_id,
                        owner_key,
                        spec["account_id"],
                        spec["platform"],
                        project_id,
                        export_id,
                        json.dumps(spec["metadata_snapshot"]),
                        json.dumps(spec["review_snapshot"]),
                        spec["privacy_status"],
                        spec["file_size_bytes"],
                        spec.get("sha256"),
                        now_iso,
                        now_iso,
                    ),
                )

            row = conn.execute("SELECT * FROM social_publish_requests WHERE id = ?", (req_id,)).fetchone()
            assert row is not None
            return self._build_request_response(conn, row)

    def get_job(self, *, job_id: str, owner_key: str) -> Optional[PublishJobResponse]:
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT j.*, a.account_name, a.user_label
                FROM social_publish_jobs j
                LEFT JOIN social_accounts a ON a.id = j.account_id
                WHERE j.id = ? AND j.owner_key = ?
                """,
                (job_id, owner_key),
            ).fetchone()
            return self._row_to_job(row) if row else None

    def claim_job(self, *, job_id: str, worker_token: str) -> bool:
        """Atomically claim a queued/retrying job so duplicate workers never run it twice."""
        now_iso = datetime.now(timezone.utc).isoformat()
        with sqlite_session(self.db_path) as conn:
            cur = conn.execute(
                """
                UPDATE social_publish_jobs
                SET worker_claim_token = ?, claimed_at = ?, status = 'validating',
                    current_stage = 'validating', updated_at = ?
                WHERE id = ?
                  AND status IN ('queued')
                  AND (worker_claim_token IS NULL OR worker_claim_token = '')
                """,
                (worker_token, now_iso, now_iso, job_id),
            )
            return cur.rowcount == 1

    def update_job_progress(
        self,
        *,
        job_id: str,
        status: Optional[PublishJobStatus] = None,
        current_stage: Optional[str] = None,
        upload_bytes_sent: Optional[int] = None,
        upload_total_bytes: Optional[int] = None,
        upload_progress_pct: Optional[float] = None,
        remote_session_id: Optional[str] = None,
        remote_media_id: Optional[str] = None,
        remote_publication_id: Optional[str] = None,
        published_url: Optional[str] = None,
        retry_strategy: Optional[str] = None,
        error_category: Optional[str] = None,
        error_code: Optional[str] = None,
        error_message: Optional[str] = None,
        release_claim: bool = False,
        increment_retry: bool = False,
        mark_completed: bool = False,
    ) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        sets = ["updated_at = ?"]
        params: List[Any] = [now_iso]

        def _add(col: str, val: Any):
            if val is not None:
                sets.append(f"{col} = ?")
                params.append(val)

        _add("status", status)
        _add("current_stage", current_stage)
        _add("upload_bytes_sent", upload_bytes_sent)
        _add("upload_total_bytes", upload_total_bytes)
        if upload_progress_pct is not None or current_stage in ("processing", "publishing"):
            sets.append("upload_progress_pct = ?")
            params.append(upload_progress_pct)
        _add("remote_session_id", remote_session_id)
        _add("remote_media_id", remote_media_id)
        _add("remote_publication_id", remote_publication_id)
        _add("published_url", published_url)
        if retry_strategy is not None:
            sets.append("retry_strategy = ?")
            params.append(retry_strategy)
        if error_category is not None:
            sets.append("error_category = ?")
            params.append(error_category)
        if error_code is not None:
            sets.append("error_code = ?")
            params.append(error_code)
        if error_message is not None:
            sets.append("error_message = ?")
            params.append(error_message)
        if release_claim:
            sets.append("worker_claim_token = NULL")
        if increment_retry:
            sets.append("retry_count = retry_count + 1")
        if mark_completed:
            sets.append("completed_at = ?")
            params.append(now_iso)

        params.append(job_id)
        with sqlite_session(self.db_path) as conn:
            conn.execute(f"UPDATE social_publish_jobs SET {', '.join(sets)} WHERE id = ?", tuple(params))
            row = conn.execute("SELECT request_id FROM social_publish_jobs WHERE id = ?", (job_id,)).fetchone()
            if row:
                self._refresh_parent_status(conn, row["request_id"], now_iso)

    def reset_job_for_retry(self, *, job_id: str, owner_key: str) -> bool:
        now_iso = datetime.now(timezone.utc).isoformat()
        with sqlite_session(self.db_path) as conn:
            cur = conn.execute(
                """
                UPDATE social_publish_jobs
                SET status = 'queued', current_stage = 'queued',
                    worker_claim_token = NULL, error_category = NULL,
                    error_code = NULL, error_message = NULL,
                    retry_count = retry_count + 1, updated_at = ?
                WHERE id = ? AND owner_key = ?
                  AND status IN ('failed', 'requires_user_action', 'cancelled')
                """,
                (now_iso, job_id, owner_key),
            )
            if cur.rowcount == 1:
                row = conn.execute("SELECT request_id FROM social_publish_jobs WHERE id = ?", (job_id,)).fetchone()
                if row:
                    self._refresh_parent_status(conn, row["request_id"], now_iso)
                return True
            return False

    def cancel_queued_job(self, *, job_id: str, owner_key: str) -> bool:
        now_iso = datetime.now(timezone.utc).isoformat()
        with sqlite_session(self.db_path) as conn:
            cur = conn.execute(
                """
                UPDATE social_publish_jobs
                SET status = 'cancelled', current_stage = 'cancelled',
                    worker_claim_token = NULL, completed_at = ?, updated_at = ?
                WHERE id = ? AND owner_key = ?
                  AND status IN ('queued', 'validating')
                """,
                (now_iso, now_iso, job_id, owner_key),
            )
            if cur.rowcount == 1:
                row = conn.execute("SELECT request_id FROM social_publish_jobs WHERE id = ?", (job_id,)).fetchone()
                if row:
                    self._refresh_parent_status(conn, row["request_id"], now_iso)
                return True
            return False

    def recover_interrupted_jobs(self) -> int:
        """On startup, safely transition in-flight jobs without blind duplicate uploads."""
        now_iso = datetime.now(timezone.utc).isoformat()
        recovered = 0
        with sqlite_session(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT id, request_id, remote_session_id, remote_media_id
                FROM social_publish_jobs
                WHERE status IN ('validating', 'uploading', 'processing', 'publishing')
                """
            ).fetchall()
            for r in rows:
                has_remote = bool(r["remote_session_id"] or r["remote_media_id"])
                if has_remote:
                    conn.execute(
                        """
                        UPDATE social_publish_jobs
                        SET status = 'outcome_unknown', current_stage = 'reconciliation_required',
                            retry_strategy = 'reconcile_remote_status_first',
                            error_category = 'outcome_unknown',
                            error_code = 'WORKER_RESTART_INTERRUPTED',
                            error_message = 'Application restarted during upload/publishing. Reconcile remote status before retrying.',
                            worker_claim_token = NULL, updated_at = ?
                        WHERE id = ?
                        """,
                        (now_iso, r["id"]),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE social_publish_jobs
                        SET status = 'queued', current_stage = 'queued',
                            worker_claim_token = NULL, updated_at = ?
                        WHERE id = ?
                        """,
                        (now_iso, r["id"]),
                    )
                self._refresh_parent_status(conn, r["request_id"], now_iso)
                recovered += 1
        return recovered

    def update_job_sync_status(
        self,
        *,
        job_id: str,
        remote_processing_status: str,
        remote_publication_status: str,
        visibility_status: str,
        last_synced_at: str,
        sync_error: Optional[str] = None,
        published_url: Optional[str] = None,
        remote_media_id: Optional[str] = None,
        remote_publication_id: Optional[str] = None,
    ) -> None:
        """Atomically persist multi-dimensional status sync results for a job."""
        sets = [
            "remote_processing_status = ?",
            "remote_publication_status = ?",
            "visibility_status = ?",
            "last_synced_at = ?",
            "sync_error = ?",
            "updated_at = ?",
        ]
        params: List[Any] = [
            remote_processing_status,
            remote_publication_status,
            visibility_status,
            last_synced_at,
            sync_error,
            last_synced_at,
        ]
        if published_url:
            sets.append("published_url = ?")
            params.append(published_url)
        if remote_media_id:
            sets.append("remote_media_id = ?")
            params.append(remote_media_id)
        if remote_publication_id:
            sets.append("remote_publication_id = ?")
            params.append(remote_publication_id)

        params.append(job_id)
        with sqlite_session(self.db_path) as conn:
            conn.execute(f"UPDATE social_publish_jobs SET {', '.join(sets)} WHERE id = ?", tuple(params))
            row = conn.execute("SELECT request_id FROM social_publish_jobs WHERE id = ?", (job_id,)).fetchone()
            if row:
                self._refresh_parent_status(conn, row["request_id"], last_synced_at)

    def _refresh_parent_status(self, conn, request_id: str, now_iso: str) -> None:
        job_rows = conn.execute(
            """
            SELECT j.*, a.account_name, a.user_label
            FROM social_publish_jobs j
            LEFT JOIN social_accounts a ON a.id = j.account_id
            WHERE j.request_id = ?
            """,
            (request_id,),
        ).fetchall()
        jobs = [self._row_to_job(r) for r in job_rows]
        overall = derive_parent_status(jobs)
        completed_at = now_iso if overall in TERMINAL_STATUSES else None
        conn.execute(
            "UPDATE social_publish_requests SET overall_status = ?, updated_at = ?, completed_at = COALESCE(?, completed_at) WHERE id = ?",
            (overall, now_iso, completed_at, request_id),
        )

    def _build_request_response(self, conn, row) -> PublishRequestResponse:
        job_rows = conn.execute(
            """
            SELECT j.*, a.account_name, a.user_label
            FROM social_publish_jobs j
            LEFT JOIN social_accounts a ON a.id = j.account_id
            WHERE j.request_id = ?
            ORDER BY j.created_at ASC
            """,
            (row["id"],),
        ).fetchall()
        jobs = [self._row_to_job(jr) for jr in job_rows]
        return PublishRequestResponse(
            id=row["id"],
            project_id=row["project_id"],
            export_id=row["export_id"],
            idempotency_key=row["idempotency_key"],
            selected_account_ids=json.loads(row["selected_account_ids_json"] or "[]"),
            overall_status=row["overall_status"],
            confirmed_by_user=bool(row["confirmed_by_user"]),
            confirmed_at=row["confirmed_at"],
            allow_reupload=bool(row["allow_reupload"]) if "allow_reupload" in row.keys() else False,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            completed_at=row["completed_at"],
            jobs=jobs,
        )

    @staticmethod
    def _row_to_job(row) -> PublishJobResponse:
        status = row["status"]
        retry_strat = row["retry_strategy"]
        can_retry = status in ("failed", "requires_user_action", "cancelled") and retry_strat != "permanent_failure"
        can_cancel = status in ("queued", "validating")
        can_reconcile = status == "outcome_unknown"
        manual_fb = status in ("failed", "requires_user_action", "outcome_unknown")
        keys = row.keys() if hasattr(row, "keys") else []
        rem_proc = row["remote_processing_status"] if "remote_processing_status" in keys and row["remote_processing_status"] else ("processed" if status == "published" else "not_submitted")
        rem_pub = row["remote_publication_status"] if "remote_publication_status" in keys and row["remote_publication_status"] else ("published" if status == "published" else "not_published")
        vis_stat = row["visibility_status"] if "visibility_status" in keys and row["visibility_status"] else (row["privacy_status"] or "unknown")
        last_sync = row["last_synced_at"] if "last_synced_at" in keys else None
        s_err = row["sync_error"] if "sync_error" in keys else None
        meta_snap = json.loads(row["metadata_snapshot_json"] or "{}")
        rev_snap = json.loads(row["review_snapshot_json"] or "{}")
        req_reconcile = bool(s_err and "Privacy mismatch" in str(s_err))
        obs_remote_priv = vis_stat if (req_reconcile and vis_stat != "unknown") else None
        return PublishJobResponse(
            id=row["id"],
            request_id=row["request_id"],
            account_id=row["account_id"],
            account_name=row["account_name"] if "account_name" in keys else None,
            user_label=row["user_label"] if "user_label" in keys else None,
            platform=row["platform"],
            project_id=row["project_id"],
            export_id=row["export_id"],
            privacy_status=row["privacy_status"],
            status=status,
            current_stage=row["current_stage"],
            upload_bytes_sent=row["upload_bytes_sent"] or 0,
            upload_total_bytes=row["upload_total_bytes"] or 0,
            upload_progress_pct=row["upload_progress_pct"],
            remote_session_id=row["remote_session_id"],
            remote_media_id=row["remote_media_id"],
            remote_publication_id=row["remote_publication_id"],
            published_url=row["published_url"],
            retry_count=row["retry_count"] or 0,
            retry_strategy=retry_strat,
            error_category=row["error_category"],
            error_code=row["error_code"],
            error_message=row["error_message"],
            metadata_snapshot=meta_snap,
            review_snapshot=rev_snap,
            can_retry=can_retry,
            can_cancel=can_cancel,
            can_reconcile=can_reconcile,
            manual_fallback_recommended=manual_fb,
            sha256=row["sha256"] if "sha256" in keys else None,
            remote_processing_status=rem_proc,
            remote_publication_status=rem_pub,
            visibility_status=vis_stat,
            last_synced_at=last_sync,
            sync_error=s_err,
            publish_at=meta_snap.get("publish_at"),
            next_retry_at=rev_snap.get("next_retry_at"),
            retry_reason=rev_snap.get("retry_reason"),
            quota_reset_required=bool(rev_snap.get("quota_reset_required", False)),
            requires_reconciliation=req_reconcile,
            api_operation=rev_snap.get("api_operation"),
            observed_remote_privacy=obs_remote_priv,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            completed_at=row["completed_at"],
        )

    @staticmethod
    def evaluate_retry_eligibility(
        *,
        job_id: str,
        status: str,
        retry_strategy: Optional[str] = None,
        error_category: Optional[str] = None,
        error_code: Optional[str] = None,
        error_message: Optional[str] = None,
        is_job: bool = True,
    ) -> RetryEligibilityResponse:
        """Strictly evaluate whether a publishing item can be safely retried."""
        if not is_job:
            return RetryEligibilityResponse(
                job_id=job_id,
                eligible=False,
                status=status,
                retry_strategy=retry_strategy,
                reason="Legacy publication record cannot be retried via destination job workflow.",
                recommended_action="Submit a new publish request for this export if needed.",
            )

        if status == "published":
            return RetryEligibilityResponse(
                job_id=job_id,
                eligible=False,
                status=status,
                retry_strategy=retry_strategy,
                reason="Video has already been published successfully. Duplicate uploads are prohibited.",
                recommended_action="View your published video online or enable intentional re-upload in a new request.",
            )

        if status in ("uploading", "processing", "publishing", "validating", "queued"):
            return RetryEligibilityResponse(
                job_id=job_id,
                eligible=False,
                status=status,
                retry_strategy=retry_strategy,
                reason=f"Publishing is currently active in stage '{status}'. Concurrent retry is prohibited.",
                recommended_action="Wait for the active publishing process to complete or sync status.",
            )

        if status == "outcome_unknown":
            return RetryEligibilityResponse(
                job_id=job_id,
                eligible=False,
                status=status,
                retry_strategy=retry_strategy or "reconcile_remote_status_first",
                reason="Remote outcome is unconfirmed. Reconcile remote status first to avoid duplicate uploads.",
                recommended_action="Click 'Sync Status' to verify whether the platform received the video before retrying.",
            )

        if retry_strategy == "permanent_failure" or error_category == "policy_violation" or error_code in ("ACCOUNT_INELIGIBLE", "PERMISSION_DENIED"):
            return RetryEligibilityResponse(
                job_id=job_id,
                eligible=False,
                status=status,
                retry_strategy=retry_strategy,
                reason=error_message or "Job encountered a permanent error (authorization revoked, channel ineligible, or policy violation).",
                recommended_action="Fix the underlying account permission or policy issue before publishing again.",
            )

        if status in ("failed", "cancelled", "requires_user_action"):
            return RetryEligibilityResponse(
                job_id=job_id,
                eligible=True,
                status=status,
                retry_strategy=retry_strategy,
                reason="Job previously failed or was cancelled and is safe to retry without creating duplicates.",
                recommended_action="Click 'Retry' to re-run publishing for this destination.",
            )

        return RetryEligibilityResponse(
            job_id=job_id,
            eligible=False,
            status=status,
            retry_strategy=retry_strategy,
            reason=f"Status '{status}' is not eligible for retry.",
            recommended_action="Inspect the job details or submit a fresh publish request.",
        )

    def list_publishing_history(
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
        """Unified publishing history across jobs and legacy publications with filtering, search, and pagination."""
        unified_query = """
        SELECT 
            j.id AS id,
            j.request_id AS request_id,
            j.export_id AS export_id,
            j.project_id AS project_id,
            COALESCE(e.title, j.export_id) AS export_title,
            e.output_filename AS export_filename,
            e.duration_seconds AS export_duration_seconds,
            e.file_size_bytes AS export_file_size_bytes,
            e.created_at AS export_created_at,
            j.platform AS platform,
            j.account_id AS account_id,
            a.account_name AS account_name,
            a.user_label AS user_label,
            j.privacy_status AS privacy_status,
            j.status AS status,
            j.current_stage AS current_stage,
            j.upload_bytes_sent AS upload_bytes_sent,
            j.upload_total_bytes AS upload_total_bytes,
            j.upload_progress_pct AS upload_progress_pct,
            j.remote_session_id AS remote_session_id,
            j.remote_media_id AS remote_media_id,
            j.remote_publication_id AS remote_publication_id,
            j.published_url AS published_url,
            j.remote_processing_status AS remote_processing_status,
            j.remote_publication_status AS remote_publication_status,
            j.visibility_status AS visibility_status,
            j.last_synced_at AS last_synced_at,
            j.sync_error AS sync_error,
            j.retry_count AS retry_count,
            j.retry_strategy AS retry_strategy,
            j.error_category AS error_category,
            j.error_code AS error_code,
            j.error_message AS error_message,
            COALESCE(r.allow_reupload, 0) AS is_intentional_reupload,
            j.completed_at AS published_at,
            j.created_at AS created_at,
            j.updated_at AS updated_at,
            j.completed_at AS completed_at,
            j.owner_key AS owner_key,
            1 AS is_job
        FROM social_publish_jobs j
        LEFT JOIN social_publish_requests r ON r.id = j.request_id
        LEFT JOIN exports e ON e.id = j.export_id
        LEFT JOIN social_accounts a ON a.id = j.account_id

        UNION ALL

        SELECT
            p.id AS id,
            NULL AS request_id,
            p.export_id AS export_id,
            p.project_id AS project_id,
            COALESCE(e.title, p.title, p.export_id) AS export_title,
            e.output_filename AS export_filename,
            e.duration_seconds AS export_duration_seconds,
            e.file_size_bytes AS export_file_size_bytes,
            e.created_at AS export_created_at,
            p.platform AS platform,
            NULL AS account_id,
            NULL AS account_name,
            NULL AS user_label,
            COALESCE(p.visibility_status, 'unknown') AS privacy_status,
            p.status AS status,
            'completed' AS current_stage,
            COALESCE(e.file_size_bytes, 0) AS upload_bytes_sent,
            COALESCE(e.file_size_bytes, 0) AS upload_total_bytes,
            100.0 AS upload_progress_pct,
            NULL AS remote_session_id,
            p.external_post_id AS remote_media_id,
            p.external_post_id AS remote_publication_id,
            p.post_url AS published_url,
            COALESCE(p.remote_processing_status, 'processed') AS remote_processing_status,
            COALESCE(p.remote_publication_status, 'published') AS remote_publication_status,
            COALESCE(p.visibility_status, 'unknown') AS visibility_status,
            p.last_synced_at AS last_synced_at,
            p.sync_error AS sync_error,
            0 AS retry_count,
            NULL AS retry_strategy,
            NULL AS error_category,
            NULL AS error_code,
            p.error_message AS error_message,
            0 AS is_intentional_reupload,
            p.published_at AS published_at,
            p.published_at AS created_at,
            p.published_at AS updated_at,
            p.published_at AS completed_at,
            'default' AS owner_key,
            0 AS is_job
        FROM social_publications p
        LEFT JOIN exports e ON e.id = p.export_id
        WHERE p.external_post_id IS NULL OR p.external_post_id NOT IN (
            SELECT remote_publication_id FROM social_publish_jobs WHERE remote_publication_id IS NOT NULL
        )
        """

        filters = []
        params = []

        if owner_key:
            filters.append("u.owner_key = ?")
            params.append(owner_key)
        if project_id:
            filters.append("u.project_id = ?")
            params.append(project_id)
        if export_id:
            filters.append("u.export_id = ?")
            params.append(export_id)
        if platform:
            filters.append("LOWER(u.platform) = LOWER(?)")
            params.append(platform)
        if status:
            filters.append("u.status = ?")
            params.append(status)
        if account_id:
            filters.append("u.account_id = ?")
            params.append(account_id)
        if search and search.strip():
            term = f"%{search.strip()}%"
            filters.append(
                "(u.export_title LIKE ? OR u.export_filename LIKE ? OR u.account_name LIKE ? OR u.user_label LIKE ? OR u.remote_publication_id LIKE ? OR u.published_url LIKE ? OR u.id LIKE ?)"
            )
            params.extend([term] * 7)

        where_clause = f" WHERE {' AND '.join(filters)}" if filters else ""

        count_sql = f"SELECT COUNT(*) FROM ({unified_query}) u{where_clause}"
        select_sql = f"SELECT * FROM ({unified_query}) u{where_clause} ORDER BY u.created_at DESC LIMIT ? OFFSET ?"

        with sqlite_session(self.db_path) as conn:
            total_count = conn.execute(count_sql, tuple(params)).fetchone()[0]
            rows = conn.execute(select_sql, tuple(params + [limit, offset])).fetchall()

        items = []
        for r in rows:
            is_job = bool(r["is_job"])
            eligibility = self.evaluate_retry_eligibility(
                job_id=r["id"],
                status=r["status"],
                retry_strategy=r["retry_strategy"],
                error_category=r["error_category"],
                error_code=r["error_code"],
                error_message=r["error_message"],
                is_job=is_job,
            )
            can_cancel = is_job and r["status"] in ("queued", "validating")
            can_reconcile = is_job and r["status"] == "outcome_unknown"
            items.append(
                PublishingHistoryItemResponse(
                    id=r["id"],
                    request_id=r["request_id"],
                    export_id=r["export_id"],
                    project_id=r["project_id"],
                    export_title=r["export_title"],
                    export_filename=r["export_filename"],
                    export_duration_seconds=r["export_duration_seconds"],
                    export_file_size_bytes=r["export_file_size_bytes"],
                    export_created_at=r["export_created_at"],
                    platform=r["platform"],
                    account_id=r["account_id"],
                    account_name=r["account_name"],
                    user_label=r["user_label"],
                    privacy_status=r["privacy_status"],
                    status=r["status"],
                    current_stage=r["current_stage"],
                    upload_bytes_sent=r["upload_bytes_sent"] or 0,
                    upload_total_bytes=r["upload_total_bytes"] or 0,
                    upload_progress_pct=r["upload_progress_pct"],
                    remote_session_id=r["remote_session_id"],
                    remote_media_id=r["remote_media_id"],
                    remote_publication_id=r["remote_publication_id"],
                    published_url=r["published_url"],
                    remote_processing_status=r["remote_processing_status"] or "not_submitted",
                    remote_publication_status=r["remote_publication_status"] or "not_published",
                    visibility_status=r["visibility_status"] or "unknown",
                    last_synced_at=r["last_synced_at"],
                    sync_error=r["sync_error"],
                    retry_count=r["retry_count"] or 0,
                    retry_strategy=r["retry_strategy"],
                    can_retry=eligibility.eligible,
                    can_reconcile=can_reconcile,
                    can_cancel=can_cancel,
                    error_category=r["error_category"],
                    error_code=r["error_code"],
                    error_message=r["error_message"],
                    is_intentional_reupload=bool(r["is_intentional_reupload"]),
                    published_at=r["published_at"],
                    created_at=r["created_at"],
                    updated_at=r["updated_at"],
                    completed_at=r["completed_at"],
                )
            )

        return PublishingHistoryListResponse(
            items=items,
            total_count=total_count,
            limit=limit,
            offset=offset,
        )

    def get_previous_attempts(
        self,
        export_id: str,
        platform: str,
        current_job_id: str,
        *,
        owner_key: str = "default",
    ) -> List[PublishingHistoryItemResponse]:
        """Fetch all other publication attempts for this export and platform, ordered newest to oldest."""
        history = self.list_publishing_history(
            export_id=export_id,
            platform=platform,
            limit=20,
            offset=0,
            owner_key=owner_key,
        )
        return [item for item in history.items if item.id != current_job_id]

    def get_job_detail(self, job_id: str, *, owner_key: str = "default") -> Optional[PublishingJobDetailResponse]:
        """Fetch complete publication lifecycle audit, export metadata, account details, and previous attempts."""
        with sqlite_session(self.db_path) as conn:
            # Check if this is a job
            job_row = conn.execute(
                """
                SELECT j.*, a.account_name, a.user_label, COALESCE(r.allow_reupload, 0) AS is_intentional_reupload
                FROM social_publish_jobs j
                LEFT JOIN social_publish_requests r ON r.id = j.request_id
                LEFT JOIN social_accounts a ON a.id = j.account_id
                WHERE j.id = ? AND j.owner_key = ?
                """,
                (job_id, owner_key),
            ).fetchone()

            pub_row = None
            if not job_row:
                # Check if it's a legacy publication (only accessible to default owner)
                if owner_key == "default":
                    pub_row = conn.execute("SELECT * FROM social_publications WHERE id = ?", (job_id,)).fetchone()
                if not pub_row:
                    return None

            export_id = job_row["export_id"] if job_row else pub_row["export_id"]
            project_id = job_row["project_id"] if job_row else pub_row["project_id"]
            platform = job_row["platform"] if job_row else pub_row["platform"]
            account_id = job_row["account_id"] if job_row else None
            request_id = job_row["request_id"] if job_row else None

            # Fetch export details
            exp_row = conn.execute("SELECT * FROM exports WHERE id = ?", (export_id,)).fetchone()
            export_dict: Dict[str, Any] = dict(exp_row) if exp_row else {}

            # Fetch account details
            acc_dict: Optional[Dict[str, Any]] = None
            if account_id:
                acc_row = conn.execute("SELECT * FROM social_accounts WHERE id = ?", (account_id,)).fetchone()
                if acc_row:
                    acc_keys = acc_row.keys() if hasattr(acc_row, "keys") else []
                    acc_dict = {
                        "id": acc_row["id"],
                        "platform": acc_row["platform"],
                        "account_name": acc_row["account_name"] if "account_name" in acc_keys else None,
                        "user_label": acc_row["user_label"] if "user_label" in acc_keys else None,
                        "account_id": acc_row["account_id"] if "account_id" in acc_keys else None,
                        "account_type": acc_row["account_type"] if "account_type" in acc_keys else None,
                        "is_active": bool(acc_row["is_active"]) if "is_active" in acc_keys else True,
                        "token_expires_at": acc_row["token_expires_at"] if "token_expires_at" in acc_keys else None,
                        "created_at": acc_row["created_at"],
                        "updated_at": acc_row["updated_at"],
                    }

            # Fetch request details
            req_dict: Optional[Dict[str, Any]] = None
            if request_id:
                r_row = conn.execute("SELECT * FROM social_publish_requests WHERE id = ?", (request_id,)).fetchone()
                if r_row:
                    req_dict = {
                        "id": r_row["id"],
                        "project_id": r_row["project_id"],
                        "export_id": r_row["export_id"],
                        "idempotency_key": r_row["idempotency_key"],
                        "overall_status": r_row["overall_status"],
                        "confirmed_by_user": bool(r_row["confirmed_by_user"]),
                        "confirmed_at": r_row["confirmed_at"],
                        "allow_reupload": bool(r_row["allow_reupload"]) if "allow_reupload" in r_row.keys() else False,
                        "created_at": r_row["created_at"],
                        "completed_at": r_row["completed_at"],
                    }

        # Build job item response
        if job_row:
            eligibility = self.evaluate_retry_eligibility(
                job_id=job_row["id"],
                status=job_row["status"],
                retry_strategy=job_row["retry_strategy"],
                error_category=job_row["error_category"],
                error_code=job_row["error_code"],
                error_message=job_row["error_message"],
                is_job=True,
            )
            item = PublishingHistoryItemResponse(
                id=job_row["id"],
                request_id=job_row["request_id"],
                export_id=job_row["export_id"],
                project_id=job_row["project_id"],
                export_title=export_dict.get("title", job_row["export_id"]),
                export_filename=export_dict.get("output_filename"),
                export_duration_seconds=export_dict.get("duration_seconds"),
                export_file_size_bytes=export_dict.get("file_size_bytes"),
                export_created_at=export_dict.get("created_at"),
                platform=job_row["platform"],
                account_id=job_row["account_id"],
                account_name=job_row["account_name"],
                user_label=job_row["user_label"],
                privacy_status=job_row["privacy_status"],
                status=job_row["status"],
                current_stage=job_row["current_stage"],
                upload_bytes_sent=job_row["upload_bytes_sent"] or 0,
                upload_total_bytes=job_row["upload_total_bytes"] or 0,
                upload_progress_pct=job_row["upload_progress_pct"],
                remote_session_id=job_row["remote_session_id"],
                remote_media_id=job_row["remote_media_id"],
                remote_publication_id=job_row["remote_publication_id"],
                published_url=job_row["published_url"],
                remote_processing_status=job_row["remote_processing_status"] or "not_submitted",
                remote_publication_status=job_row["remote_publication_status"] or "not_published",
                visibility_status=job_row["visibility_status"] or "unknown",
                last_synced_at=job_row["last_synced_at"],
                sync_error=job_row["sync_error"],
                retry_count=job_row["retry_count"] or 0,
                retry_strategy=job_row["retry_strategy"],
                can_retry=eligibility.eligible,
                can_reconcile=job_row["status"] == "outcome_unknown",
                can_cancel=job_row["status"] in ("queued", "validating"),
                error_category=job_row["error_category"],
                error_code=job_row["error_code"],
                error_message=job_row["error_message"],
                is_intentional_reupload=bool(job_row["is_intentional_reupload"]),
                published_at=job_row["completed_at"],
                created_at=job_row["created_at"],
                updated_at=job_row["updated_at"],
                completed_at=job_row["completed_at"],
            )
        else:
            eligibility = self.evaluate_retry_eligibility(
                job_id=pub_row["id"],
                status=pub_row["status"],
                is_job=False,
            )
            item = PublishingHistoryItemResponse(
                id=pub_row["id"],
                request_id=None,
                export_id=pub_row["export_id"],
                project_id=pub_row["project_id"],
                export_title=export_dict.get("title", pub_row["title"] or pub_row["export_id"]),
                export_filename=export_dict.get("output_filename"),
                export_duration_seconds=export_dict.get("duration_seconds"),
                export_file_size_bytes=export_dict.get("file_size_bytes"),
                export_created_at=export_dict.get("created_at"),
                platform=pub_row["platform"],
                account_id=None,
                account_name=None,
                user_label=None,
                privacy_status=pub_row["visibility_status"] or "unknown",
                status=pub_row["status"],
                current_stage="completed",
                upload_bytes_sent=export_dict.get("file_size_bytes", 0) or 0,
                upload_total_bytes=export_dict.get("file_size_bytes", 0) or 0,
                upload_progress_pct=100.0,
                remote_session_id=None,
                remote_media_id=pub_row["external_post_id"],
                remote_publication_id=pub_row["external_post_id"],
                published_url=pub_row["post_url"],
                remote_processing_status=pub_row["remote_processing_status"] or "processed",
                remote_publication_status=pub_row["remote_publication_status"] or "published",
                visibility_status=pub_row["visibility_status"] or "unknown",
                last_synced_at=pub_row["last_synced_at"],
                sync_error=pub_row["sync_error"],
                retry_count=0,
                retry_strategy=None,
                can_retry=False,
                can_reconcile=False,
                can_cancel=False,
                error_category=None,
                error_code=None,
                error_message=pub_row["error_message"],
                is_intentional_reupload=False,
                published_at=pub_row["published_at"],
                created_at=pub_row["published_at"],
                updated_at=pub_row["published_at"],
                completed_at=pub_row["published_at"],
            )

        previous_attempts = self.get_previous_attempts(
            export_id=export_id,
            platform=platform,
            current_job_id=job_id,
            owner_key=owner_key,
        )

        # Build lifecycle events
        events: List[AuditLifecycleEvent] = [
            AuditLifecycleEvent(
                stage="created",
                status="queued",
                timestamp=item.created_at,
                message=f"Publication request submitted for {item.platform.capitalize()} destination.",
            )
        ]
        if item.current_stage != "queued":
            events.append(
                AuditLifecycleEvent(
                    stage="validation",
                    status="completed",
                    timestamp=item.created_at,
                    message="Export video file, metadata integrity, and account credentials passed pre-flight validation.",
                )
            )
        if item.upload_bytes_sent > 0 or item.status in ("uploading", "processing", "publishing", "published", "failed", "outcome_unknown"):
            up_pct = item.upload_progress_pct if item.upload_progress_pct is not None else (100.0 if item.status in ("published", "processing") else 0.0)
            events.append(
                AuditLifecycleEvent(
                    stage="upload",
                    status="completed" if (item.upload_total_bytes > 0 and item.upload_bytes_sent >= item.upload_total_bytes) or item.status in ("published", "processing") else "in_progress",
                    timestamp=item.updated_at,
                    message=f"Direct resumable upload transferred {item.upload_bytes_sent:,} of {item.upload_total_bytes:,} bytes ({up_pct:.1f}%).",
                )
            )
        if item.remote_media_id or item.remote_session_id or item.status in ("processing", "publishing", "published"):
            events.append(
                AuditLifecycleEvent(
                    stage="processing",
                    status=item.remote_processing_status,
                    timestamp=item.updated_at,
                    message=f"Platform accepted upload with remote media ID: {item.remote_media_id or 'none'}. Remote status: {item.remote_processing_status}.",
                )
            )
        if item.last_synced_at:
            events.append(
                AuditLifecycleEvent(
                    stage="sync",
                    status=item.remote_publication_status,
                    timestamp=item.last_synced_at,
                    message=f"Synchronized with {item.platform.capitalize()}: {item.remote_publication_status} (visibility: {item.visibility_status}).",
                )
            )
        if item.completed_at:
            term_msg = f"Process finished in state: {item.status}."
            if item.published_url:
                term_msg += f" Published link: {item.published_url}"
            elif item.error_message:
                term_msg += f" Details: {item.error_message}"
            events.append(
                AuditLifecycleEvent(
                    stage="completion",
                    status=item.status,
                    timestamp=item.completed_at,
                    message=term_msg,
                )
            )

        return PublishingJobDetailResponse(
            job=item,
            export=export_dict,
            account=acc_dict,
            request=req_dict,
            previous_attempts=previous_attempts,
            retry_eligibility=eligibility,
            audit_lifecycle=events,
        )
