"""Persistent server-side batch orchestrator for multi-video Creative Style generation (ZE-18.5).

Reuses the existing SQLite `jobs` table (`job_type='style_batch_generate'`) so generating
1–100 diverse videos survives browser refreshes/navigation without losing item #2..#100.
Each item enforces the ZE-17.4 Jaccard (<=0.60) & >=2 clip-difference diversity gate and
optionally queues its own `timeline_render` job via TimelineRenderer.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.models.timeline import TimelineRenderRequest
from app.services.creative_style_planner import CoreStylePlannerService, CreativeGenerateRequest
from app.services.jobs import register_live_worker, unregister_live_worker, wait_if_paused
from app.services.timeline_renderer import TimelineRenderer

logger = logging.getLogger("zezedit.creative_batch")

BATCH_JOB_TYPE = "style_batch_generate"


class CreativeBatchRequest(BaseModel):
    request: CreativeGenerateRequest
    output_count: int = Field(default=1, ge=1, le=100)
    auto_render: bool = True
    render_preset_id: str = "shorts_reels_9_16"
    target_aspect_ratio: str = "9:16"


class CreativeBatchItemStatus(BaseModel):
    index: int
    status: str  # "completed" | "failed"
    plan_id: Optional[str] = None
    timeline_id: Optional[str] = None
    render_job_id: Optional[str] = None
    title: Optional[str] = None
    music_track_id: Optional[str] = None
    diversity_info: Optional[Dict[str, Any]] = None
    error: Optional[str] = None


class CreativeBatchStatusResponse(BaseModel):
    batch_job_id: str
    project_id: Optional[str] = None
    status: str  # "queued" | "running" | "completed" | "partial_failed" | "failed"
    progress_pct: float = 0.0
    current_stage: str = "queued"
    output_count: int = 1
    completed_count: int = 0
    queued_render_count: int = 0
    failed_count: int = 0
    items: List[CreativeBatchItemStatus] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    error_message: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class CreativeBatchService:
    """Runs persistent sequential 1–100 Creative Style generation batches on the server."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        db_path: Optional[Path] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.layout = StorageLayout.from_root(self.settings.storage_root)
        self.db_path = db_path or self.layout.db_file

    def _persist_state(
        self,
        batch_job_id: str,
        *,
        status: str,
        progress_pct: float,
        current_stage: str,
        metadata: Dict[str, Any],
        error_message: Optional[str] = None,
        completed: bool = False,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with sqlite_session(self.db_path) as conn:
            cur_row = conn.execute("SELECT status FROM jobs WHERE id = ?", (batch_job_id,)).fetchone()
            cur_status = str(cur_row[0]) if cur_row else status
            if cur_status in ("cancelled", "cancelling") and status not in ("cancelled", "cancelling"):
                return
            if cur_status == "paused" and status == "running":
                status = "paused"
            conn.execute(
                """
                UPDATE jobs
                SET status = ?,
                    progress_pct = ?,
                    current_stage = ?,
                    result_metadata_json = ?,
                    error_message = ?,
                    completed_at = CASE WHEN ? THEN ? ELSE completed_at END,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    status,
                    round(max(0.0, min(100.0, float(progress_pct))), 1),
                    current_stage,
                    json.dumps(metadata),
                    error_message,
                    1 if completed else 0,
                    now,
                    now,
                    batch_job_id,
                ),
            )
            conn.commit()

    def _assert_video_source_assets(self, media_asset_ids: List[str]) -> None:
        if not media_asset_ids:
            return
        placeholders = ",".join("?" for _ in media_asset_ids)
        with sqlite_session(self.db_path) as conn:
            rows = conn.execute(
                f"SELECT id, media_type, original_filename FROM media_assets WHERE id IN ({placeholders})",
                tuple(media_asset_ids),
            ).fetchall()
        for row in rows:
            mtype = str(row["media_type"] or "").strip().lower()
            if mtype and mtype != "video":
                fname = row["original_filename"] or row["id"]
                raise ValidationError(
                    f"Audio-only or non-video file '{fname}' cannot be used as the source for short video generation. "
                    "Please select an .mp4 or .mkv video file."
                )

    def submit_batch(self, batch_req: CreativeBatchRequest, *, run_sync: bool = False) -> CreativeBatchStatusResponse:
        self._assert_video_source_assets(batch_req.request.media_asset_ids)
        batch_job_id = f"job_batch_{uuid.uuid4().hex[:10]}"
        now = datetime.now(timezone.utc).isoformat()
        base = batch_req.request
        init_meta: Dict[str, Any] = {
            "output_count": int(batch_req.output_count),
            "completed_count": 0,
            "queued_render_count": 0,
            "failed_count": 0,
            "items": [],
        }
        primary_asset = base.media_asset_ids[0] if base.media_asset_ids else None

        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO jobs (
                    id, project_id, media_asset_id, parent_job_id, job_type, status, priority,
                    progress_pct, current_stage, worker_id, worker_pid, input_config_json,
                    result_metadata_json, error_message, retry_count, max_attempts,
                    created_at, started_at, completed_at, cancellation_requested_at,
                    cancelled_at, updated_at
                ) VALUES (?, ?, ?, NULL, ?, 'queued', 40, 0.0, 'queued', NULL, NULL, ?, ?, NULL, 0, 1, ?, NULL, NULL, NULL, NULL, ?)
                """,
                (
                    batch_job_id,
                    base.project_id,
                    primary_asset,
                    BATCH_JOB_TYPE,
                    batch_req.model_dump_json(),
                    json.dumps(init_meta),
                    now,
                    now,
                ),
            )
            conn.commit()

        if run_sync:
            self._run_batch(batch_job_id, batch_req)
            return self.get_batch_status(batch_job_id)

        threading.Thread(
            target=self._run_batch,
            args=(batch_job_id, batch_req),
            daemon=True,
            name=f"style_batch_{batch_job_id}",
        ).start()
        return self.get_batch_status(batch_job_id)

    def restart_batch(self, batch_job_id: str) -> CreativeBatchStatusResponse:
        """Restart an existing Creative Style batch job from saved input_config_json."""
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT input_config_json FROM jobs WHERE id = ? AND job_type = ?",
                (batch_job_id, BATCH_JOB_TYPE),
            ).fetchone()
        if not row or not row[0]:
            raise NotFoundError(f"Style batch job '{batch_job_id}' configuration not found for restart.")
        batch_req = CreativeBatchRequest.model_validate_json(str(row[0]))
        return self.submit_batch(batch_req)

    def _run_batch(self, batch_job_id: str, batch_req: CreativeBatchRequest) -> None:
        planner = CoreStylePlannerService(settings=self.settings, db_path=self.db_path)
        renderer = TimelineRenderer(settings=self.settings, db_path=self.db_path)
        base = batch_req.request
        count = int(batch_req.output_count)

        used_combos: List[List[Dict[str, Any]]] = [list(c) for c in (base.exclude_combos or [])]
        used_windows: List[Dict[str, Any]] = list(base.exclude_windows or [])
        used_music_ids: List[str] = list(base.exclude_music_track_ids or [])
        used_hook_ids: List[str] = list(base.exclude_music_hook_ids or [])
        items: List[Dict[str, Any]] = []
        completed_count = 0
        queued_render_count = 0
        failed_count = 0
        batch_warnings: List[str] = []
        now_start = datetime.now(timezone.utc).isoformat()

        # ZE-29.6: Honest capacity warning when requested batch duration exceeds unique available footage
        try:
            est_pool = planner._load_moment_pool(base.media_asset_ids)
            uniq_dur = sum(max(0.0, m.end_time - m.start_time) for m in est_pool)
            req_total_dur = float(base.target_duration_sec or 40.0) * count
            if uniq_dur > 0 and req_total_dur > uniq_dur:
                batch_warnings.append(
                    f"Requested {count} × {base.target_duration_sec:.0f}s ({req_total_dur:.0f}s) exceeds unique footage pool ({uniq_dur:.0f}s across {len(est_pool)} scenes); some clip reuse may occur."
                )
        except Exception as exc:
            logger.debug("Batch capacity check skipped: %s", exc)

        register_live_worker(batch_job_id)
        with sqlite_session(self.db_path) as conn:
            conn.execute(
                "UPDATE jobs SET status='running', started_at=?, current_stage=?, updated_at=? WHERE id=? AND status IN ('queued', 'running')",
                (now_start, f"Starting batch 1 of {count}...", now_start, batch_job_id),
            )
            conn.commit()

        try:
            for idx in range(count):
                if wait_if_paused(batch_job_id, self.db_path) != "running":
                    self._persist_state(
                        batch_job_id,
                        status="cancelled",
                        progress_pct=(idx / float(max(1, count))) * 100.0,
                        current_stage="Cancelled by user",
                        metadata={
                            "output_count": count,
                            "completed_count": completed_count,
                            "queued_render_count": queued_render_count,
                            "failed_count": failed_count,
                            "items": items,
                        },
                        error_message="Cancelled by user",
                        completed=True,
                    )
                    return
                stage = f"Generating diverse video {idx + 1} of {count}..."
                self._persist_state(
                    batch_job_id,
                    status="running",
                    progress_pct=(idx / float(max(1, count))) * 100.0,
                    current_stage=stage,
                    metadata={
                        "output_count": count,
                        "completed_count": completed_count,
                        "queued_render_count": queued_render_count,
                        "failed_count": failed_count,
                        "items": items,
                    },
                )
                try:
                    step_req = base.model_copy(
                        update={
                            "avoid_prior_segments": True,
                            "exclude_combos": list(used_combos) if used_combos else [],
                            "exclude_windows": list(used_windows) if used_windows else [],
                            "exclude_music_track_ids": list(used_music_ids) if used_music_ids else [],
                            "exclude_music_hook_ids": list(used_hook_ids) if used_hook_ids else [],
                            "batch_index": idx,
                            "compile_timeline": True if batch_req.auto_render else base.compile_timeline,
                            "save_to_db": True,
                        }
                    )
                    res = planner.generate(step_req)
                    if res.matched_music and res.matched_music.track_id:
                        used_music_ids.append(res.matched_music.track_id)
                    if res.matched_music and res.matched_music.hook_id:
                        used_hook_ids.append(res.matched_music.hook_id)

                    this_combo: List[Dict[str, Any]] = []
                    for seg in res.plan.segments or []:
                        if seg.track_slot == "secondary":
                            continue
                        w = {
                            "source_media_id": seg.source_media_id,
                            "source_in": float(seg.source_in),
                            "source_out": float(seg.source_out),
                        }
                        this_combo.append(w)
                        used_windows.append(w)
                    if this_combo:
                        used_combos.append(this_combo)
                        if len(used_combos) > 100:
                            used_combos.pop(0)

                    render_job_id: Optional[str] = None
                    if batch_req.auto_render and res.plan.timeline_id:
                        r_title = f"{res.plan.title} (#{idx + 1})" if count > 1 else res.plan.title
                        r_out = renderer.submit_timeline_render(
                            base.project_id,
                            res.plan.timeline_id,
                            TimelineRenderRequest(
                                preset_id=batch_req.render_preset_id,
                                title=r_title,
                                include_audio=True,
                                target_aspect_ratio=batch_req.target_aspect_ratio,
                            ),
                            parent_job_id=batch_job_id,
                        )
                        render_job_id = str(r_out.get("job_id") or r_out.get("id") or "") or None
                        queued_render_count += 1
                        # Serialize multi-video renders on CPU so parallel FFmpeg encodes never starve each other or trip stalled_timeout
                        if count > 1 and render_job_id and idx < count - 1:
                            self._wait_for_render_slot(batch_job_id, render_job_id, idx, count, completed_count, queued_render_count, failed_count, items)

                    completed_count += 1
                    items.append(
                        {
                            "index": idx,
                            "status": "completed",
                            "plan_id": res.plan.id,
                            "timeline_id": res.plan.timeline_id,
                            "render_job_id": render_job_id,
                            "title": f"{res.plan.title} (#{idx + 1})" if count > 1 else res.plan.title,
                            "music_track_id": res.matched_music.track_id if res.matched_music else res.plan.music_track_id,
                            "diversity_info": res.diversity_info,
                            "error": None,
                        }
                    )
                except Exception as item_exc:
                    logger.exception("Batch %s item %d/%d failed: %s", batch_job_id, idx + 1, count, item_exc)
                    failed_count += 1
                    items.append(
                        {
                            "index": idx,
                            "status": "failed",
                            "plan_id": None,
                            "timeline_id": None,
                            "render_job_id": None,
                            "title": None,
                            "music_track_id": None,
                            "diversity_info": None,
                            "error": str(item_exc)[:300],
                        }
                    )

                self._persist_state(
                    batch_job_id,
                    status="running",
                    progress_pct=((idx + 1) / float(max(1, count))) * 100.0,
                    current_stage=f"Completed {completed_count}/{count} ({failed_count} failed)",
                    metadata={
                        "output_count": count,
                        "completed_count": completed_count,
                        "queued_render_count": queued_render_count,
                        "failed_count": failed_count,
                        "items": items,
                    },
                )

            # Note: jobs table constraint may only allow standard statuses; keep 'completed' / 'failed' cleanly
            # while recording partial_failed info in result_metadata_json
            db_status = "failed" if (completed_count == 0 and failed_count > 0) else "completed"
            summary_stage = (
                f"Done: {completed_count}/{count} generated"
                + (f", {queued_render_count} render(s) queued" if batch_req.auto_render else "")
                + (f", {failed_count} failed" if failed_count else "")
            )
            self._persist_state(
                batch_job_id,
                status=db_status,
                progress_pct=100.0,
                current_stage=summary_stage,
                metadata={
                    "output_count": count,
                    "completed_count": completed_count,
                    "queued_render_count": queued_render_count,
                    "failed_count": failed_count,
                    "partial_failed": bool(completed_count > 0 and failed_count > 0),
                    "items": items,
                    "warnings": batch_warnings,
                },
                error_message=(f"{failed_count} of {count} item(s) failed." if failed_count > 0 else None),
                completed=True,
            )
        except Exception as fatal_exc:
            logger.exception("Batch %s crashed: %s", batch_job_id, fatal_exc)
            self._persist_state(
                batch_job_id,
                status="failed",
                progress_pct=100.0,
                current_stage="Batch failed",
                metadata={
                    "output_count": count,
                    "completed_count": completed_count,
                    "queued_render_count": queued_render_count,
                    "failed_count": failed_count,
                    "items": items,
                },
                error_message=str(fatal_exc)[:400],
                completed=True,
            )
        finally:
            unregister_live_worker(batch_job_id)

    def _row_to_response(self, row: sqlite3.Row) -> CreativeBatchStatusResponse:
        raw_meta = row["result_metadata_json"]
        meta = json.loads(raw_meta) if raw_meta else {}
        status = str(row["status"] or "queued")
        if status == "completed" and meta.get("partial_failed"):
            status = "partial_failed"
        items = [CreativeBatchItemStatus.model_validate(it) for it in (meta.get("items") or [])]
        return CreativeBatchStatusResponse(
            batch_job_id=str(row["id"]),
            project_id=row["project_id"],
            status=status,
            progress_pct=float(row["progress_pct"] or 0.0),
            current_stage=str(row["current_stage"] or status),
            output_count=int(meta.get("output_count", 1)),
            completed_count=int(meta.get("completed_count", 0)),
            queued_render_count=int(meta.get("queued_render_count", 0)),
            failed_count=int(meta.get("failed_count", 0)),
            items=items,
            warnings=list(meta.get("warnings") or []),
            error_message=row["error_message"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def _wait_for_render_slot(
        self,
        batch_job_id: str,
        render_job_id: str,
        idx: int,
        count: int,
        completed_count: int,
        queued_render_count: int,
        failed_count: int,
        items: List[Dict[str, Any]],
        max_wait_sec: float = 600.0,
    ) -> None:
        """Wait for the active FFmpeg render job to finish before spawning the next one on CPU."""
        deadline = time.time() + max_wait_sec
        while time.time() < deadline:
            t_check_start = time.time()
            wait_res = wait_if_paused(batch_job_id, self.db_path)
            paused_elapsed = max(0.0, time.time() - t_check_start)
            if paused_elapsed > 0.3:
                deadline += paused_elapsed
            if wait_res != "running":
                return
            try:
                with sqlite_session(self.db_path) as conn:
                    row = conn.execute(
                        "SELECT status FROM jobs WHERE id = ?",
                        (render_job_id,),
                    ).fetchone()
                if not row or row[0] in ("completed", "failed", "cancelled"):
                    return
            except Exception:
                return
            self._persist_state(
                batch_job_id,
                status="running",
                progress_pct=((idx + 0.5) / float(max(1, count))) * 100.0,
                current_stage=f"Rendering video {idx + 1} of {count}...",
                metadata={
                    "output_count": count,
                    "completed_count": completed_count,
                    "queued_render_count": queued_render_count,
                    "failed_count": failed_count,
                    "items": items,
                },
            )
            time.sleep(1.0)

    def get_batch_status(self, batch_job_id: str) -> CreativeBatchStatusResponse:
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM jobs WHERE id = ? AND job_type = ?",
                (batch_job_id, BATCH_JOB_TYPE),
            ).fetchone()
        if not row:
            raise NotFoundError(f"Style batch job '{batch_job_id}' not found.")
        return self._row_to_response(row)

    def list_batches(self, project_id: Optional[str] = None, limit: int = 20) -> List[CreativeBatchStatusResponse]:
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            if project_id:
                rows = conn.execute(
                    "SELECT * FROM jobs WHERE job_type = ? AND project_id = ? ORDER BY created_at DESC LIMIT ?",
                    (BATCH_JOB_TYPE, project_id, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM jobs WHERE job_type = ? ORDER BY created_at DESC LIMIT ?",
                    (BATCH_JOB_TYPE, int(limit)),
                ).fetchall()
        return [self._row_to_response(r) for r in rows]
