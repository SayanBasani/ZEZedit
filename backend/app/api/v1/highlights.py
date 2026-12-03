"""Highlight discovery and Shorts candidate review REST API endpoints."""

import json
import logging
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.errors import AppError, NotFoundError, ProcessingError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.services.highlight_discovery import HighlightDiscoveryEngine
from app.services.jobs import JobOrchestrator

logger = logging.getLogger("zezedit.api.highlights")

router = APIRouter(prefix="/projects/{project_id}", tags=["highlight-discovery"])


# --- Dependencies ---

def get_db_path(request: Request) -> Path:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    return layout.db_file


def get_discovery_engine(request: Request) -> HighlightDiscoveryEngine:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    return HighlightDiscoveryEngine(settings=settings, db_path=layout.db_file)


# --- Request & Response Schemas ---

class DiscoverHighlightsRequest(BaseModel):
    analysis_run_id: Optional[str] = None
    creative_direction: str = Field(default="best_overall")
    aspect_ratio: str = Field(default="9:16")
    min_duration: Optional[float] = Field(default=None)
    max_duration: Optional[float] = Field(default=None)
    target_clip_count: Optional[int] = Field(default=None)
    duration_preference: str = Field(default="ai_best_duration")
    novelty_mode: str = Field(default="strict")
    generation_type: Optional[str] = None
    use_ai_explanations: bool = Field(default=True)
    run_synchronously: bool = Field(default=True)
    selected_scene_ids: Optional[List[str]] = None
    excluded_scene_ids: Optional[List[str]] = None
    auto_render: bool = Field(default=True)
    tracking_mode: Optional[str] = Field(default="saliency")
    force_rediscovery: Optional[bool] = Field(default=None)
    custom_weights: Optional[Dict[str, float]] = None
    min_score: float = Field(default=0.0)
    min_separation_seconds: float = Field(default=0.0)


class UpdateCandidateRequest(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    hook: Optional[str] = None
    category: Optional[str] = None
    start_time: Optional[float] = None
    end_time: Optional[float] = None


class BulkReviewRequest(BaseModel):
    candidate_ids: List[str]
    action: str = Field(description="'approve', 'reject', or 'restore'")
    rejection_reason: Optional[str] = None


class CandidateResponse(BaseModel):
    id: str
    project_id: str
    media_asset_id: str
    analysis_run_id: str
    job_id: Optional[str] = None
    generation_run_id: Optional[str] = None
    creative_direction: Optional[str] = "best_overall"
    start_time: float
    end_time: float
    duration: float
    suggested_start_time: float
    suggested_end_time: float
    is_user_modified: bool
    title: str
    suggested_title: str
    description: str
    category: str
    secondary_categories: List[str] = Field(default_factory=list)
    quality_score: float
    rank_position: Optional[int] = None
    evidence_coverage: float = 1.0
    signal_scores: Dict[str, float] = Field(default_factory=dict)
    generation_reason: Optional[str] = None
    transcript_excerpt: Optional[str] = None
    natural_boundary_confidence: Optional[float] = 1.0
    score_breakdown: Dict[str, Any] = Field(default_factory=dict)
    gate_results: Dict[str, Any] = Field(default_factory=dict)
    warnings: List[str] = Field(default_factory=list)
    missing_evidence: List[str] = Field(default_factory=list)
    review_status: str
    rejection_reason: Optional[str] = None
    transcript_references: List[str] = Field(default_factory=list)
    scene_references: List[str] = Field(default_factory=list)
    visual_evidence: List[Dict[str, Any]] = Field(default_factory=list)
    audio_evidence: List[Dict[str, Any]] = Field(default_factory=list)
    ai_explanation: Dict[str, Any] = Field(default_factory=dict)
    alternative_of_candidate_id: Optional[str] = None
    overlap_group_id: Optional[str] = None
    scoring_version: str
    queued_for_render: bool
    created_at: str
    updated_at: str


class CandidateGenerationRunResponse(BaseModel):
    id: str
    project_id: str
    media_asset_id: str
    analysis_run_id: str
    job_id: Optional[str] = None
    creative_direction: str
    aspect_ratio: str
    requested_count: int
    min_duration: float
    max_duration: float
    status: str
    candidates_discovered: int
    candidates_selected: int
    candidates_rejected: int
    novelty_exclusions: int
    score_weights: Dict[str, float] = Field(default_factory=dict)
    min_score: float = 0.0
    min_separation_seconds: float = 0.0
    source_signature: Optional[str] = None
    error_message: Optional[str] = None
    warnings: List[str] = Field(default_factory=list)
    generation_type: Optional[str] = "initial"
    reused_analysis_run_id: Optional[str] = None
    duration_preference: Optional[str] = "ai_best_duration"
    is_novelty_exhausted: Optional[bool] = False
    created_at: str
    completed_at: Optional[str] = None


class NoveltyHistoryItem(BaseModel):
    id: str
    candidate_id: str
    start_time: float
    end_time: float
    duration: float
    creative_direction: str
    aspect_ratio: str
    score: float
    title: str
    created_at: str


class NoveltyHistoryResponse(BaseModel):
    media_asset_id: str
    total_clips_generated: int
    total_duration_covered: float
    history: List[NoveltyHistoryItem]


class HighlightsOverviewResponse(BaseModel):
    project_id: str
    total_candidates: int
    recommended_count: int
    needs_review_count: int
    approved_count: int
    rejected_count: int
    candidates: List[CandidateResponse]


# --- Helper Function ---

def _row_to_candidate_dict(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    d["is_user_modified"] = bool(d.get("is_user_modified", 0))
    d["queued_for_render"] = bool(d.get("queued_for_render", 0))
    d["rank_position"] = d.get("rank_position")
    d["evidence_coverage"] = float(d.get("evidence_coverage", 1.0) if d.get("evidence_coverage") is not None else 1.0)
    d["generation_reason"] = d.get("generation_reason")
    d["transcript_excerpt"] = d.get("transcript_excerpt")

    json_fields = [
        ("secondary_categories", "secondary_categories_json", []),
        ("score_breakdown", "score_breakdown_json", {}),
        ("gate_results", "gate_results_json", {}),
        ("warnings", "warnings_json", []),
        ("missing_evidence", "missing_evidence_json", []),
        ("signal_scores", "signal_scores_json", {}),
        ("transcript_references", "transcript_references_json", []),
        ("scene_references", "scene_references_json", []),
        ("visual_evidence", "visual_evidence_json", []),
        ("audio_evidence", "audio_evidence_json", []),
        ("ai_explanation", "ai_explanation_json", {}),
    ]

    for dest, src, default in json_fields:
        raw = d.get(src)
        try:
            d[dest] = json.loads(raw) if raw else default
        except Exception:
            d[dest] = default

    return d


def _run_discovery_background(
    engine: HighlightDiscoveryEngine,
    project_id: str,
    media_asset_id: str,
    job_id: str,
    payload: DiscoverHighlightsRequest,
    job_orchestrator: JobOrchestrator,
    db_path: Optional[Path] = None,
    settings: Optional[Any] = None,
):
    try:
        engine.discover_highlights(
            project_id=project_id,
            media_asset_id=media_asset_id,
            analysis_run_id=payload.analysis_run_id,
            job_id=job_id,
            creative_direction=payload.creative_direction,
            aspect_ratio=payload.aspect_ratio,
            min_duration=payload.min_duration or 12.0,
            max_duration=payload.max_duration or 60.0,
            target_clip_count=payload.target_clip_count,
            duration_preference=payload.duration_preference,
            novelty_mode=payload.novelty_mode,
            generation_type=payload.generation_type,
            use_ai_explanations=payload.use_ai_explanations,
            selected_scene_ids=payload.selected_scene_ids,
            excluded_scene_ids=payload.excluded_scene_ids,
            force_rediscovery=payload.force_rediscovery,
            custom_weights=payload.custom_weights,
            min_score=payload.min_score,
            min_separation_seconds=payload.min_separation_seconds,
        )
        if getattr(payload, "auto_render", True) and db_path:
            try:
                from app.services.export_service import ExportService
                from app.models.export import RenderExportRequest
                exp_svc = ExportService(settings=settings, db_path=db_path)
                preset_map = {
                    "9:16": "shorts_reels_9_16",
                    "1:1": "square_1_1",
                    "16:9": "landscape_16_9",
                    "4:5": "portrait_4_5",
                }
                target_preset = preset_map.get(payload.aspect_ratio, "shorts_reels_9_16")
                with sqlite_session(db_path) as conn:
                    conn.row_factory = sqlite3.Row
                    c_rows = conn.execute(
                        "SELECT id FROM shorts_candidates WHERE project_id = ? AND media_asset_id = ? AND job_id = ?",
                        (project_id, media_asset_id, job_id),
                    ).fetchall()
                    for cr in c_rows:
                        try:
                            exp_svc.submit_export_job(
                                project_id=project_id,
                                request=RenderExportRequest(
                                    candidate_id=cr["id"],
                                    preset_id=target_preset,
                                ),
                            )
                        except Exception as sub_err:
                            logger.warning("Could not auto-enqueue export render for %s: %s", cr["id"], sub_err)
                    try:
                        exp_svc.jobs.dispatch_queued_jobs()
                    except Exception as disp_err:
                        logger.warning("Queue dispatch after auto-render encountered error: %s", disp_err)
            except Exception as auto_err:
                logger.warning("Auto-render background pipeline submission encountered error: %s", auto_err)
        job_orchestrator.complete_job(job_id=job_id, result_summary={"status": "completed"})
    except Exception as exc:
        logger.exception("Candidate discovery background task failed: %s", exc)
        job_orchestrator.fail_job(job_id=job_id, error_message=str(exc))


# --- Endpoints ---

@router.post(
    "/media/{media_asset_id}/highlights/discover",
    response_model=List[CandidateResponse],
    status_code=status.HTTP_202_ACCEPTED,
)
def start_highlight_discovery(
    project_id: str,
    media_asset_id: str,
    payload: DiscoverHighlightsRequest,
    response: Response,
    background_tasks: BackgroundTasks,
    request: Request,
    engine: HighlightDiscoveryEngine = Depends(get_discovery_engine),
    db_path: Path = Depends(get_db_path),
):
    """Trigger AI Highlight Discovery for an analyzed media asset."""
    settings = None
    if request is not None and hasattr(request, "app"):
        settings = getattr(request.app.state, "settings", None)
    if settings is None:
        settings = get_settings()
    job_orchestrator = JobOrchestrator(settings=settings, db_path=db_path)

    # Validate asset existence and project isolation
    with sqlite_session(db_path) as conn:
        conn.row_factory = sqlite3.Row
        asset_row = conn.execute("SELECT id, project_id FROM media_assets WHERE id = ?", (media_asset_id,)).fetchone()
        if not asset_row:
            raise HTTPException(status_code=404, detail=f"Media asset '{media_asset_id}' not found.")
        if asset_row["project_id"] != project_id:
            raise HTTPException(status_code=403, detail=f"Media asset '{media_asset_id}' does not belong to project '{project_id}'.")

        # Verify completed video analysis run exists
        completed_analysis = conn.execute(
            "SELECT id FROM analysis_runs WHERE media_asset_id = ? AND status = 'completed'",
            (media_asset_id,),
        ).fetchone()
        if not completed_analysis:
            raise HTTPException(
                status_code=400,
                detail=f"No completed video analysis run found for asset '{media_asset_id}'. Please analyze the video first.",
            )

        # Check for existing active candidate_generation job for this media asset to prevent duplicate work
        existing_job = conn.execute(
            """
            SELECT id FROM jobs
            WHERE job_type = 'candidate_generation' AND project_id = ? AND status IN ('running', 'queued')
              AND (media_asset_id = ? OR input_config_json LIKE ?)
            ORDER BY created_at DESC LIMIT 1
            """,
            (project_id, media_asset_id, f'%"{media_asset_id}"%'),
        ).fetchone()

    if existing_job and not payload.run_synchronously:
        logger.info("Reusing existing active candidate_generation job %s for asset %s", existing_job[0], media_asset_id)
        if response is not None:
            response.headers["X-Job-Id"] = existing_job[0]
        return []

    # Always create a tracked job record in SQLite for operational visibility
    job = job_orchestrator.create_job(
        job_type="candidate_generation",
        project_id=project_id,
        priority=120,
        media_asset_id=media_asset_id,
        input_config={
            "media_asset_id": media_asset_id,
            "creative_direction": payload.creative_direction,
            "aspect_ratio": payload.aspect_ratio,
            "target_clip_count": payload.target_clip_count,
            "duration_preference": payload.duration_preference,
            "novelty_mode": payload.novelty_mode,
            "generation_type": payload.generation_type,
            "min_duration": payload.min_duration,
            "max_duration": payload.max_duration,
            "analysis_run_id": payload.analysis_run_id,
            "force_rediscovery": payload.force_rediscovery,
            "custom_weights": payload.custom_weights,
            "min_score": payload.min_score,
            "min_separation_seconds": payload.min_separation_seconds,
            "use_ai_explanations": payload.use_ai_explanations,
            "selected_scene_ids": payload.selected_scene_ids,
            "excluded_scene_ids": payload.excluded_scene_ids,
            "auto_render": payload.auto_render,
        },
    )
    if response is not None:
        response.headers["X-Job-Id"] = job.id

    if payload.run_synchronously:
        job_orchestrator.start_job(job.id, stage="loading_analysis")
        try:
            results = engine.discover_highlights(
                project_id=project_id,
                media_asset_id=media_asset_id,
                analysis_run_id=payload.analysis_run_id,
                job_id=job.id,
                creative_direction=payload.creative_direction,
                aspect_ratio=payload.aspect_ratio,
                min_duration=payload.min_duration or 12.0,
                max_duration=payload.max_duration or 60.0,
                target_clip_count=payload.target_clip_count,
                duration_preference=payload.duration_preference,
                novelty_mode=payload.novelty_mode,
                generation_type=payload.generation_type,
                use_ai_explanations=payload.use_ai_explanations,
                selected_scene_ids=payload.selected_scene_ids,
                excluded_scene_ids=payload.excluded_scene_ids,
                force_rediscovery=payload.force_rediscovery,
                custom_weights=payload.custom_weights,
                min_score=payload.min_score,
                min_separation_seconds=payload.min_separation_seconds,
            )
            if not results:
                job_orchestrator.complete_job(job.id, result_summary={"status": "completed", "count": 0})
                return []
            gen_run_id = results[0].get("generation_run_id")
            with sqlite_session(db_path) as conn:
                conn.row_factory = sqlite3.Row
                rows = conn.execute(
                    """
                    SELECT * FROM shorts_candidates
                    WHERE project_id = ? AND media_asset_id = ? AND generation_run_id = ?
                    ORDER BY CASE WHEN rank_position IS NOT NULL THEN rank_position ELSE 999999 END ASC, quality_score DESC, start_time ASC
                    """,
                    (project_id, media_asset_id, gen_run_id),
                ).fetchall()
                candidates_list = [_row_to_candidate_dict(r) for r in rows]
                if payload.auto_render and candidates_list:
                    try:
                        from app.services.export_service import ExportService
                        from app.models.export import RenderExportRequest
                        exp_svc = ExportService(settings=settings, db_path=db_path)
                        preset_map = {
                            "9:16": "shorts_reels_9_16",
                            "1:1": "square_1_1",
                            "16:9": "landscape_16_9",
                            "4:5": "portrait_4_5",
                        }
                        target_preset = preset_map.get(payload.aspect_ratio, "shorts_reels_9_16")
                        for c_item in candidates_list:
                            cid = c_item.get("id")
                            if cid:
                                try:
                                    sub_res = exp_svc.submit_export_job(
                                        project_id=project_id,
                                        request=RenderExportRequest(
                                            candidate_id=cid,
                                            preset_id=target_preset,
                                        ),
                                        auto_dispatch=not payload.run_synchronously,
                                    )
                                    if payload.run_synchronously and "job_id" in sub_res:
                                        exp_svc.execute_render_job(sub_res["job_id"])
                                    elif "job_id" in sub_res and background_tasks is not None:
                                        background_tasks.add_task(exp_svc.execute_render_job, sub_res["job_id"])
                                except Exception as sub_err:
                                    logger.warning("Could not auto-enqueue export render for %s: %s", cid, sub_err)
                        if not payload.run_synchronously:
                            try:
                                exp_svc.jobs.dispatch_queued_jobs()
                            except Exception as disp_err:
                                logger.warning("Queue dispatch after auto-render encountered error: %s", disp_err)
                    except Exception as auto_err:
                        logger.warning("Auto-render pipeline submission encountered error: %s", auto_err)
                job_orchestrator.complete_job(job.id, result_summary={"status": "completed", "count": len(candidates_list)})
                return candidates_list
        except Exception as exc:
            job_orchestrator.fail_job(job.id, str(exc))
            raise
    else:
        # Asynchronous background execution: dispatch immediately in background
        try:
            job_orchestrator.dispatch_queued_jobs()
        except Exception as disp_err:
            logger.warning("Immediate async dispatch for candidate_generation failed: %s", disp_err)
        return []


@router.get("/highlights", response_model=HighlightsOverviewResponse)
def get_project_highlights_overview(
    project_id: str,
    review_status: Optional[str] = Query(None, description="Filter by status: recommended, needs_review, approved, rejected"),
    category: Optional[str] = Query(None, description="Filter by category"),
    search: Optional[str] = Query(None, description="Search candidate title or text"),
    db_path: Path = Depends(get_db_path),
):
    """List all candidate clips across the project with aggregated count metrics."""
    with sqlite_session(db_path) as conn:
        conn.row_factory = sqlite3.Row

        # Calculate counts
        counts_rows = conn.execute(
            """
            SELECT review_status, COUNT(*) as cnt
            FROM shorts_candidates
            WHERE project_id = ?
            GROUP BY review_status
            """,
            (project_id,),
        ).fetchall()

        counts = {r["review_status"]: r["cnt"] for r in counts_rows}
        total = sum(counts.values())

        query = "SELECT * FROM shorts_candidates WHERE project_id = ?"
        params: List[Any] = [project_id]

        if review_status:
            query += " AND review_status = ?"
            params.append(review_status)

        if category:
            query += " AND category = ?"
            params.append(category)

        if search and search.strip():
            query += " AND (title LIKE ? OR description LIKE ?)"
            term = f"%{search.strip()}%"
            params.extend([term, term])

        query += " ORDER BY quality_score DESC"
        rows = conn.execute(query, tuple(params)).fetchall()

        candidates = [_row_to_candidate_dict(r) for r in rows]

        return HighlightsOverviewResponse(
            project_id=project_id,
            total_candidates=total,
            recommended_count=counts.get("recommended", 0),
            needs_review_count=counts.get("needs_review", 0),
            approved_count=counts.get("approved", 0),
            rejected_count=counts.get("rejected", 0),
            candidates=candidates,
        )


@router.post(
    "/media/{media_asset_id}/highlights/generate-more",
    response_model=List[CandidateResponse],
    status_code=status.HTTP_202_ACCEPTED,
)
def generate_more_highlights(
    project_id: str,
    media_asset_id: str,
    payload: DiscoverHighlightsRequest,
    response: Response,
    background_tasks: BackgroundTasks,
    request: Request,
    engine: HighlightDiscoveryEngine = Depends(get_discovery_engine),
    db_path: Path = Depends(get_db_path),
):
    """Explicitly generate another batch of non-repeating candidates using the persistent novelty ledger."""
    if not payload.generation_type:
        payload.generation_type = "generate_more"
    return start_highlight_discovery(
        project_id=project_id,
        media_asset_id=media_asset_id,
        payload=payload,
        response=response,
        background_tasks=background_tasks,
        request=request,
        engine=engine,
        db_path=db_path,
    )


@router.get(
    "/media/{media_asset_id}/highlights/runs",
    response_model=List[CandidateGenerationRunResponse],
)
def list_candidate_generation_runs(
    project_id: str,
    media_asset_id: str,
    db_path: Path = Depends(get_db_path),
):
    """List all candidate discovery generation runs for an asset."""
    with sqlite_session(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT * FROM candidate_generation_runs
            WHERE project_id = ? AND media_asset_id = ?
            ORDER BY created_at DESC
            """,
            (project_id, media_asset_id),
        ).fetchall()
        runs: List[CandidateGenerationRunResponse] = []
        for r in rows:
            d = dict(r)
            try:
                d["warnings"] = json.loads(d.get("warnings_json") or "[]")
            except Exception:
                d["warnings"] = []
            try:
                d["score_weights"] = json.loads(d.get("score_weights_json") or "{}")
            except Exception:
                d["score_weights"] = {}
            d["is_novelty_exhausted"] = bool(d.get("is_novelty_exhausted", 0))
            runs.append(CandidateGenerationRunResponse(**d))
        return runs


@router.get(
    "/media/{media_asset_id}/highlights/runs/{run_id}",
    response_model=CandidateGenerationRunResponse,
)
def get_candidate_generation_run(
    project_id: str,
    media_asset_id: str,
    run_id: str,
    db_path: Path = Depends(get_db_path),
):
    """Retrieve details and statistics for a specific candidate generation run."""
    with sqlite_session(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT * FROM candidate_generation_runs
            WHERE id = ? AND project_id = ? AND media_asset_id = ?
            """,
            (run_id, project_id, media_asset_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Generation run '{run_id}' not found.")
        d = dict(row)
        try:
            d["warnings"] = json.loads(d.get("warnings_json") or "[]")
        except Exception:
            d["warnings"] = []
        try:
            d["score_weights"] = json.loads(d.get("score_weights_json") or "{}")
        except Exception:
            d["score_weights"] = {}
        d["is_novelty_exhausted"] = bool(d.get("is_novelty_exhausted", 0))
        return CandidateGenerationRunResponse(**d)


@router.get(
    "/media/{media_asset_id}/highlights/history",
    response_model=NoveltyHistoryResponse,
)
def get_candidate_novelty_history(
    project_id: str,
    media_asset_id: str,
    db_path: Path = Depends(get_db_path),
):
    """Retrieve persistent novelty ledger and interval history for an asset."""
    with sqlite_session(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT * FROM media_generated_clips_history
            WHERE project_id = ? AND media_asset_id = ?
            ORDER BY created_at ASC
            """,
            (project_id, media_asset_id),
        ).fetchall()
        items = [NoveltyHistoryItem(**dict(r)) for r in rows]
        total_duration = sum(item.duration for item in items)
        return NoveltyHistoryResponse(
            media_asset_id=media_asset_id,
            total_clips_generated=len(items),
            total_duration_covered=round(total_duration, 2),
            history=items,
        )


@router.get("/media/{media_asset_id}/highlights/recommendations", response_model=List[CandidateResponse])
def get_media_recommendations(
    project_id: str,
    media_asset_id: str,
    limit: Optional[int] = Query(None, ge=1, le=100),
    offset: int = Query(0, ge=0),
    min_score: Optional[float] = Query(None, ge=0.0, le=100.0),
    db_path: Path = Depends(get_db_path),
):
    """Retrieve ranked highlight recommendations for a media asset."""
    with sqlite_session(db_path) as conn:
        conn.row_factory = sqlite3.Row
        asset = conn.execute("SELECT id, project_id FROM media_assets WHERE id = ?", (media_asset_id,)).fetchone()
        if not asset:
            raise HTTPException(status_code=404, detail=f"Media asset '{media_asset_id}' not found.")
        if asset["project_id"] != project_id:
            raise HTTPException(status_code=403, detail=f"Media asset '{media_asset_id}' does not belong to project '{project_id}'.")

        query = """
            SELECT * FROM shorts_candidates
            WHERE project_id = ? AND media_asset_id = ?
              AND review_status IN ('recommended', 'approved')
        """
        params: List[Any] = [project_id, media_asset_id]
        if min_score is not None:
            query += " AND quality_score >= ?"
            params.append(min_score)

        query += " ORDER BY CASE WHEN rank_position IS NOT NULL THEN rank_position ELSE 999999 END ASC, quality_score DESC, start_time ASC"
        if limit:
            query += " LIMIT ? OFFSET ?"
            params.extend([limit, offset])

        rows = conn.execute(query, tuple(params)).fetchall()
        return [_row_to_candidate_dict(r) for r in rows]


@router.get("/media/{media_asset_id}/highlights", response_model=List[CandidateResponse])
def list_media_candidates(
    project_id: str,
    media_asset_id: str,
    generation_run_id: Optional[str] = Query(None, description="Filter candidates by generation run ID"),
    review_status: Optional[str] = Query(None),
    limit: Optional[int] = Query(None, ge=1, le=500),
    offset: int = Query(0, ge=0),
    min_score: Optional[float] = Query(None, ge=0.0, le=100.0),
    min_duration: Optional[float] = Query(None, ge=0.0),
    max_duration: Optional[float] = Query(None, ge=0.0),
    category: Optional[str] = Query(None),
    sort_by: Optional[str] = Query("rank", pattern="^(rank|score|duration|start_time)$"),
    order: Optional[str] = Query("asc", pattern="^(asc|desc)$"),
    db_path: Path = Depends(get_db_path),
):
    """List highlight candidates for a specific media asset with rich filtering, pagination, and sorting."""
    with sqlite_session(db_path) as conn:
        conn.row_factory = sqlite3.Row
        asset = conn.execute("SELECT id, project_id FROM media_assets WHERE id = ?", (media_asset_id,)).fetchone()
        if not asset:
            raise HTTPException(status_code=404, detail=f"Media asset '{media_asset_id}' not found.")
        if asset["project_id"] != project_id:
            raise HTTPException(status_code=403, detail=f"Media asset '{media_asset_id}' does not belong to project '{project_id}'.")

        query = "SELECT * FROM shorts_candidates WHERE project_id = ? AND media_asset_id = ?"
        params: List[Any] = [project_id, media_asset_id]

        if generation_run_id:
            query += " AND generation_run_id = ?"
            params.append(generation_run_id)

        if review_status:
            query += " AND review_status = ?"
            params.append(review_status)

        if min_score is not None:
            query += " AND quality_score >= ?"
            params.append(min_score)

        if min_duration is not None:
            query += " AND duration >= ?"
            params.append(min_duration)

        if max_duration is not None:
            query += " AND duration <= ?"
            params.append(max_duration)

        if category:
            query += " AND category = ?"
            params.append(category)

        order_dir = "ASC" if order.lower() == "asc" else "DESC"
        if sort_by == "rank":
            query += f" ORDER BY CASE WHEN rank_position IS NOT NULL THEN rank_position ELSE 999999 END {order_dir}, quality_score DESC"
        elif sort_by == "score":
            query += f" ORDER BY quality_score {order_dir}"
        elif sort_by == "duration":
            query += f" ORDER BY duration {order_dir}"
        elif sort_by == "start_time":
            query += f" ORDER BY start_time {order_dir}"
        else:
            query += " ORDER BY quality_score DESC"

        if limit is not None:
            query += " LIMIT ? OFFSET ?"
            params.extend([limit, offset])

        rows = conn.execute(query, tuple(params)).fetchall()
        return [_row_to_candidate_dict(r) for r in rows]


@router.get("/highlights/{candidate_id}", response_model=CandidateResponse)
def get_candidate_details(
    project_id: str,
    candidate_id: str,
    db_path: Path = Depends(get_db_path),
):
    """Retrieve full details, score breakdown, and evidence for a candidate."""
    with sqlite_session(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT * FROM shorts_candidates WHERE id = ? AND project_id = ?",
            (candidate_id, project_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Shorts candidate not found.")
        return _row_to_candidate_dict(row)


@router.patch("/highlights/{candidate_id}", response_model=CandidateResponse)
def update_candidate(
    project_id: str,
    candidate_id: str,
    payload: UpdateCandidateRequest,
    db_path: Path = Depends(get_db_path),
):
    """Update candidate title, description, category, or manual boundary adjustments."""
    with sqlite_session(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT c.*, m.duration_seconds as media_duration
            FROM shorts_candidates c
            JOIN media_assets m ON c.media_asset_id = m.id
            WHERE c.id = ? AND c.project_id = ?
            """,
            (candidate_id, project_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Shorts candidate not found.")

        media_duration = float(row["media_duration"] or 999999.0)
        start_t = payload.start_time if payload.start_time is not None else float(row["start_time"])
        end_t = payload.end_time if payload.end_time is not None else float(row["end_time"])

        # Boundary validation
        if start_t < 0.0 or start_t >= end_t:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid boundaries: start_time ({start_t}s) must be non-negative and less than end_time ({end_t}s).",
            )
        if end_t > media_duration + 0.1:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid boundary: end_time ({end_t}s) exceeds source media duration ({media_duration:.1f}s).",
            )

        duration = round(end_t - start_t, 3)
        title = payload.title.strip() if payload.title is not None else row["title"]
        description = payload.description.strip() if payload.description is not None else row["description"]
        category = payload.category.strip() if payload.category is not None else row["category"]
        is_user_modified = 1 if (
            payload.start_time is not None
            or payload.end_time is not None
            or payload.title is not None
            or payload.description is not None
            or payload.hook is not None
        ) else row["is_user_modified"]

        ai_exp_json = row["ai_explanation_json"]
        if payload.hook is not None:
            try:
                ai_exp = json.loads(ai_exp_json) if ai_exp_json else {}
            except Exception:
                ai_exp = {}
            ai_exp["hook"] = payload.hook.strip()
            ai_exp_json = json.dumps(ai_exp)

        conn.execute(
            """
            UPDATE shorts_candidates
            SET title = ?, description = ?, category = ?, start_time = ?, end_time = ?,
                duration = ?, is_user_modified = ?, ai_explanation_json = ?, updated_at = datetime('now')
            WHERE id = ? AND project_id = ?
            """,
            (title, description, category, start_t, end_t, duration, is_user_modified, ai_exp_json, candidate_id, project_id),
        )

        updated_row = conn.execute(
            "SELECT * FROM shorts_candidates WHERE id = ?",
            (candidate_id,),
        ).fetchone()
        return _row_to_candidate_dict(updated_row)


@router.delete("/highlights/{candidate_id}", status_code=status.HTTP_200_OK)
def delete_candidate(
    project_id: str,
    candidate_id: str,
    db_path: Path = Depends(get_db_path),
):
    """Delete a shorts candidate / script recipe record.
    
    Preserves source media, rendered exports, and novelty ledger history.
    """
    with sqlite_session(db_path) as conn:
        cand = conn.execute(
            "SELECT id FROM shorts_candidates WHERE id = ? AND project_id = ?",
            (candidate_id, project_id),
        ).fetchone()
        if not cand:
            raise HTTPException(status_code=404, detail="Shorts candidate script not found.")

        conn.execute(
            "DELETE FROM shorts_candidates WHERE id = ? AND project_id = ?",
            (candidate_id, project_id),
        )
        return {"status": "deleted", "candidate_id": candidate_id}


@router.post("/highlights/{candidate_id}/approve", response_model=CandidateResponse)
def approve_candidate(
    project_id: str,
    candidate_id: str,
    db_path: Path = Depends(get_db_path),
):
    """Approve a candidate for short video creation."""
    with sqlite_session(db_path) as conn:
        conn.row_factory = sqlite3.Row
        res = conn.execute(
            """
            UPDATE shorts_candidates
            SET review_status = 'approved', rejection_reason = NULL, updated_at = datetime('now')
            WHERE id = ? AND project_id = ?
            """,
            (candidate_id, project_id),
        )
        if res.rowcount == 0:
            raise HTTPException(status_code=404, detail="Candidate not found.")

        row = conn.execute("SELECT * FROM shorts_candidates WHERE id = ?", (candidate_id,)).fetchone()
        return _row_to_candidate_dict(row)


@router.post("/highlights/{candidate_id}/reject", response_model=CandidateResponse)
def reject_candidate(
    project_id: str,
    candidate_id: str,
    reason: Optional[str] = Query(None),
    db_path: Path = Depends(get_db_path),
):
    """Reject a candidate with documented reason."""
    with sqlite_session(db_path) as conn:
        conn.row_factory = sqlite3.Row
        res = conn.execute(
            """
            UPDATE shorts_candidates
            SET review_status = 'rejected', rejection_reason = ?, updated_at = datetime('now')
            WHERE id = ? AND project_id = ?
            """,
            (reason or "User marked as rejected during review", candidate_id, project_id),
        )
        if res.rowcount == 0:
            raise HTTPException(status_code=404, detail="Candidate not found.")

        row = conn.execute("SELECT * FROM shorts_candidates WHERE id = ?", (candidate_id,)).fetchone()
        return _row_to_candidate_dict(row)


@router.post("/highlights/{candidate_id}/restore", response_model=CandidateResponse)
def restore_candidate(
    project_id: str,
    candidate_id: str,
    db_path: Path = Depends(get_db_path),
):
    """Restore a rejected candidate back to recommended or needs_review."""
    with sqlite_session(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT quality_score FROM shorts_candidates WHERE id = ? AND project_id = ?", (candidate_id, project_id)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Candidate not found.")

        new_status = "recommended" if row["quality_score"] >= 60.0 else "needs_review"
        conn.execute(
            """
            UPDATE shorts_candidates
            SET review_status = ?, rejection_reason = NULL, updated_at = datetime('now')
            WHERE id = ? AND project_id = ?
            """,
            (new_status, candidate_id, project_id),
        )

        updated_row = conn.execute("SELECT * FROM shorts_candidates WHERE id = ?", (candidate_id,)).fetchone()
        return _row_to_candidate_dict(updated_row)


@router.post("/highlights/{candidate_id}/queue-render")
def toggle_queue_render(
    project_id: str,
    candidate_id: str,
    queued: bool = Query(True),
    db_path: Path = Depends(get_db_path),
):
    """Toggle candidate queued status for Milestone 8 rendering."""
    with sqlite_session(db_path) as conn:
        res = conn.execute(
            """
            UPDATE shorts_candidates
            SET queued_for_render = ?, updated_at = datetime('now')
            WHERE id = ? AND project_id = ?
            """,
            (1 if queued else 0, candidate_id, project_id),
        )
        if res.rowcount == 0:
            raise HTTPException(status_code=404, detail="Candidate not found.")
    return {"candidate_id": candidate_id, "queued_for_render": queued}


@router.get("/highlights/{candidate_id}/alternatives", response_model=List[CandidateResponse])
def get_candidate_alternatives(
    project_id: str,
    candidate_id: str,
    db_path: Path = Depends(get_db_path),
):
    """Get overlapping alternative cuts of the same moment."""
    with sqlite_session(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT overlap_group_id FROM shorts_candidates WHERE id = ? AND project_id = ?", (candidate_id, project_id)).fetchone()
        if not row or not row["overlap_group_id"]:
            return []

        group_id = row["overlap_group_id"]
        rows = conn.execute(
            """
            SELECT * FROM shorts_candidates
            WHERE project_id = ? AND overlap_group_id = ? AND id != ?
            ORDER BY quality_score DESC
            """,
            (project_id, group_id, candidate_id),
        ).fetchall()
        return [_row_to_candidate_dict(r) for r in rows]


@router.post("/highlights/bulk-review")
def bulk_review_candidates(
    project_id: str,
    payload: BulkReviewRequest,
    db_path: Path = Depends(get_db_path),
):
    """Bulk approve, reject, or restore multiple candidates."""
    if not payload.candidate_ids:
        return {"updated_count": 0, "action": payload.action}

    with sqlite_session(db_path) as conn:
        placeholders = ",".join("?" for _ in payload.candidate_ids)
        params: List[Any] = []

        if payload.action == "approve":
            sql = f"""
                UPDATE shorts_candidates
                SET review_status = 'approved', rejection_reason = NULL, updated_at = datetime('now')
                WHERE project_id = ? AND id IN ({placeholders})
            """
            params = [project_id] + payload.candidate_ids
        elif payload.action == "reject":
            reason = payload.rejection_reason or "Bulk rejected by user"
            sql = f"""
                UPDATE shorts_candidates
                SET review_status = 'rejected', rejection_reason = ?, updated_at = datetime('now')
                WHERE project_id = ? AND id IN ({placeholders})
            """
            params = [reason, project_id] + payload.candidate_ids
        elif payload.action == "restore":
            sql = f"""
                UPDATE shorts_candidates
                SET review_status = CASE WHEN quality_score >= 60.0 THEN 'recommended' ELSE 'needs_review' END,
                    rejection_reason = NULL, updated_at = datetime('now')
                WHERE project_id = ? AND id IN ({placeholders})
            """
            params = [project_id] + payload.candidate_ids
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported action '{payload.action}'.")

        res = conn.execute(sql, tuple(params))
        return {"updated_count": res.rowcount, "action": payload.action}


# --- Global Highlights Router (Asset-direct access) ---

global_highlights_router = APIRouter(tags=["highlights-global"])


@global_highlights_router.post(
    "/media/{media_asset_id}/highlights/discover",
    response_model=List[CandidateResponse],
    status_code=status.HTTP_202_ACCEPTED,
)
def global_start_highlight_discovery(
    media_asset_id: str,
    payload: DiscoverHighlightsRequest,
    response: Response,
    background_tasks: BackgroundTasks,
    request: Request,
    engine: HighlightDiscoveryEngine = Depends(get_discovery_engine),
    db_path: Path = Depends(get_db_path),
):
    """Global route to trigger AI Highlight Discovery resolving project automatically."""
    with sqlite_session(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT project_id FROM media_assets WHERE id = ?", (media_asset_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Media asset '{media_asset_id}' not found.")
        project_id = row["project_id"]

    return start_highlight_discovery(
        project_id=project_id,
        media_asset_id=media_asset_id,
        payload=payload,
        response=response,
        background_tasks=background_tasks,
        request=request,
        engine=engine,
        db_path=db_path,
    )


@global_highlights_router.get(
    "/media/{media_asset_id}/highlights/recommendations",
    response_model=List[CandidateResponse],
)
def global_get_media_recommendations(
    media_asset_id: str,
    limit: Optional[int] = Query(None, ge=1, le=100),
    offset: int = Query(0, ge=0),
    min_score: Optional[float] = Query(None, ge=0.0, le=100.0),
    db_path: Path = Depends(get_db_path),
):
    """Global route to get recommendations for a media asset."""
    with sqlite_session(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT project_id FROM media_assets WHERE id = ?", (media_asset_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Media asset '{media_asset_id}' not found.")
        project_id = row["project_id"]

    return get_media_recommendations(
        project_id=project_id,
        media_asset_id=media_asset_id,
        limit=limit,
        offset=offset,
        min_score=min_score,
        db_path=db_path,
    )


@global_highlights_router.get(
    "/media/{media_asset_id}/highlights",
    response_model=List[CandidateResponse],
)
def global_list_media_candidates(
    media_asset_id: str,
    generation_run_id: Optional[str] = Query(None),
    review_status: Optional[str] = Query(None),
    limit: Optional[int] = Query(None, ge=1, le=500),
    offset: int = Query(0, ge=0),
    min_score: Optional[float] = Query(None, ge=0.0, le=100.0),
    min_duration: Optional[float] = Query(None, ge=0.0),
    max_duration: Optional[float] = Query(None, ge=0.0),
    category: Optional[str] = Query(None),
    sort_by: Optional[str] = Query("rank", pattern="^(rank|score|duration|start_time)$"),
    order: Optional[str] = Query("asc", pattern="^(asc|desc)$"),
    db_path: Path = Depends(get_db_path),
):
    """Global route to list candidates for a media asset."""
    with sqlite_session(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT project_id FROM media_assets WHERE id = ?", (media_asset_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Media asset '{media_asset_id}' not found.")
        project_id = row["project_id"]

    return list_media_candidates(
        project_id=project_id,
        media_asset_id=media_asset_id,
        generation_run_id=generation_run_id,
        review_status=review_status,
        limit=limit,
        offset=offset,
        min_score=min_score,
        min_duration=min_duration,
        max_duration=max_duration,
        category=category,
        sort_by=sort_by,
        order=order,
        db_path=db_path,
    )
