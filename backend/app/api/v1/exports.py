"""REST API endpoints for rendering engine, export presets, and automatic Shorts generation."""

import logging
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from app.core.config import Settings, get_settings
from app.core.errors import AppError, MediaFileMissingError, NotFoundError, ProcessingError, StorageQuotaExceededError, ValidationError
from app.core.storage import StorageLayout
from app.models.export import (
    AudioConfig,
    BulkDeleteExportsRequest,
    BulkDeleteExportsResponse,
    BulkExportDownloadInfoRequest,
    BulkExportDownloadInfoResponse,
    BulkExportDownloadRequest,
    CaptionConfig,
    ExportBatchItem,
    ExportBatchRecord,
    ExportDeletionPreviewRequest,
    ExportDeletionPreviewResponse,
    ExportPreset,
    MultiTargetExportRequest,
    RenderExportRequest,
)
from app.services.export_service import ExportService
from app.services.export_song_swap_service import (
    ExportSongSwapService,
    SwapSongRequest,
    SwapSongResult,
    SwapSongSuggestionsResponse,
)
from pydantic import BaseModel, Field

logger = logging.getLogger("zezedit.api.exports")

router = APIRouter(prefix="/projects/{project_id}/exports", tags=["exports-and-rendering"])


class BatchExportRequest(BaseModel):
    candidate_ids: List[str] = Field(..., min_length=1, description="List of candidate IDs to render into Shorts")
    preset_id: str = Field(default="shorts_reels_9_16", description="Export preset ID (e.g. 'shorts_reels_9_16')")
    caption_config: Optional[CaptionConfig] = None
    audio_config: Optional[AudioConfig] = None
    custom_tag: Optional[str] = None


class BatchExportItem(BaseModel):
    candidate_id: str
    export_id: str
    job_id: str
    status: str
    output_filename: str


class BatchExportResponse(BaseModel):
    batch_id: str
    project_id: str
    total_requested: int
    total_submitted: int
    items: List[BatchExportItem]
    skipped_candidates: List[Dict[str, str]] = Field(default_factory=list)


def get_export_service(request: Request) -> ExportService:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    return ExportService(settings=settings, db_path=layout.db_file)


def get_song_swap_service(request: Request) -> ExportSongSwapService:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    return ExportSongSwapService(settings=settings, db_path=layout.db_file)


# -----------------------------------------------------------------------------
# Presets
# -----------------------------------------------------------------------------

@router.get("/presets", response_model=List[ExportPreset])
def list_export_presets(service: ExportService = Depends(get_export_service)):
    """List standard export presets (Shorts/Reels 9:16, Landscape 16:9, Square 1:1)."""
    return service.get_presets()


# -----------------------------------------------------------------------------
# Render Initiation & Preview
# -----------------------------------------------------------------------------

@router.post("/render")
def create_export_render_job(
    project_id: str,
    payload: RenderExportRequest,
    background_tasks: BackgroundTasks,
    run_synchronously: bool = Query(False, description="Run render synchronously in request (useful for testing)"),
    service: ExportService = Depends(get_export_service),
):
    """Enqueue a candidate export render job."""
    try:
        res = service.submit_export_job(project_id=project_id, request=payload)
        job_id = res["job_id"]

        if run_synchronously:
            # Execute synchronously in this thread
            exec_res = service.execute_render_job(job_id)
            return {**res, "render_result": exec_res}
        else:
            # Dispatch to background task worker
            background_tasks.add_task(service.execute_render_job, job_id)
            return res
    except (NotFoundError, ValidationError, MediaFileMissingError, StorageQuotaExceededError) as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    except Exception as exc:
        logger.error("Failed to enqueue export render: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


# -----------------------------------------------------------------------------
# Multi-Target Export Batching (P2.7)
# -----------------------------------------------------------------------------

@router.post("/multi-target-batch", response_model=ExportBatchRecord)
def create_multi_target_batch(
    project_id: str,
    payload: MultiTargetExportRequest,
    run_synchronously: bool = Query(False, description="Run all targets synchronously in-thread"),
    service: ExportService = Depends(get_export_service),
):
    """Submit a multi-target batch export across 9:16, 16:9, 1:1, 4:5 with bounded concurrency."""
    try:
        batch = service.submit_multi_target_batch(
            project_id=project_id,
            request=payload,
            auto_dispatch=not run_synchronously,
        )
        if run_synchronously:
            service._execute_multi_target_batch(batch.id)
            batch = service.get_export_batch(project_id, batch.id)
        return batch
    except (NotFoundError, ValidationError, MediaFileMissingError, StorageQuotaExceededError) as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    except Exception as exc:
        logger.error("Failed to submit multi-target batch: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/batches", response_model=List[ExportBatchRecord])
def list_export_batches(
    project_id: str,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    service: ExportService = Depends(get_export_service),
):
    """List all multi-target export batches for a project."""
    return service.list_export_batches(project_id, limit=limit, offset=offset)


@router.get("/batches/{batch_id}", response_model=ExportBatchRecord)
def get_export_batch_details(
    project_id: str,
    batch_id: str,
    service: ExportService = Depends(get_export_service),
):
    """Get status, item progress, and validation details for a specific batch."""
    try:
        return service.get_export_batch(project_id, batch_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/batches/{batch_id}/cancel")
def cancel_export_batch(
    project_id: str,
    batch_id: str,
    service: ExportService = Depends(get_export_service),
):
    """Cancel an active export batch."""
    try:
        return service.cancel_export_batch(project_id, batch_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/batches/{batch_id}/retry", response_model=ExportBatchRecord)
def retry_export_batch(
    project_id: str,
    batch_id: str,
    run_synchronously: bool = Query(False),
    service: ExportService = Depends(get_export_service),
):
    """Retry only failed items in an export batch."""
    try:
        batch = service.retry_export_batch(project_id, batch_id, auto_dispatch=not run_synchronously)
        if run_synchronously:
            service._execute_multi_target_batch(batch_id)
            batch = service.get_export_batch(project_id, batch_id)
        return batch
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/batch", response_model=BatchExportResponse)
def create_batch_export_jobs(
    project_id: str,
    payload: BatchExportRequest,
    background_tasks: BackgroundTasks,
    run_synchronously: bool = Query(False, description="Run batch renders synchronously"),
    service: ExportService = Depends(get_export_service),
) -> BatchExportResponse:
    """Enqueue parallel independent render jobs for multiple approved candidate shorts."""
    import uuid

    batch_id = f"batch_{uuid.uuid4().hex[:8]}"
    submitted_items: List[BatchExportItem] = []
    skipped_cands: List[Dict[str, str]] = []

    for cid in payload.candidate_ids:
        try:
            render_req = RenderExportRequest(
                candidate_id=cid,
                preset_id=payload.preset_id,
                caption_config=payload.caption_config or CaptionConfig(),
                audio_config=payload.audio_config or AudioConfig(),
            )
            res = service.submit_export_job(project_id=project_id, request=render_req)
            job_id = res["job_id"]
            export_id = res["export_id"]

            if run_synchronously:
                service.execute_render_job(job_id)

            submitted_items.append(
                BatchExportItem(
                    candidate_id=cid,
                    export_id=export_id,
                    job_id=job_id,
                    status="rendering" if run_synchronously else "queued",
                    output_filename=res.get("output_filename", f"{export_id}.mp4"),
                )
            )

            if not run_synchronously:
                background_tasks.add_task(service.execute_render_job, job_id)

        except Exception as exc:
            logger.warning("Skipping candidate '%s' in batch export: %s", cid, exc)
            skipped_cands.append({"candidate_id": cid, "reason": str(exc)})

    if not run_synchronously:
        try:
            service.jobs.dispatch_queued_jobs()
        except Exception as disp_err:
            logger.warning("Queue dispatch after batch submit encountered error: %s", disp_err)

    return BatchExportResponse(
        batch_id=batch_id,
        project_id=project_id,
        total_requested=len(payload.candidate_ids),
        total_submitted=len(submitted_items),
        items=submitted_items,
        skipped_candidates=skipped_cands,
    )


@router.post("/preview")
def create_export_preview(
    project_id: str,
    payload: RenderExportRequest,
    service: ExportService = Depends(get_export_service),
):
    """Generate a fast 480p preview clip for interactive inspection."""
    try:
        payload.is_preview = True
        res = service.submit_export_job(project_id=project_id, request=payload)
        exec_res = service.execute_render_job(res["job_id"])
        return {**res, "preview_result": exec_res}
    except (NotFoundError, ValidationError) as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    except Exception as exc:
        logger.error("Failed to generate export preview: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


# -----------------------------------------------------------------------------
# Export Record Management
# -----------------------------------------------------------------------------

@router.get("")
def list_exports(
    project_id: str,
    candidate_id: Optional[str] = Query(None),
    media_asset_id: Optional[str] = Query(None),
    timeline_id: Optional[str] = Query(None),
    batch_id: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    aspect_ratio: Optional[str] = Query(None),
    sort_by: str = Query("newest"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    service: ExportService = Depends(get_export_service),
):
    """List exports for a project, optionally filtered by candidate, media asset, timeline, batch, search query, status, and aspect ratio."""
    exports = service.list_exports(
        project_id=project_id,
        candidate_id=candidate_id,
        media_asset_id=media_asset_id,
        timeline_id=timeline_id,
        batch_id=batch_id,
        search=search,
        status=status,
        aspect_ratio=aspect_ratio,
        sort_by=sort_by,
        limit=limit,
        offset=offset,
    )
    total = service.count_exports(
        project_id=project_id,
        candidate_id=candidate_id,
        media_asset_id=media_asset_id,
        timeline_id=timeline_id,
        batch_id=batch_id,
        search=search,
        status=status,
        aspect_ratio=aspect_ratio,
    )
    return {
        "items": [e.__dict__ for e in exports],
        "count": len(exports),
        "total": total,
        "offset": offset,
        "limit": limit,
    }


@router.get("/{export_id}")
def get_export_details(
    project_id: str,
    export_id: str,
    service: ExportService = Depends(get_export_service),
):
    """Fetch details of a single export record."""
    try:
        exp = service.get_export(project_id=project_id, export_id=export_id)
        return exp.__dict__
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/{export_id}/topology")
def get_export_topology(
    project_id: str,
    export_id: str,
    service: ExportService = Depends(get_export_service),
):
    """Get detailed stream topology (video/audio codecs, resolution, fps, sample rate, layout) for an export."""
    try:
        exp = service.get_export(project_id, export_id)
        top = exp.stream_topology or {}
        if not top and exp.output_path and Path(exp.output_path).exists():
            val = service.validator.validate_export(
                file_path=Path(exp.output_path),
                expected_duration=exp.duration_seconds,
                expected_width=exp.target_width,
                expected_height=exp.target_height,
                expected_video_codec=exp.video_codec,
                expected_audio_codec=exp.audio_codec,
            )
            top = val.stream_topology or {}
        return top
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/{export_id}/cancel")
def cancel_export(
    project_id: str,
    export_id: str,
    service: ExportService = Depends(get_export_service),
):
    """Cancel an active export render job."""
    try:
        return service.cancel_export_render(project_id=project_id, export_id=export_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/{export_id}/swap-song/suggestions", response_model=SwapSongSuggestionsResponse)
def get_export_swap_song_suggestions(
    project_id: str,
    export_id: str,
    swap_service: ExportSongSwapService = Depends(get_song_swap_service),
) -> SwapSongSuggestionsResponse:
    """Rank alternative library tracks & hooks for fast audio-only swapping on an export (ZE-16.6)."""
    try:
        return swap_service.get_suggestions(project_id, export_id)
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))


@router.post("/{export_id}/swap-song", response_model=SwapSongResult)
def swap_export_song(
    project_id: str,
    export_id: str,
    payload: SwapSongRequest,
    swap_service: ExportSongSwapService = Depends(get_song_swap_service),
) -> SwapSongResult:
    """Swap or remove background music via fast FFmpeg `-c:v copy` remux (no video re-encode) (ZE-16.6)."""
    try:
        return swap_service.swap_song(project_id, export_id, payload)
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))


def _cleanup_temp_file(p: Path) -> None:
    try:
        p.unlink(missing_ok=True)
    except Exception:
        pass


@router.post("/bulk-delete-preview", response_model=ExportDeletionPreviewResponse)
def preview_bulk_delete_exports(
    project_id: str,
    payload: ExportDeletionPreviewRequest,
    service: ExportService = Depends(get_export_service),
) -> ExportDeletionPreviewResponse:
    """Preview safety impact of deleting generated export videos (active vs eligible vs published)."""
    res = service.preview_bulk_delete_exports(project_id=project_id, export_ids=payload.export_ids)
    return ExportDeletionPreviewResponse(**res)


@router.get("/{export_id}/deletion-preview", response_model=ExportDeletionPreviewResponse)
def preview_single_export_deletion(
    project_id: str,
    export_id: str,
    service: ExportService = Depends(get_export_service),
) -> ExportDeletionPreviewResponse:
    """Preview safety impact of deleting a single generated export video."""
    res = service.preview_bulk_delete_exports(project_id=project_id, export_ids=[export_id])
    return ExportDeletionPreviewResponse(**res)


@router.post("/bulk-delete", response_model=BulkDeleteExportsResponse)
@router.delete("/bulk", response_model=BulkDeleteExportsResponse)
def bulk_delete_exports(
    project_id: str,
    payload: BulkDeleteExportsRequest,
    service: ExportService = Depends(get_export_service),
) -> BulkDeleteExportsResponse:
    """Delete multiple export records and their output video files."""
    res = service.bulk_delete_exports(project_id=project_id, export_ids=payload.export_ids)
    return BulkDeleteExportsResponse(**res)


@router.post("/bulk-download-info", response_model=BulkExportDownloadInfoResponse)
def get_bulk_download_info(
    project_id: str,
    payload: BulkExportDownloadInfoRequest,
    service: ExportService = Depends(get_export_service),
) -> BulkExportDownloadInfoResponse:
    """Inspect availability, disk presence, and size of selected exports before packaging download."""
    res = service.get_bulk_download_info(project_id=project_id, export_ids=payload.export_ids)
    return BulkExportDownloadInfoResponse(**res)


@router.post("/download-zip")
def download_exports_zip(
    project_id: str,
    payload: BulkExportDownloadRequest,
    background_tasks: BackgroundTasks,
    service: ExportService = Depends(get_export_service),
):
    """Package selected export videos into a single downloadable ZIP archive."""
    try:
        zip_path, filename = service.create_exports_zip(project_id, payload.export_ids)
        background_tasks.add_task(_cleanup_temp_file, zip_path)
        return FileResponse(
            path=str(zip_path),
            filename=filename,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except StorageQuotaExceededError as exc:
        raise HTTPException(status_code=507, detail=str(exc))
    except Exception as exc:
        logger.error("Failed to generate exports ZIP archive: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.delete("/{export_id}")
def delete_export(
    project_id: str,
    export_id: str,
    service: ExportService = Depends(get_export_service),
):
    """Delete an export record and its output video file."""
    try:
        res = service.delete_export(project_id=project_id, export_id=export_id)
        return res
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))


# -----------------------------------------------------------------------------
# Video Streaming with HTTP 206 Partial Content
# -----------------------------------------------------------------------------

@router.get("/{export_id}/video")
def stream_export_video(
    project_id: str,
    export_id: str,
    request: Request,
    service: ExportService = Depends(get_export_service),
):
    """Stream rendered export MP4 video with HTTP 206 byte-range seeking support."""
    try:
        exp = service.get_export(project_id=project_id, export_id=export_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    if not exp.output_path:
        raise HTTPException(status_code=404, detail="Export video has not been rendered yet.")

    raw_path = Path(exp.output_path)
    storage_root = service.settings.storage_root.resolve()
    if raw_path.is_absolute():
        video_path = raw_path.resolve()
    else:
        video_path = (storage_root / "exports" / project_id / raw_path).resolve()

    if not video_path.is_relative_to(storage_root):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: export path is outside allowed storage root.",
        )
    if not video_path.exists():
        raise HTTPException(status_code=404, detail=f"Export video file missing from disk: {video_path.name}")

    file_size = video_path.stat().st_size
    range_header = request.headers.get("range")

    if not range_header:
        return FileResponse(
            str(video_path),
            media_type="video/mp4",
            filename=video_path.name,
            headers={"Accept-Ranges": "bytes", "Content-Length": str(file_size)},
        )

    # Parse byte range: "bytes=start-end"
    try:
        units, range_val = range_header.split("=")
        if units.strip() != "bytes":
            raise ValueError()
        start_str, end_str = range_val.split("-")
        start = int(start_str) if start_str else 0
        end = int(end_str) if end_str else file_size - 1
        end = min(end, file_size - 1)
        content_length = end - start + 1
    except Exception:
        raise HTTPException(status_code=416, detail="Requested range not satisfiable")

    def iter_bytes():
        with open(video_path, "rb") as f:
            f.seek(start)
            remaining = content_length
            chunk_size = 1024 * 64
            while remaining > 0:
                read_len = min(remaining, chunk_size)
                data = f.read(read_len)
                if not data:
                    break
                remaining -= len(data)
                yield data

    return StreamingResponse(
        iter_bytes(),
        status_code=status.HTTP_206_PARTIAL_CONTENT,
        media_type="video/mp4",
        headers={
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(content_length),
        },
    )


# -----------------------------------------------------------------------------
# Direct Download Endpoint
# -----------------------------------------------------------------------------

@router.get("/{export_id}/download")
def download_export_video(
    project_id: str,
    export_id: str,
    service: ExportService = Depends(get_export_service),
):
    """Download the rendered export MP4 file as an attachment."""
    try:
        exp = service.get_export(project_id=project_id, export_id=export_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    if not exp.output_path:
        raise HTTPException(status_code=404, detail="Export video has not been rendered yet.")

    raw_path = Path(exp.output_path)
    storage_root = service.settings.storage_root.resolve()
    if raw_path.is_absolute():
        video_path = raw_path.resolve()
    else:
        video_path = (storage_root / "exports" / project_id / raw_path).resolve()

    if not video_path.is_relative_to(storage_root):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: export path is outside allowed storage root.",
        )
    if not video_path.exists():
        raise HTTPException(status_code=404, detail=f"Export video file missing from disk: {video_path.name}")

    title_source = exp.title or video_path.stem
    clean_title = re.sub(r'[^\w\s-]', '', title_source).strip()
    clean_title = re.sub(r'[-\s]+', '-', clean_title)
    if not clean_title:
        clean_title = f"Short_{export_id[-6:]}"
    filename = f"{clean_title}.mp4"
    return FileResponse(
        path=str(video_path),
        media_type="video/mp4",
        filename=filename,
    )


# -----------------------------------------------------------------------------
# Global Cross-Project Exports Endpoints
# -----------------------------------------------------------------------------

global_exports_router = APIRouter(prefix="/exports", tags=["exports-and-rendering"])


@global_exports_router.post("/bulk-download-info", response_model=BulkExportDownloadInfoResponse)
def get_cross_project_bulk_download_info(
    payload: BulkExportDownloadInfoRequest,
    service: ExportService = Depends(get_export_service),
) -> BulkExportDownloadInfoResponse:
    """Inspect availability, disk presence, and size of selected exports across any projects before packaging download."""
    res = service.get_cross_project_bulk_download_info(export_ids=payload.export_ids)
    return BulkExportDownloadInfoResponse(**res)


@global_exports_router.post("/download-zip")
def download_cross_project_exports_zip(
    payload: BulkExportDownloadRequest,
    background_tasks: BackgroundTasks,
    service: ExportService = Depends(get_export_service),
):
    """Package selected export videos across projects into a single downloadable ZIP archive."""
    try:
        zip_path, filename = service.create_cross_project_exports_zip(payload.export_ids)
        background_tasks.add_task(_cleanup_temp_file, zip_path)
        return FileResponse(
            path=str(zip_path),
            filename=filename,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except StorageQuotaExceededError as exc:
        raise HTTPException(status_code=507, detail=str(exc))
    except Exception as exc:
        logger.error("Failed to generate cross-project exports ZIP archive: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))

