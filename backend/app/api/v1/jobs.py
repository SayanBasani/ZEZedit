"""Persistent job and process management endpoints."""

from datetime import datetime, timezone
from typing import Dict, List, Optional
from fastapi import APIRouter, Depends, Query, Request

from app.core.config import Settings, get_settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.schemas.core import (
    JobCreateRequest,
    JobListResponse,
    JobLogsResponse,
    JobResponse,
    QueueStatsResponse,
)
from app.services.jobs import JobOrchestrator

router = APIRouter(prefix="/jobs", tags=["jobs"])
processes_router = APIRouter(prefix="/processes", tags=["processes"])


def get_job_orchestrator(request: Request) -> JobOrchestrator:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    return JobOrchestrator(settings=settings, db_path=layout.db_file)


def _enrich_job_response(rec) -> JobResponse:
    d = dict(rec.__dict__)
    started = rec.started_at
    completed = rec.completed_at
    progress = rec.progress_pct or 0.0
    elapsed = None
    remaining = None
    if started:
        try:
            start_dt = datetime.fromisoformat(started.replace("Z", "+00:00"))
            if completed:
                end_dt = datetime.fromisoformat(completed.replace("Z", "+00:00"))
            else:
                end_dt = datetime.now(timezone.utc)
            elapsed = round(max(0.0, (end_dt - start_dt).total_seconds()), 1)
            # If stage_details provides a more accurate work-unit ETA, use it
            cp = rec.checkpoint_data or {}
            st_details = cp.get("checkpoint_payload") or cp.get("stage_details") or {}
            if "estimated_remaining_seconds" in st_details:
                remaining = float(st_details["estimated_remaining_seconds"])
            elif rec.status == "running" and progress > 3.0 and progress < 99.0 and elapsed > 0:
                total_est = (elapsed / progress) * 100.0
                remaining = round(max(0.0, total_est - elapsed), 1)
        except Exception:
            pass
    d["elapsed_seconds"] = elapsed
    d["estimated_remaining_seconds"] = remaining
    return JobResponse(**d)


def _compute_elapsed(started: Optional[str], completed: Optional[str]) -> Optional[float]:
    if not started:
        return None
    try:
        start_dt = datetime.fromisoformat(started.replace("Z", "+00:00"))
        end_dt = datetime.fromisoformat(completed.replace("Z", "+00:00")) if completed else datetime.now(timezone.utc)
        return round(max(0.0, (end_dt - start_dt).total_seconds()), 1)
    except Exception:
        return None


def _normalize_publish_status(raw: str) -> str:
    if raw in ("scheduled", "queued"):
        return "queued"
    if raw == "publishing":
        return "running"
    if raw in ("published", "scheduled_on_platform"):
        return "completed"
    if raw in ("failed", "blocked", "requires_user_action", "outcome_unknown", "overdue"):
        return "failed"
    return raw


def _collect_unified_external_processes(
    db_path,
    *,
    project_id: Optional[str] = None,
    media_asset_id: Optional[str] = None,
    status: Optional[str] = None,
    job_type: Optional[str] = None,
    search: Optional[str] = None,
) -> List[JobResponse]:
    """Collect Bulk Social Publishing jobs into unified JobResponse items."""
    out: List[JobResponse] = []
    try:
        with sqlite_session(db_path) as conn:
            # Bulk Social Publishing Jobs
            sp_rows = conn.execute(
                """
                SELECT sp.*, e.title AS export_title
                FROM scheduled_publications sp
                LEFT JOIN exports e ON e.id = sp.export_id
                ORDER BY sp.created_at DESC LIMIT 100
                """
            ).fetchall()
            for r in sp_rows:
                norm_st = _normalize_publish_status(r["status"])
                pct = 100.0 if norm_st == "completed" else (50.0 if norm_st == "running" else 0.0)
                out.append(
                    JobResponse(
                        id=r["id"],
                        project_id=r["project_id"],
                        media_asset_id=r["export_id"],
                        parent_job_id=r["batch_id"],
                        video_title=f"{r['export_title'] or r['export_id']} ({r['platform']})",
                        elapsed_seconds=_compute_elapsed(r["started_at"], r["completed_at"]),
                        estimated_remaining_seconds=None,
                        job_type="social_publish",
                        status=norm_st,
                        priority=100,
                        progress_pct=pct,
                        current_stage=r["status"],
                        worker_id=r["platform"],
                        worker_pid=None,
                        input_config={"batch_id": r["batch_id"], "platform": r["platform"]},
                        result_metadata={"remote_media_id": r["remote_media_id"], "published_url": r["published_url"]},
                        error_message=r["last_error_message"],
                        retry_count=int(r["attempt_count"] or 0),
                        max_attempts=3,
                        created_at=r["created_at"],
                        started_at=r["started_at"],
                        completed_at=r["completed_at"],
                        cancellation_requested_at=None,
                        cancelled_at=r["completed_at"] if norm_st == "cancelled" else None,
                        updated_at=r["updated_at"],
                    )
                )
    except Exception:
        pass

    # Apply filters matching JobOrchestrator.list_jobs
    filtered = out
    if project_id:
        filtered = [j for j in filtered if j.project_id == project_id]
    if media_asset_id:
        filtered = [j for j in filtered if j.media_asset_id == media_asset_id]
    if status:
        filtered = [j for j in filtered if j.status == status]
    if job_type:
        filtered = [j for j in filtered if j.job_type == job_type]
    if search:
        q = search.lower()
        filtered = [
            j
            for j in filtered
            if q in j.id.lower() or q in j.job_type.lower() or q in (j.video_title or "").lower()
        ]
    return filtered


_LAST_STALL_CHECK_BY_DB: Dict[str, float] = {}
_STALL_CHECK_INTERVAL_SECONDS = 30.0


def _maybe_check_stalled_jobs(service: JobOrchestrator) -> None:
    import time as _time
    key = str(service.db_path)
    now = _time.monotonic()
    last = _LAST_STALL_CHECK_BY_DB.get(key, 0.0)
    if (now - last) >= _STALL_CHECK_INTERVAL_SECONDS:
        _LAST_STALL_CHECK_BY_DB[key] = now
        service.check_stalled_jobs(timeout_seconds=300.0)


@router.get("/stats", response_model=QueueStatsResponse)
def get_queue_stats(
    service: JobOrchestrator = Depends(get_job_orchestrator),
) -> QueueStatsResponse:
    """Return aggregated queue metrics for all background jobs."""
    _maybe_check_stalled_jobs(service)
    stats = dict(service.get_queue_stats())
    by_type = dict(stats.get("by_type") or {})
    active_job_ids = list(stats.get("active_job_ids") or [])
    ext = _collect_unified_external_processes(service.db_path)
    for j in ext:
        stats["total_jobs"] = stats.get("total_jobs", 0) + 1
        if j.status == "running":
            stats["running"] = stats.get("running", 0) + 1
        elif j.status == "queued":
            stats["queued"] = stats.get("queued", 0) + 1
        elif j.status == "completed":
            stats["completed"] = stats.get("completed", 0) + 1
        elif j.status == "failed":
            stats["failed"] = stats.get("failed", 0) + 1
        elif j.status == "cancelled":
            stats["cancelled"] = stats.get("cancelled", 0) + 1
        by_type[j.job_type] = by_type.get(j.job_type, 0) + 1
        if j.status in ("queued", "running") and j.id not in active_job_ids:
            active_job_ids.append(j.id)
    stats["by_type"] = by_type
    stats["active_job_ids"] = active_job_ids
    return QueueStatsResponse(**stats)


@router.post("", response_model=JobResponse, status_code=201)
def create_job(
    req: JobCreateRequest,
    service: JobOrchestrator = Depends(get_job_orchestrator),
) -> JobResponse:
    rec = service.create_job(
        job_type=req.job_type,
        project_id=req.project_id,
        media_asset_id=req.media_asset_id,
        priority=req.priority,
        input_config=req.input_config,
        max_attempts=req.max_attempts,
    )
    return _enrich_job_response(rec)


@router.get("", response_model=JobListResponse)
def list_jobs(
    project_id: Optional[str] = Query(None),
    media_asset_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    job_type: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    service: JobOrchestrator = Depends(get_job_orchestrator),
) -> JobListResponse:
    # Auto-detect stalled jobs on queue inspection (throttled to every 30s)
    _maybe_check_stalled_jobs(service)
    items = service.list_jobs(
        project_id=project_id,
        media_asset_id=media_asset_id,
        status=status,
        job_type=job_type,
        search=search,
        limit=limit,
    )
    enriched = [_enrich_job_response(r) for r in items]
    ext = _collect_unified_external_processes(
        service.db_path,
        project_id=project_id,
        media_asset_id=media_asset_id,
        status=status,
        job_type=job_type,
        search=search,
    )
    merged = sorted(enriched + ext, key=lambda j: j.created_at, reverse=True)[:limit]
    return JobListResponse(
        items=merged,
        total=len(merged),
    )


@router.delete("/history")
def delete_jobs_history(
    status: Optional[str] = Query(None),
    service: JobOrchestrator = Depends(get_job_orchestrator),
):
    """Delete all completed/terminal process history without deleting media files."""
    deleted = service.delete_job_history(status=status)
    return {"status": "success", "deleted_count": deleted}


@router.get("/{job_id}", response_model=JobResponse)
def get_job(
    job_id: str,
    service: JobOrchestrator = Depends(get_job_orchestrator),
) -> JobResponse:
    rec = service.get_job(job_id)
    return _enrich_job_response(rec)


@router.delete("/{job_id}")
def delete_job(
    job_id: str,
    service: JobOrchestrator = Depends(get_job_orchestrator),
):
    """Delete a single job/process record without deleting user media."""
    service.delete_job(job_id)
    return {"status": "success", "deleted_job_id": job_id}


@router.get("/{job_id}/logs", response_model=JobLogsResponse)
def get_job_logs(
    job_id: str,
    service: JobOrchestrator = Depends(get_job_orchestrator),
) -> JobLogsResponse:
    """Return structured logs and execution timeline for a specific job."""
    logs_data = service.get_job_logs(job_id)
    return JobLogsResponse(**logs_data)


@router.post("/{job_id}/cancel", response_model=JobResponse)
def cancel_job(
    job_id: str,
    request: Request,
    service: JobOrchestrator = Depends(get_job_orchestrator),
) -> JobResponse:
    if job_id.startswith("sched_"):
        from app.social.publishing.scheduler import BulkSchedulerService
        settings = getattr(request.app.state, "settings", None) or get_settings()
        BulkSchedulerService(settings=settings, db_path=service.db_path).cancel_job(job_id)
        ext = [j for j in _collect_unified_external_processes(service.db_path) if j.id == job_id]
        if ext:
            return ext[0]
    rec = service.request_cancellation(job_id)
    return _enrich_job_response(rec)


@router.post("/{job_id}/retry", response_model=JobResponse)
def retry_job(
    job_id: str,
    new_attempt: bool = Query(False),
    service: JobOrchestrator = Depends(get_job_orchestrator),
) -> JobResponse:
    from app.services.jobs import DISPATCHABLE_JOB_TYPES

    rec = service.retry_job(job_id, create_new_attempt=new_attempt)
    resp = _enrich_job_response(rec)
    if rec.job_type in DISPATCHABLE_JOB_TYPES:
        try:
            service.dispatch_queued_jobs()
        except Exception:
            pass
    return resp


@router.get("/{job_id}/checkpoint")
def get_job_checkpoint(
    job_id: str,
    service: JobOrchestrator = Depends(get_job_orchestrator),
):
    """Return persistent execution checkpoint data if available for this job."""
    cp = service.get_checkpoint(job_id)
    return {"job_id": job_id, "has_checkpoint": cp is not None, "checkpoint": cp}


@router.post("/{job_id}/pause", response_model=JobResponse)
def pause_job(
    job_id: str,
    service: JobOrchestrator = Depends(get_job_orchestrator),
) -> JobResponse:
    """Pause an active or queued job cleanly, suspending any running child subprocesses."""
    rec = service.pause_job(job_id)
    return _enrich_job_response(rec)


@router.post("/{job_id}/resume", response_model=JobResponse)
def resume_job(
    job_id: str,
    service: JobOrchestrator = Depends(get_job_orchestrator),
) -> JobResponse:
    """Resume a paused job in-place or re-enqueue it for dispatch."""
    rec = service.resume_job(job_id)
    return _enrich_job_response(rec)


@router.post("/{job_id}/restart", response_model=JobResponse)
def restart_job(
    job_id: str,
    service: JobOrchestrator = Depends(get_job_orchestrator),
) -> JobResponse:
    """Cancel any active work for a job and launch a fresh attempt from 0%."""
    rec = service.restart_job(job_id)
    return _enrich_job_response(rec)


# Duplicate route handlers onto processes_router for /api/v1/processes parity
processes_router.add_api_route("/stats", get_queue_stats, methods=["GET"], response_model=QueueStatsResponse)
processes_router.add_api_route("", create_job, methods=["POST"], response_model=JobResponse, status_code=201)
processes_router.add_api_route("", list_jobs, methods=["GET"], response_model=JobListResponse)
processes_router.add_api_route("/history", delete_jobs_history, methods=["DELETE"])
processes_router.add_api_route("/{job_id}", get_job, methods=["GET"], response_model=JobResponse)
processes_router.add_api_route("/{job_id}", delete_job, methods=["DELETE"])
processes_router.add_api_route("/{job_id}/logs", get_job_logs, methods=["GET"], response_model=JobLogsResponse)
processes_router.add_api_route("/{job_id}/cancel", cancel_job, methods=["POST"], response_model=JobResponse)
processes_router.add_api_route("/{job_id}/retry", retry_job, methods=["POST"], response_model=JobResponse)
processes_router.add_api_route("/{job_id}/pause", pause_job, methods=["POST"], response_model=JobResponse)
processes_router.add_api_route("/{job_id}/resume", resume_job, methods=["POST"], response_model=JobResponse)
processes_router.add_api_route("/{job_id}/restart", restart_job, methods=["POST"], response_model=JobResponse)
processes_router.add_api_route("/{job_id}/checkpoint", get_job_checkpoint, methods=["GET"])
