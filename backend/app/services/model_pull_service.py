"""Asynchronous, non-blocking Ollama model pull engine with live progress tracking (BUG-08A-8)."""

import asyncio
import json
import logging
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from app.core.config import Settings
from app.db.connection import sqlite_session
from app.schemas.core import ModelPullProgress
from app.services.jobs import JobOrchestrator

logger = logging.getLogger("zezedit.model_pull")


class ModelPullService:
    """Manages asynchronous background downloads of Ollama models without blocking HTTP requests."""

    _instance: Optional["ModelPullService"] = None
    _lock = threading.RLock()

    def __init__(self, settings: Settings, db_path: Path) -> None:
        self.settings = settings
        self.db_path = db_path
        self.orchestrator = JobOrchestrator(settings=settings, db_path=db_path)
        self._active_tasks: Dict[str, asyncio.Task] = {}
        self._cancel_flags: Dict[str, bool] = {}
        self._live_progress: Dict[str, ModelPullProgress] = {}

    @classmethod
    def get_instance(cls, settings: Settings, db_path: Path) -> "ModelPullService":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls(settings, db_path)
            return cls._instance

    def submit_pull(self, model_name: str, base_url: Optional[str] = None) -> ModelPullProgress:
        """Validate, register persistent job, and dispatch non-blocking background model pull."""
        normalized_name = model_name.strip()
        url = (base_url or self.settings.ollama_base_url).rstrip("/")

        # Check for active duplicate pull
        with self._lock:
            for job_id, prog in self._live_progress.items():
                if prog.model_name == normalized_name and prog.status in ("queued", "downloading", "verifying"):
                    logger.info("Found active pull for model '%s' (job %s)", normalized_name, job_id)
                    return prog

        job_id = f"job_pull_{uuid.uuid4().hex[:10]}"
        now_iso = datetime.now(timezone.utc).isoformat()

        # Create persistent job in SQLite
        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO jobs (
                    id, project_id, media_asset_id, parent_job_id, job_type, status, priority,
                    progress_pct, current_stage, worker_id, worker_pid, input_config_json,
                    result_metadata_json, error_message, retry_count, max_attempts,
                    created_at, started_at, completed_at, cancellation_requested_at,
                    cancelled_at, updated_at
                ) VALUES (?, NULL, NULL, NULL, 'model_pull', 'queued', 50, 0.0, 'queued', NULL, NULL, ?, NULL, NULL, 0, 1, ?, ?, NULL, NULL, NULL, ?)
                """,
                (
                    job_id,
                    json.dumps({"model_name": normalized_name, "ollama_base_url": url}),
                    now_iso,
                    now_iso,
                    now_iso,
                ),
            )

        init_progress = ModelPullProgress(
            job_id=job_id,
            model_name=normalized_name,
            status="queued",
            current_layer=None,
            downloaded_bytes=0,
            total_bytes=None,
            progress_pct=0.0,
            started_at=now_iso,
            updated_at=now_iso,
            error_message=None,
        )

        with self._lock:
            self._live_progress[job_id] = init_progress
            self._cancel_flags[job_id] = False

        # Dispatch background worker thread
        threading.Thread(
            target=self._run_async_worker,
            args=(job_id, normalized_name, url),
            daemon=True,
            name=f"ollama_pull_{job_id}",
        ).start()

        return init_progress

    def _run_async_worker(self, job_id: str, model_name: str, base_url: str) -> None:
        """Run asyncio pull stream inside dedicated worker thread."""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._execute_pull(job_id, model_name, base_url))
        finally:
            loop.close()

    async def _execute_pull(self, job_id: str, model_name: str, base_url: str) -> None:
        """Stream progress lines from Ollama POST /api/pull without holding client HTTP requests."""
        pull_url = f"{base_url}/api/pull"
        logger.info("Starting background pull for '%s' via %s (job %s)", model_name, pull_url, job_id)

        now_iso = datetime.now(timezone.utc).isoformat()
        cancel_early = False
        with self._lock:
            if self._cancel_flags.get(job_id, False):
                cancel_early = True
            elif job_id in self._live_progress:
                self._live_progress[job_id].status = "downloading"
                self._live_progress[job_id].updated_at = now_iso

        if cancel_early:
            self._finalize_job(job_id, status="cancelled", error="Cancelled by user.")
            return

        self._update_job_status(job_id, status="running", stage="connecting", pct=0.0)

        try:
            # Connect to Ollama streaming pull API
            async with httpx.AsyncClient(timeout=httpx.Timeout(connect=5.0, read=1800.0, write=5.0, pool=5.0)) as client:
                async with client.stream("POST", pull_url, json={"name": model_name, "stream": True}) as response:
                    if response.status_code != 200:
                        body_err = await response.aread()
                        err_text = body_err.decode("utf-8", errors="replace")[:300]
                        raise RuntimeError(f"Ollama returned HTTP {response.status_code}: {err_text}")

                    total_bytes_map: Dict[str, int] = {}
                    completed_bytes_map: Dict[str, int] = {}

                    async for line in response.aiter_lines():
                        if self._cancel_flags.get(job_id, False):
                            logger.info("Cancellation flag detected for job %s; stopping stream.", job_id)
                            break

                        line_str = line.strip()
                        if not line_str:
                            continue

                        try:
                            data = json.loads(line_str)
                        except json.JSONDecodeError:
                            continue

                        if "error" in data:
                            raise RuntimeError(data["error"])

                        current_status = str(data.get("status") or "")
                        digest = data.get("digest")
                        total = data.get("total")
                        completed = data.get("completed")

                        if digest and total is not None:
                            total_bytes_map[digest] = total
                        if digest and completed is not None:
                            completed_bytes_map[digest] = completed

                        agg_total = sum(total_bytes_map.values()) if total_bytes_map else None
                        agg_completed = sum(completed_bytes_map.values())

                        # Compute honest percentage
                        pct: Optional[float] = None
                        if agg_total and agg_total > 0:
                            pct = min(100.0, round((agg_completed / agg_total) * 100.0, 1))

                        ui_status = "downloading"
                        if "verifying" in current_status.lower():
                            ui_status = "verifying"
                        elif "success" in current_status.lower():
                            ui_status = "completed"

                        update_iso = datetime.now(timezone.utc).isoformat()
                        with self._lock:
                            if self._cancel_flags.get(job_id, False):
                                break
                            if job_id in self._live_progress:
                                self._live_progress[job_id].status = ui_status
                                self._live_progress[job_id].current_layer = digest
                                self._live_progress[job_id].downloaded_bytes = agg_completed
                                self._live_progress[job_id].total_bytes = agg_total
                                self._live_progress[job_id].progress_pct = pct
                                self._live_progress[job_id].updated_at = update_iso

                        # Periodic DB sync every 5 seconds or on major milestone
                        if pct is not None and int(pct) % 10 == 0:
                            self._update_job_status(job_id, status="running", stage=ui_status, pct=pct or 0.0)

            # Check if cancelled
            if self._cancel_flags.get(job_id, False):
                self._finalize_job(job_id, status="cancelled", error="Cancelled by user.")
                return

            # Successfully completed
            self._finalize_job(job_id, status="completed", error=None)
            logger.info("Model pull completed successfully for '%s' (job %s)", model_name, job_id)

        except Exception as exc:
            if self._cancel_flags.get(job_id, False):
                self._finalize_job(job_id, status="cancelled", error="Cancelled by user.")
            else:
                logger.error("Model pull failed for '%s' (job %s): %s", model_name, job_id, exc)
                self._finalize_job(job_id, status="failed", error=str(exc))

    def cancel_pull(self, job_id: str) -> Dict[str, Any]:
        """User-requested cancellation of in-flight model download. Never unlinks shared Ollama blobs."""
        with self._lock:
            if job_id not in self._live_progress:
                # Check database record
                with sqlite_session(self.db_path) as conn:
                    row = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
                    if not row:
                        return {"job_id": job_id, "status": "not_found", "cancelled": False}
                    if row["status"] in ("completed", "failed", "cancelled"):
                        return {"job_id": job_id, "status": row["status"], "cancelled": False}

            self._cancel_flags[job_id] = True
            if job_id in self._live_progress:
                self._live_progress[job_id].status = "cancelled"
                self._live_progress[job_id].updated_at = datetime.now(timezone.utc).isoformat()

        self._finalize_job(job_id, status="cancelled", error="Cancelled by user.")
        return {"job_id": job_id, "status": "cancelled", "cancelled": True}

    def get_pull_progress(self, job_id: str) -> Optional[ModelPullProgress]:
        """Fetch live or persisted progress for a specific model pull job."""
        with self._lock:
            if job_id in self._live_progress:
                return self._live_progress[job_id]

        # Fallback to database record
        try:
            with sqlite_session(self.db_path) as conn:
                row = conn.execute(
                    """
                    SELECT id, status, progress_pct, current_stage, input_config_json,
                           error_message, created_at, updated_at, completed_at
                    FROM jobs
                    WHERE id = ? AND job_type = 'model_pull'
                    """,
                    (job_id,),
                ).fetchone()

                if not row:
                    return None

                cfg = json.loads(row["input_config_json"] or "{}")
                return ModelPullProgress(
                    job_id=row["id"],
                    model_name=cfg.get("model_name", "unknown"),
                    status=row["status"],
                    current_layer=row["current_stage"],
                    downloaded_bytes=0,
                    total_bytes=None,
                    progress_pct=float(row["progress_pct"] or 0.0),
                    started_at=row["created_at"],
                    updated_at=row["updated_at"] or row["created_at"],
                    error_message=row["error_message"],
                )
        except Exception as exc:
            logger.warning("Error reading pull job '%s' from DB: %s", job_id, exc)
            return None

    def list_recent_pulls(self, limit: int = 20) -> List[ModelPullProgress]:
        """Return active in-memory pulls and recent persisted model pulls."""
        results: Dict[str, ModelPullProgress] = {}

        # 1. Live memory records
        with self._lock:
            for jid, prog in self._live_progress.items():
                results[jid] = prog

        # 2. Database records
        try:
            with sqlite_session(self.db_path) as conn:
                rows = conn.execute(
                    """
                    SELECT id, status, progress_pct, current_stage, input_config_json,
                           error_message, created_at, updated_at
                    FROM jobs
                    WHERE job_type = 'model_pull'
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()

                for r in rows:
                    jid = r["id"]
                    if jid not in results:
                        cfg = json.loads(r["input_config_json"] or "{}")
                        results[jid] = ModelPullProgress(
                            job_id=jid,
                            model_name=cfg.get("model_name", "unknown"),
                            status=r["status"],
                            current_layer=r["current_stage"],
                            downloaded_bytes=0,
                            total_bytes=None,
                            progress_pct=float(r["progress_pct"] or 0.0),
                            started_at=r["created_at"],
                            updated_at=r["updated_at"] or r["created_at"],
                            error_message=r["error_message"],
                        )
        except Exception as exc:
            logger.warning("Error fetching recent pull jobs: %s", exc)

        return sorted(results.values(), key=lambda p: p.started_at, reverse=True)[:limit]

    def _update_job_status(self, job_id: str, status: str, stage: str, pct: float) -> None:
        """Update job record in database."""
        now_iso = datetime.now(timezone.utc).isoformat()
        try:
            with sqlite_session(self.db_path) as conn:
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = ?, current_stage = ?, progress_pct = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (status, stage, pct, now_iso, job_id),
                )
        except Exception as exc:
            logger.warning("Failed to update job status for %s: %s", job_id, exc)

    def _finalize_job(self, job_id: str, status: str, error: Optional[str]) -> None:
        """Mark job terminal state in memory and database."""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            if job_id in self._live_progress:
                self._live_progress[job_id].status = status
                self._live_progress[job_id].updated_at = now_iso
                self._live_progress[job_id].error_message = error
                if status == "completed":
                    self._live_progress[job_id].progress_pct = 100.0

        try:
            with sqlite_session(self.db_path) as conn:
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = ?, current_stage = ?, error_message = ?, completed_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (status, status, error, now_iso, now_iso, job_id),
                )
        except Exception as exc:
            logger.warning("Failed to finalize job %s: %s", job_id, exc)
