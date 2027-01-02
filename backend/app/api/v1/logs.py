"""Structured Observability, Log Viewer, Retention & Diagnostic Bundle API (ZE-29.8)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.logging import (
    build_diagnostic_bundle_bytes,
    clear_logs,
    get_log_stats,
    query_structured_logs,
    set_log_retention_config,
)
from app.core.storage import StorageLayout

router = APIRouter(prefix="/logs", tags=["logs"])


class LogRetentionUpdateRequest(BaseModel):
    max_total_mb: Optional[int] = Field(default=None, ge=10, le=200)
    max_age_days: Optional[int] = Field(default=None, ge=1, le=90)


class ClearLogsRequest(BaseModel):
    confirm: bool = Field(default=False)


def _resolve_layout(request: Request) -> tuple[Settings, StorageLayout]:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    layout.logs.mkdir(parents=True, exist_ok=True)
    return settings, layout


@router.get("")
def list_system_logs(
    request: Request,
    level: Optional[str] = Query(default=None, description="ALL | DEBUG | INFO | WARNING | ERROR"),
    job_id: Optional[str] = Query(default=None),
    module: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    anomalies_only: bool = Query(default=False),
    include_archives: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=10, le=500),
) -> Dict[str, Any]:
    """Query, filter, and paginate structured JSONL events (newest-first)."""
    _, layout = _resolve_layout(request)
    return query_structured_logs(
        layout.logs,
        level=level,
        job_id=job_id,
        module=module,
        search=search,
        anomalies_only=anomalies_only,
        include_archives=include_archives,
        page=page,
        page_size=page_size,
    )


@router.get("/stats")
def get_system_log_stats(request: Request) -> Dict[str, Any]:
    """Return active log sizes, rotated archive count, and retention settings."""
    _, layout = _resolve_layout(request)
    return get_log_stats(layout.logs)


@router.patch("/retention")
def update_system_log_retention(
    request: Request,
    body: LogRetentionUpdateRequest,
) -> Dict[str, Any]:
    """Update max log size (MB) & age (days) caps and prune rotated archives immediately."""
    _, layout = _resolve_layout(request)
    return set_log_retention_config(
        layout.logs,
        max_total_mb=body.max_total_mb,
        max_age_days=body.max_age_days,
    )


@router.post("/clear")
def clear_system_logs(
    request: Request,
    body: ClearLogsRequest,
) -> Dict[str, Any]:
    """Safely truncate active logs and remove rotated archives when confirmed."""
    if not body.confirm:
        return {"cleared_files": 0, "reclaimed_bytes": 0, "cancelled": True}
    _, layout = _resolve_layout(request)
    return clear_logs(layout.logs)


@router.get("/export-bundle")
def export_diagnostic_bundle(request: Request) -> Response:
    """Download a redacted ZIP bundle with event logs, text log tails, stats, and recent failures."""
    settings, layout = _resolve_layout(request)
    data = build_diagnostic_bundle_bytes(
        layout.logs,
        db_path=layout.db_file,
        settings=settings,
    )
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    filename = f"zezedit-diagnostics-{stamp}.zip"
    return Response(
        content=data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
