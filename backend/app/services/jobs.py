"""Persistent background job lifecycle and worker orchestration foundation."""

import json
import logging
import os
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import psutil
except ImportError:
    psutil = None

from app.core.config import Settings
from app.core.errors import AppError
from app.db.connection import sqlite_session
from app.models.entities import JobRecord

logger = logging.getLogger("zezedit.jobs")

import threading
import time

_SUBPROCESS_LOCK = threading.RLock()
_ACTIVE_SUBPROCESSES: Dict[str, List[Any]] = {}
_SUSPENDED_PIDS: Dict[str, set[int]] = {}
_PAUSED_JOB_IDS: set[str] = set()
_LIVE_WORKER_JOBS: set[str] = set()
_PAUSE_WAKE_EVENTS: Dict[str, threading.Event] = {}


def _get_wake_event(job_id: str) -> threading.Event:
    with _SUBPROCESS_LOCK:
        ev = _PAUSE_WAKE_EVENTS.get(job_id)
        if ev is None:
            ev = threading.Event()
            if job_id not in _PAUSED_JOB_IDS:
                ev.set()
            _PAUSE_WAKE_EVENTS[job_id] = ev
        return ev


def set_job_pause_state(job_id: Optional[str], paused: bool) -> None:
    if not job_id:
        return
    with _SUBPROCESS_LOCK:
        ev = _PAUSE_WAKE_EVENTS.get(job_id)
        if ev is None:
            ev = threading.Event()
            _PAUSE_WAKE_EVENTS[job_id] = ev
        if paused:
            _PAUSED_JOB_IDS.add(job_id)
            ev.clear()
        else:
            _PAUSED_JOB_IDS.discard(job_id)
            ev.set()


def is_job_paused(job_id: Optional[str], db_path: Optional[Path] = None) -> bool:
    if not job_id:
        return False
    with _SUBPROCESS_LOCK:
        if job_id in _PAUSED_JOB_IDS:
            return True
    if db_path is not None:
        try:
            with sqlite_session(db_path) as conn:
                row = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if row and row["status"] == "paused":
                set_job_pause_state(job_id, True)
                return True
        except Exception:
            pass
    return False


def register_live_worker(job_id: Optional[str]) -> None:
    if not job_id:
        return
    with _SUBPROCESS_LOCK:
        _LIVE_WORKER_JOBS.add(job_id)


def unregister_live_worker(job_id: Optional[str]) -> None:
    if not job_id:
        return
    with _SUBPROCESS_LOCK:
        _LIVE_WORKER_JOBS.discard(job_id)


def has_live_worker_or_subprocess(job_id: Optional[str]) -> bool:
    if not job_id:
        return False
    with _SUBPROCESS_LOCK:
        if job_id in _LIVE_WORKER_JOBS:
            return True
        procs = _ACTIVE_SUBPROCESSES.get(job_id) or []
        for p in procs:
            try:
                if p.poll() is None:
                    return True
            except Exception:
                pass
    return False


def _suspend_pid_and_children(pid: int, tracked: set[int]) -> int:
    if psutil is None or pid <= 0 or pid == os.getpid():
        return 0
    count = 0
    try:
        if not psutil.pid_exists(pid):
            return 0
        proc = psutil.Process(pid)
        try:
            children = proc.children(recursive=True)
        except Exception:
            children = []
        for target in children + [proc]:
            try:
                tpid = int(target.pid)
                if tpid <= 0 or tpid == os.getpid() or tpid in tracked:
                    continue
                if target.status() != psutil.STATUS_STOPPED:
                    target.suspend()
                tracked.add(tpid)
                count += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
            except Exception:
                pass
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        pass
    except Exception:
        pass
    return count


def _resume_pid_and_children(pid: int, tracked: set[int]) -> int:
    if psutil is None or pid <= 0 or pid == os.getpid():
        return 0
    count = 0
    try:
        if not psutil.pid_exists(pid):
            tracked.discard(pid)
            return 0
        proc = psutil.Process(pid)
        try:
            children = proc.children(recursive=True)
        except Exception:
            children = []
        for target in [proc] + children:
            try:
                tpid = int(target.pid)
                if tpid <= 0 or tpid == os.getpid():
                    continue
                for _ in range(5):
                    try:
                        if target.status() != psutil.STATUS_STOPPED:
                            break
                        target.resume()
                        count += 1
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        break
                    except Exception:
                        break
                tracked.discard(tpid)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
            except Exception:
                pass
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        tracked.discard(pid)
    except Exception:
        pass
    return count


def register_active_subprocess(job_id: Optional[str], proc: Any) -> None:
    if not job_id or proc is None:
        return
    with _SUBPROCESS_LOCK:
        bucket = _ACTIVE_SUBPROCESSES.setdefault(job_id, [])
        if proc not in bucket:
            bucket.append(proc)
        if job_id in _PAUSED_JOB_IDS:
            tracked = _SUSPENDED_PIDS.setdefault(job_id, set())
            _suspend_pid_and_children(int(getattr(proc, "pid", 0) or 0), tracked)


def unregister_active_subprocess(job_id: Optional[str], proc: Any) -> None:
    if not job_id or proc is None:
        return
    with _SUBPROCESS_LOCK:
        bucket = _ACTIVE_SUBPROCESSES.get(job_id)
        if bucket and proc in bucket:
            bucket.remove(proc)
        if bucket is not None and not bucket:
            _ACTIVE_SUBPROCESSES.pop(job_id, None)
        pid = int(getattr(proc, "pid", 0) or 0)
        if pid and job_id in _SUSPENDED_PIDS:
            _SUSPENDED_PIDS[job_id].discard(pid)
            if not _SUSPENDED_PIDS[job_id]:
                _SUSPENDED_PIDS.pop(job_id, None)


def suspend_job_subprocesses(job_id: str) -> int:
    if not job_id:
        return 0
    total = 0
    with _SUBPROCESS_LOCK:
        tracked = _SUSPENDED_PIDS.setdefault(job_id, set())
        procs = list(_ACTIVE_SUBPROCESSES.get(job_id) or [])
        alive = []
        for proc in procs:
            try:
                if proc.poll() is None:
                    alive.append(proc)
                    total += _suspend_pid_and_children(int(getattr(proc, "pid", 0) or 0), tracked)
            except Exception:
                pass
        if alive:
            _ACTIVE_SUBPROCESSES[job_id] = alive
        else:
            _ACTIVE_SUBPROCESSES.pop(job_id, None)
    return total


def resume_job_subprocesses(job_id: str) -> int:
    if not job_id:
        return 0
    total = 0
    with _SUBPROCESS_LOCK:
        tracked = _SUSPENDED_PIDS.setdefault(job_id, set())
        procs = list(_ACTIVE_SUBPROCESSES.get(job_id) or [])
        for proc in procs:
            try:
                total += _resume_pid_and_children(int(getattr(proc, "pid", 0) or 0), tracked)
            except Exception:
                pass
        for leftover_pid in list(tracked):
            total += _resume_pid_and_children(leftover_pid, tracked)
        if not tracked:
            _SUSPENDED_PIDS.pop(job_id, None)
    return total


def kill_job_subprocesses(job_id: str) -> int:
    if not job_id:
        return 0
    killed = 0
    with _SUBPROCESS_LOCK:
        resume_job_subprocesses(job_id)
        procs = list(_ACTIVE_SUBPROCESSES.pop(job_id, []))
        _SUSPENDED_PIDS.pop(job_id, None)
    for proc in procs:
        try:
            pid = int(getattr(proc, "pid", 0) or 0)
            if pid > 0 and pid != os.getpid() and psutil is not None and psutil.pid_exists(pid):
                ps_proc = psutil.Process(pid)
                for ch in ps_proc.children(recursive=True):
                    try:
                        if ch.pid != os.getpid():
                            ch.kill()
                    except Exception:
                        pass
                ps_proc.kill()
                killed += 1
            elif proc.poll() is None:
                proc.kill()
                killed += 1
        except Exception:
            try:
                if proc.poll() is None:
                    proc.kill()
                    killed += 1
            except Exception:
                pass
    set_job_pause_state(job_id, False)
    return killed


def wait_if_paused(
    job_id: Optional[str],
    db_path: Optional[Path] = None,
    poll_interval: float = 0.2,
    stop_check: Optional[Any] = None,
) -> str:
    """Block cooperatively while job is paused; returns 'running', 'cancelled', or 'terminal'."""
    if not job_id:
        return "running"
    while True:
        if stop_check is not None:
            try:
                if stop_check():
                    return "cancelled"
            except Exception:
                pass
        status_val: Optional[str] = None
        if db_path is not None:
            try:
                with sqlite_session(db_path) as conn:
                    row = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
                if row:
                    status_val = str(row["status"])
            except Exception:
                pass
        if status_val in ("cancelling", "cancelled"):
            set_job_pause_state(job_id, False)
            return "cancelled"
        if status_val in ("failed", "interrupted", "completed"):
            set_job_pause_state(job_id, False)
            return "terminal"
        paused = (status_val == "paused") if status_val is not None else is_job_paused(job_id)
        if not paused:
            set_job_pause_state(job_id, False)
            return "running"
        set_job_pause_state(job_id, True)
        ev = _get_wake_event(job_id)
        ev.wait(timeout=poll_interval)


# Valid state transition matrix
VALID_TRANSITIONS: Dict[str, set[str]] = {
    "queued": {"running", "paused", "cancelling", "cancelled"},
    "running": {"running", "paused", "cancelling", "cancelled", "completed", "failed", "interrupted"},
    "paused": {"running", "queued", "paused", "cancelling", "cancelled", "interrupted", "failed"},
    "cancelling": {"cancelling", "cancelled", "failed"},
    "cancelled": {"queued"},  # Re-enqueue
    "completed": set(),       # Terminal
    "failed": {"queued"},     # Retry
    "interrupted": {"queued"},# Retry / recovery
}


DISPATCHABLE_JOB_TYPES = {"export_render", "candidate_generation", "media_analysis", "timeline_render"}


class JobOrchestrator:
    """Manages persistent job records, state machines, retries, and startup recovery."""

    def __init__(self, settings: Settings, db_path: Path) -> None:
        self.settings = settings
        self.db_path = db_path

    def create_job(
        self,
        job_type: str,
        project_id: Optional[str] = None,
        priority: int = 100,
        input_config: Optional[dict] = None,
        max_attempts: int = 2,
        media_asset_id: Optional[str] = None,
        parent_job_id: Optional[str] = None,
        auto_dispatch: bool = False,
    ) -> JobRecord:
        """Create a new queued job record."""
        # Backward compatibility for positional input_config: create_job(job_type, input_config_dict)
        if isinstance(project_id, dict) and input_config is None:
            input_config = project_id
            project_id = None

        job_id = f"job_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc).isoformat()
        cfg = input_config or {}
        cfg_json = json.dumps(cfg)
        raw_asset_id = media_asset_id or cfg.get("media_asset_id") or cfg.get("asset_id")
        asset_id = str(raw_asset_id) if raw_asset_id is not None else None
        parent_id = str(parent_job_id) if parent_job_id is not None else None

        with sqlite_session(self.db_path) as conn:
            # If project_id provided, verify exists
            if project_id:
                p = conn.execute("SELECT id FROM projects WHERE id = ?", (project_id,)).fetchone()
                if not p:
                    raise AppError(
                        code="PROJECT_NOT_FOUND",
                        message=f"Project with ID '{project_id}' does not exist.",
                        status_code=404,
                    )

            conn.execute(
                """
                INSERT INTO jobs (
                    id, project_id, media_asset_id, parent_job_id, job_type, status, priority, progress_pct,
                    current_stage, worker_id, worker_pid, input_config_json,
                    result_metadata_json, error_message, retry_count, max_attempts,
                    created_at, started_at, completed_at, cancellation_requested_at,
                    cancelled_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'queued', ?, 0.0, 'queued', NULL, NULL, ?, NULL, NULL, 0, ?, ?, NULL, NULL, NULL, NULL, ?)
                """,
                (job_id, project_id, asset_id, parent_id, job_type, priority, cfg_json, max_attempts, now, now),
            )
            if project_id:
                event_id = f"evt_{uuid.uuid4().hex[:12]}"
                conn.execute(
                    """
                    INSERT INTO project_events (id, project_id, event_type, event_summary, payload_json, created_at)
                    VALUES (?, ?, 'job_submitted', ?, ?, ?)
                    """,
                    (
                        event_id,
                        project_id,
                        f"Job '{job_type}' submitted",
                        json.dumps({"job_id": job_id, "job_type": job_type, "media_asset_id": asset_id}),
                        now,
                    ),
                )

        job_rec = self.get_job(job_id)
        if auto_dispatch and job_type in DISPATCHABLE_JOB_TYPES:
            try:
                self.dispatch_queued_jobs()
            except Exception:
                pass
        return job_rec

    def list_jobs(
        self,
        project_id: Optional[str] = None,
        media_asset_id: Optional[str] = None,
        status: Optional[str] = None,
        job_type: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 100,
    ) -> List[JobRecord]:
        """List jobs matching filters with video metadata joined."""
        query = """
        SELECT j.*, m.original_filename as video_title
        FROM jobs j
        LEFT JOIN media_assets m ON j.media_asset_id = m.id
        WHERE 1=1
        """
        params: list = []
        if project_id and project_id != "all":
            query += " AND j.project_id = ?"
            params.append(project_id)
        if media_asset_id:
            query += " AND j.media_asset_id = ?"
            params.append(media_asset_id)
        if status:
            if status == "running":
                query += " AND j.status = 'running'"
            elif status == "queued":
                query += " AND j.status IN ('queued', 'pending')"
            elif status == "completed":
                query += " AND j.status = 'completed'"
            elif status == "failed":
                query += " AND j.status IN ('failed', 'interrupted')"
            elif status == "cancelled":
                query += " AND j.status IN ('cancelled', 'cancelling')"
            elif status != "all":
                query += " AND j.status = ?"
                params.append(status)
        if job_type:
            query += " AND j.job_type = ?"
            params.append(job_type)
        if search and search.strip():
            s = f"%{search.strip().lower()}%"
            query += " AND (LOWER(j.id) LIKE ? OR LOWER(j.job_type) LIKE ? OR LOWER(COALESCE(j.current_stage, '')) LIKE ? OR LOWER(COALESCE(m.original_filename, '')) LIKE ?)"
            params.extend([s, s, s, s])

        query += " ORDER BY j.created_at DESC LIMIT ?"
        params.append(limit)

        with sqlite_session(self.db_path) as conn:
            rows = conn.execute(query, params).fetchall()
            return [self._row_to_record(row) for row in rows]

    def get_job(self, job_id: str) -> JobRecord:
        """Fetch job details with joined video metadata."""
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT j.*, m.original_filename as video_title
                FROM jobs j
                LEFT JOIN media_assets m ON j.media_asset_id = m.id
                WHERE j.id = ?
                """,
                (job_id,),
            ).fetchone()
            if not row:
                raise AppError(
                    code="JOB_NOT_FOUND",
                    message=f"Job with ID '{job_id}' does not exist.",
                    status_code=404,
                )
            return self._row_to_record(row)
            if not row:
                raise AppError(
                    code="JOB_NOT_FOUND",
                    message=f"Job with ID '{job_id}' does not exist.",
                    status_code=404,
                )
            return self._row_to_record(row)

    def transition_job_state(
        self,
        job_id: str,
        new_status: str,
        progress_pct: Optional[float] = None,
        stage: Optional[str] = None,
        error_message: Optional[str] = None,
        result_metadata: Optional[dict] = None,
        worker_id: Optional[str] = None,
        worker_pid: Optional[int] = None,
    ) -> JobRecord:
        """Enforce strict state machine transitions and update progress."""
        job = self.get_job(job_id)
        current_status = job.status

        # Validate transition
        allowed = VALID_TRANSITIONS.get(current_status, set())
        if new_status not in allowed:
            raise AppError(
                code="INVALID_JOB_TRANSITION",
                message=f"Cannot transition job from '{current_status}' to '{new_status}'.",
                status_code=400,
            )

        # Enforce progress invariants:
        # 1. Monotonic non-decreasing progress for active running execution.
        # 2. Strict cap at 99.0% for any non-completed state.
        # 3. 100.0% reserved exclusively for completed state.
        if progress_pct is not None:
            pct_val = float(progress_pct)
            if new_status == "running" and current_status == "running" and job.progress_pct is not None:
                pct_val = max(float(job.progress_pct), pct_val)
            if new_status != "completed":
                pct_val = min(99.0, max(0.0, pct_val))
            progress_pct = round(pct_val, 1)
        elif new_status == "completed":
            progress_pct = 100.0

        # Enforce completion evidence for completed status
        if new_status == "completed":
            effective_res = result_metadata if result_metadata is not None else (job.result_metadata or {})
            if isinstance(effective_res, dict):
                out_p = effective_res.get("output_path")
                if out_p:
                    p = Path(out_p)
                    if not p.exists() or (p.is_file() and p.stat().st_size == 0):
                        raise AppError(
                            code="COMPLETION_EVIDENCE_MISSING",
                            message=f"Cannot complete job {job_id}: specified output '{out_p}' does not exist or is empty.",
                            status_code=400,
                        )

        now = datetime.now(timezone.utc).isoformat()
        started_at = now if new_status == "running" and not job.started_at else job.started_at
        completed_at = now if new_status in {"completed", "failed"} else job.completed_at
        cancelled_at = now if new_status == "cancelled" else job.cancelled_at
        cancelling_at = now if new_status == "cancelling" else job.cancellation_requested_at

        res_json = (
            json.dumps(result_metadata)
            if result_metadata is not None
            else json.dumps(job.result_metadata)
        )

        with sqlite_session(self.db_path) as conn:
            if new_status == "completed":
                # Ensure error_message is cleared to NULL on completion unless explicitly provided
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = ?,
                        progress_pct = COALESCE(?, progress_pct),
                        current_stage = COALESCE(?, current_stage),
                        error_message = ?,
                        result_metadata_json = ?,
                        worker_id = COALESCE(?, worker_id),
                        worker_pid = COALESCE(?, worker_pid),
                        started_at = ?,
                        completed_at = ?,
                        cancellation_requested_at = ?,
                        cancelled_at = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        new_status,
                        progress_pct,
                        stage,
                        error_message,
                        res_json,
                        worker_id,
                        worker_pid,
                        started_at,
                        completed_at,
                        cancelling_at,
                        cancelled_at,
                        now,
                        job_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = ?,
                        progress_pct = COALESCE(?, progress_pct),
                        current_stage = COALESCE(?, current_stage),
                        error_message = COALESCE(?, error_message),
                        result_metadata_json = ?,
                        worker_id = COALESCE(?, worker_id),
                        worker_pid = COALESCE(?, worker_pid),
                        started_at = ?,
                        completed_at = ?,
                        cancellation_requested_at = ?,
                        cancelled_at = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        new_status,
                        progress_pct,
                        stage,
                        error_message,
                        res_json,
                        worker_id,
                        worker_pid,
                        started_at,
                        completed_at,
                        cancelling_at,
                        cancelled_at,
                        now,
                        job_id,
                    ),
                )

            # Synchronize linked analysis_runs and exports tables on terminal/cancelling status
            if new_status in ("cancelled", "failed", "interrupted"):
                try:
                    conn.execute(
                        """
                        UPDATE analysis_runs
                        SET status = ?,
                            error_message = COALESCE(?, error_message),
                            current_stage = ?,
                            updated_at = ?,
                            completed_at = COALESCE(completed_at, ?)
                        WHERE job_id = ? AND status IN ('running', 'pending', 'queued')
                        """,
                        (new_status, error_message or f"Job {new_status}", new_status, now, now, job_id),
                    )
                    conn.execute(
                        """
                        UPDATE exports
                        SET status = ?,
                            error_message = COALESCE(?, error_message),
                            completed_at = COALESCE(completed_at, ?)
                        WHERE render_job_id = ? AND status IN ('rendering', 'queued')
                        """,
                        (new_status if new_status != "interrupted" else "failed", error_message or f"Render job {new_status}", now, job_id),
                    )
                except Exception:
                    pass

        # Terminal state releases worker capacity: trigger dispatch for next waiting queued jobs
        if new_status in ("completed", "cancelled", "failed", "interrupted"):
            try:
                self.dispatch_queued_jobs()
            except Exception:
                pass

        return self.get_job(job_id)

    def _sync_linked_statuses(
        self,
        conn,
        job_id: str,
        run_status: Optional[str] = None,
        export_status: Optional[str] = None,
        stage: Optional[str] = None,
        error_message: Optional[str] = None,
        terminal: bool = False,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        try:
            if run_status is not None:
                if terminal:
                    conn.execute(
                        """
                        UPDATE analysis_runs
                        SET status = ?,
                            current_stage = COALESCE(?, current_stage),
                            error_message = COALESCE(?, error_message),
                            updated_at = ?,
                            completed_at = COALESCE(completed_at, ?)
                        WHERE job_id = ? AND status IN ('running', 'pending', 'queued', 'paused')
                        """,
                        (run_status, stage, error_message, now, now, job_id),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE analysis_runs
                        SET status = ?,
                            current_stage = COALESCE(?, current_stage),
                            updated_at = ?
                        WHERE job_id = ? AND status IN ('running', 'pending', 'queued', 'paused')
                        """,
                        (run_status, stage, now, job_id),
                    )
            if export_status is not None:
                if terminal:
                    conn.execute(
                        """
                        UPDATE exports
                        SET status = ?,
                            error_message = COALESCE(?, error_message),
                            completed_at = COALESCE(completed_at, ?)
                        WHERE render_job_id = ? AND status IN ('rendering', 'queued', 'paused')
                        """,
                        (export_status, error_message, now, job_id),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE exports
                        SET status = ?
                        WHERE render_job_id = ? AND status IN ('rendering', 'queued', 'paused')
                        """,
                        (export_status, job_id),
                    )
        except Exception:
            pass

    def pause_job(self, job_id: str) -> JobRecord:
        """Pause a queued or running job cleanly, suspending any child subprocesses."""
        job = self.get_job(job_id)
        if job.status == "paused":
            set_job_pause_state(job_id, True)
            suspend_job_subprocesses(job_id)
            return job
        if job.status not in ("queued", "running"):
            raise AppError(
                code="INVALID_JOB_TRANSITION",
                message=f"Cannot pause job in status '{job.status}'.",
                status_code=400,
            )

        now = datetime.now(timezone.utc).isoformat()
        cp = dict(job.checkpoint_data or {})
        cp["paused_from_status"] = job.status
        cp["paused_from_stage"] = job.current_stage or job.status
        cp["paused_at"] = now

        set_job_pause_state(job_id, True)
        suspend_job_subprocesses(job_id)
        if job.worker_pid and int(job.worker_pid) != os.getpid():
            with _SUBPROCESS_LOCK:
                tracked = _SUSPENDED_PIDS.setdefault(job_id, set())
                _suspend_pid_and_children(int(job.worker_pid), tracked)

        with sqlite_session(self.db_path) as conn:
            conn.execute(
                "UPDATE jobs SET checkpoint_data_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(cp), now, job_id),
            )
            self._sync_linked_statuses(
                conn,
                job_id,
                run_status="paused",
                export_status="paused",
                stage=f"paused ({cp['paused_from_stage']})",
            )
            child_rows = conn.execute(
                "SELECT id FROM jobs WHERE parent_job_id = ? AND status IN ('queued', 'running')",
                (job_id,),
            ).fetchall()

        base_stage = str(job.current_stage or job.status)
        paused_stage = base_stage if base_stage.startswith("paused") else f"paused ({base_stage})"
        paused_job = self.transition_job_state(job_id, "paused", stage=paused_stage)

        for cr in child_rows:
            try:
                self.pause_job(str(cr["id"]))
            except Exception:
                pass
        return paused_job

    def resume_job(self, job_id: str) -> JobRecord:
        """Resume a paused job either in-place (live worker/subprocess) or back into the queue."""
        job = self.get_job(job_id)
        if job.status in ("running", "queued"):
            set_job_pause_state(job_id, False)
            resume_job_subprocesses(job_id)
            return job
        if job.status != "paused":
            raise AppError(
                code="INVALID_JOB_TRANSITION",
                message=f"Cannot resume job in status '{job.status}'.",
                status_code=400,
            )

        cp = dict(job.checkpoint_data or {})
        prior_stage = str(cp.get("paused_from_stage") or "running")
        if prior_stage.startswith("paused (") and prior_stage.endswith(")"):
            prior_stage = prior_stage[len("paused ("):-1] or "running"

        live_worker = has_live_worker_or_subprocess(job_id)
        if not live_worker and job.worker_pid and int(job.worker_pid) != os.getpid() and psutil is not None:
            try:
                live_worker = psutil.pid_exists(int(job.worker_pid))
            except Exception:
                live_worker = False

        with sqlite_session(self.db_path) as conn:
            child_rows = conn.execute(
                "SELECT id FROM jobs WHERE parent_job_id = ? AND status = 'paused'",
                (job_id,),
            ).fetchall()

        if live_worker:
            resume_job_subprocesses(job_id)
            if job.worker_pid and int(job.worker_pid) != os.getpid():
                with _SUBPROCESS_LOCK:
                    tracked = _SUSPENDED_PIDS.setdefault(job_id, set())
                    _resume_pid_and_children(int(job.worker_pid), tracked)
            resumed = self.transition_job_state(job_id, "running", stage=prior_stage)
            with sqlite_session(self.db_path) as conn:
                self._sync_linked_statuses(
                    conn,
                    job_id,
                    run_status="running",
                    export_status="rendering",
                    stage=prior_stage,
                )
            set_job_pause_state(job_id, False)
        else:
            resumed = self.transition_job_state(
                job_id,
                "queued",
                stage=prior_stage if prior_stage != "paused" else "resumed_queued",
                worker_pid=None,
                worker_id=None,
            )
            with sqlite_session(self.db_path) as conn:
                self._sync_linked_statuses(
                    conn,
                    job_id,
                    run_status="queued",
                    export_status="queued",
                    stage="queued",
                )
            set_job_pause_state(job_id, False)
            try:
                self.dispatch_queued_jobs()
            except Exception:
                pass

        for cr in child_rows:
            try:
                self.resume_job(str(cr["id"]))
            except Exception:
                pass
        return resumed

    def restart_job(self, job_id: str) -> JobRecord:
        """Cleanly cancel any active run for job_id and launch a fresh attempt from 0%."""
        job = self.get_job(job_id)
        now = datetime.now(timezone.utc).isoformat()

        with sqlite_session(self.db_path) as conn:
            child_rows = conn.execute(
                "SELECT id FROM jobs WHERE parent_job_id = ? AND status IN ('queued', 'running', 'paused', 'cancelling')",
                (job_id,),
            ).fetchall()
        for cr in child_rows:
            try:
                self.request_cancellation(str(cr["id"]))
            except Exception:
                pass

        if job.status in ("queued", "running", "paused", "cancelling"):
            kill_job_subprocesses(job_id)
            if job.worker_pid and int(job.worker_pid) != os.getpid():
                self._terminate_pid_tree(int(job.worker_pid))
            with sqlite_session(self.db_path) as conn:
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = 'cancelled',
                        current_stage = 'restarted_by_user',
                        error_message = 'Restarted by user',
                        cancellation_requested_at = COALESCE(cancellation_requested_at, ?),
                        cancelled_at = COALESCE(cancelled_at, ?),
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (now, now, now, job_id),
                )
                self._sync_linked_statuses(
                    conn,
                    job_id,
                    run_status="cancelled",
                    export_status="cancelled",
                    stage="restarted_by_user",
                    error_message="Restarted by user",
                    terminal=True,
                )

        if job.job_type in ("style_batch_generate", "creative_batch"):
            from app.services.creative_batch_service import CreativeBatchService

            batch_svc = CreativeBatchService(settings=self.settings, db_path=self.db_path)
            batch_res = batch_svc.restart_batch(job_id)
            return self.get_job(batch_res.batch_job_id)

        new_job = self.create_job(
            job_type=job.job_type,
            project_id=job.project_id,
            input_config=dict(job.input_config or {}),
            priority=job.priority,
            max_attempts=max(int(job.max_attempts or 3), 3),
            media_asset_id=job.media_asset_id,
            parent_job_id=job.parent_job_id,
            auto_dispatch=False,
        )
        with sqlite_session(self.db_path) as conn:
            if job.job_type == "media_analysis":
                run_id = (job.input_config or {}).get("run_id")
                if run_id:
                    conn.execute(
                        """
                        UPDATE analysis_runs
                        SET job_id = ?,
                            status = 'queued',
                            progress_pct = 0.0,
                            current_stage = 'queued',
                            error_message = NULL,
                            started_at = NULL,
                            completed_at = NULL,
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (new_job.id, now, run_id),
                    )
            elif job.job_type in ("export_render", "timeline_render"):
                conn.execute(
                    """
                    UPDATE exports
                    SET render_job_id = ?,
                        status = 'queued',
                        error_message = NULL,
                        completed_at = NULL
                    WHERE render_job_id = ? AND status IN ('queued', 'cancelled', 'failed', 'paused')
                    """,
                    (new_job.id, job.id),
                )

        try:
            self.dispatch_queued_jobs()
        except Exception:
            pass
        return self.get_job(new_job.id)

    def request_cancellation(self, job_id: str) -> JobRecord:
        """
        Request cancellation of a job.
        If queued or paused: transitions to 'cancelled' immediately and terminates any suspended child PIDs.
        If running: transitions to 'cancelling', terminates worker subprocesses safely, and transitions to 'cancelled'.
        """
        job = self.get_job(job_id)
        if job.status in {"completed", "cancelled", "failed", "interrupted"}:
            raise AppError(
                code="JOB_TERMINAL",
                message=f"Job is already in terminal state '{job.status}'.",
                status_code=400,
            )

        with sqlite_session(self.db_path) as conn:
            child_rows = conn.execute(
                "SELECT id FROM jobs WHERE parent_job_id = ? AND status IN ('queued', 'running', 'paused', 'cancelling')",
                (job_id,),
            ).fetchall()

        killed_sub = kill_job_subprocesses(job_id)
        set_job_pause_state(job_id, False)

        result_job: JobRecord
        if job.status in ("queued", "paused"):
            if job.worker_pid and int(job.worker_pid) != os.getpid():
                self._terminate_pid_tree(int(job.worker_pid))
            stage_label = "cancelled_before_run" if job.status == "queued" else "cancelled_by_user"
            result_job = self.transition_job_state(job_id, "cancelled", stage=stage_label)
            with sqlite_session(self.db_path) as conn:
                self._sync_linked_statuses(
                    conn,
                    job_id,
                    run_status="cancelled",
                    export_status="cancelled",
                    stage=stage_label,
                    error_message="Cancelled by user",
                    terminal=True,
                )
        elif job.status == "running":
            # Cooperative cancellation transition
            cancelling_job = self.transition_job_state(job_id, "cancelling", stage="cancellation_requested")
            # If worker PID or child subprocess is known, terminate process tree safely
            if job.worker_pid or killed_sub > 0:
                if job.worker_pid:
                    self._terminate_pid_tree(job.worker_pid)
                # When PID was actively terminated, also mark cancelled immediately
                result_job = self.transition_job_state(job_id, "cancelled", stage="cancelled_by_user")
                with sqlite_session(self.db_path) as conn:
                    self._sync_linked_statuses(
                        conn,
                        job_id,
                        run_status="cancelled",
                        export_status="cancelled",
                        stage="cancelled_by_user",
                        error_message="Cancelled by user",
                        terminal=True,
                    )
            else:
                result_job = cancelling_job
        elif job.status == "cancelling":
            if job.worker_pid or killed_sub > 0:
                if job.worker_pid:
                    self._terminate_pid_tree(job.worker_pid)
            result_job = self.transition_job_state(job_id, "cancelled", stage="cancelled_by_user")
        else:
            result_job = job

        for cr in child_rows:
            try:
                self.request_cancellation(str(cr["id"]))
            except Exception:
                pass
        return result_job

    def _terminate_pid_tree(self, pid: int) -> bool:
        """Safely terminate a worker process tree (e.g. child FFmpeg or dedicated external worker)."""
        try:
            current_pid = os.getpid()
            if psutil is not None:
                numeric_pid = int(pid)
                if psutil.pid_exists(numeric_pid):
                    proc = psutil.Process(numeric_pid)
                    children = proc.children(recursive=True)
                    for child in children:
                        try:
                            child.terminate()
                        except (psutil.NoSuchProcess, psutil.AccessDenied):
                            pass
                    # NEVER terminate the current running backend or test runner process itself!
                    if numeric_pid != current_pid:
                        proc.terminate()
                        _, alive = psutil.wait_procs(children + [proc], timeout=1.5)
                        for p in alive:
                            try:
                                p.kill()
                            except (psutil.NoSuchProcess, psutil.AccessDenied):
                                pass
                    else:
                        if children:
                            psutil.wait_procs(children, timeout=1.5)
                    return True
            else:
                if int(pid) != os.getpid():
                    os.kill(pid, 15)
                    return True
        except Exception as exc:
            logger.warning("Could not terminate PID %s: %s", pid, exc)
        return False

    def retry_job(self, job_id: str, create_new_attempt: bool = False) -> JobRecord:
        """Retry a failed, interrupted, or cancelled job."""
        job = self.get_job(job_id)
        if job.status not in {"failed", "interrupted", "cancelled"}:
            raise AppError(
                code="JOB_NOT_RETRYABLE",
                message=f"Cannot retry job in '{job.status}' status.",
                status_code=400,
            )
        if job.retry_count >= job.max_attempts:
            raise AppError(
                code="MAX_RETRIES_EXCEEDED",
                message=f"Job has reached its maximum attempts ({job.max_attempts}).",
                status_code=400,
            )

        # Validate that associated media asset still exists if linked
        if job.media_asset_id:
            with sqlite_session(self.db_path) as conn:
                asset_row = conn.execute(
                    "SELECT id FROM media_assets WHERE id = ?",
                    (job.media_asset_id,),
                ).fetchone()
                if not asset_row:
                    raise AppError(
                        code="MEDIA_ASSET_MISSING",
                        message=f"Cannot retry job: source media '{job.media_asset_id}' is missing or was deleted.",
                        status_code=404,
                    )

        now = datetime.now(timezone.utc).isoformat()
        if create_new_attempt:
            # Create a new execution attempt preserving previous attempt history
            new_job = self.create_job(
                job_type=job.job_type,
                project_id=job.project_id,
                media_asset_id=job.media_asset_id,
                parent_job_id=job.id,
                priority=job.priority,
                input_config=job.input_config,
                max_attempts=job.max_attempts,
            )
            with sqlite_session(self.db_path) as conn:
                conn.execute(
                    "UPDATE jobs SET retry_count = ? WHERE id = ?",
                    (job.retry_count + 1, new_job.id),
                )
            return self.get_job(new_job.id)

        # Default in-place retry (compatible with existing lifecycle tests)
        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                UPDATE jobs
                SET status = 'queued',
                    retry_count = retry_count + 1,
                    progress_pct = 0.0,
                    current_stage = 'queued_retry',
                    error_message = NULL,
                    updated_at = ?
                WHERE id = ?
                """,
                (now, job_id),
            )
            if job.project_id:
                event_id = f"evt_{uuid.uuid4().hex[:12]}"
                conn.execute(
                    """
                    INSERT INTO project_events (id, project_id, event_type, event_summary, payload_json, created_at)
                    VALUES (?, ?, 'job_retried', ?, ?, ?)
                    """,
                    (
                        event_id,
                        job.project_id,
                        f"Job '{job.job_type}' retried (attempt {job.retry_count + 1})",
                        json.dumps({"job_id": job_id, "job_type": job.job_type, "retry_count": job.retry_count + 1}),
                        now,
                    ),
                )
        return self.get_job(job_id)

    def delete_job(self, job_id: str) -> bool:
        """Delete a single process record without deleting user media or outputs."""
        job = self.get_job(job_id)
        if job.status == "running":
            raise AppError(
                code="JOB_RUNNING",
                message="Cannot delete a process while it is actively running. Stop or cancel it first.",
                status_code=400,
            )
        # Clean temporary directory for this job if present
        temp_dir = self.settings.storage_root / "temp" / f"job_{job_id}"
        if temp_dir.exists():
            shutil.rmtree(temp_dir, ignore_errors=True)

        with sqlite_session(self.db_path) as conn:
            conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
            conn.execute(
                "DELETE FROM project_events WHERE payload_json LIKE ?",
                (f"%{job_id}%",),
            )
        return True

    def delete_job_history(self, status: Optional[str] = None) -> int:
        """Delete terminal job records without deleting media or active jobs."""
        query = "DELETE FROM jobs WHERE status IN ('completed', 'cancelled', 'failed', 'interrupted')"
        params: list = []
        if status and status in ("completed", "cancelled", "failed", "interrupted"):
            query = "DELETE FROM jobs WHERE status = ?"
            params = [status]

        with sqlite_session(self.db_path) as conn:
            cur = conn.execute(query, params)
            return cur.rowcount

    def save_checkpoint(
        self,
        job_id: str,
        stage: str,
        completed_units: int = 0,
        total_units: int = 100,
        intermediate_artifacts: Optional[Dict[str, Any]] = None,
        checkpoint_payload: Optional[Dict[str, Any]] = None,
        progress_pct: Optional[float] = None,
    ) -> JobRecord:
        """Persist granular execution checkpoint with completed units and intermediate files."""
        job = self.get_job(job_id)
        now = datetime.now(timezone.utc).isoformat()

        # Terminal and cancelling state protection:
        # A completed, cancelled, failed, cancelling, or interrupted job must never be mutated by a late checkpoint.
        # Strict state machine invariant: A job must not become completed merely because its progress reached 100%.
        if job.status in ("completed", "cancelled", "failed", "cancelling", "interrupted"):
            return job

        total = max(total_units, 1)
        if progress_pct is not None:
            pct = max(0.0, float(progress_pct))
        else:
            pct = max(0.0, (completed_units / total) * 100.0)

        # Monotonic non-decreasing progress invariant
        if job.progress_pct is not None:
            pct = max(float(job.progress_pct), pct)

        # In-flight checkpoints are strictly capped at 99.0%
        # Strict state machine invariant: only explicit transition_job_state with completion evidence completes a job
        pct = round(min(99.0, pct), 1)

        checkpoint = {
            "job_id": job_id,
            "stage": stage,
            "completed_units": completed_units,
            "total_units": total_units,
            "progress_pct": pct,
            "intermediate_artifacts": intermediate_artifacts or {},
            "checkpoint_payload": checkpoint_payload or {},
            "checkpointed_at": now,
        }
        cp_json = json.dumps(checkpoint)

        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                UPDATE jobs
                SET current_stage = ?,
                    progress_pct = ?,
                    checkpoint_data_json = ?,
                    updated_at = ?
                WHERE id = ? AND status = 'running'
                """,
                (stage, pct, cp_json, now, job_id),
            )
            if job.project_id:
                event_id = f"evt_{uuid.uuid4().hex[:12]}"
                conn.execute(
                    """
                    INSERT INTO project_events (id, project_id, event_type, event_summary, payload_json, created_at)
                    VALUES (?, ?, 'job_checkpoint', ?, ?, ?)
                    """,
                    (
                        event_id,
                        job.project_id,
                        f"Job '{job.job_type}' checkpoint: {stage} ({completed_units}/{total_units})",
                        cp_json,
                        now,
                    ),
                )

        return self.get_job(job_id)

    def get_checkpoint(self, job_id: str) -> Optional[Dict[str, Any]]:
        """Retrieve latest execution checkpoint for a job."""
        job = self.get_job(job_id)
        return job.checkpoint_data

    def can_dispatch_job(
        self,
        job_type: str,
        max_concurrent: Optional[int] = None,
    ) -> Tuple[bool, str]:
        """Verify concurrency limits and host hardware resource thresholds before dispatching heavy task."""
        # Check active running jobs of this type
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT COUNT(*) as cnt FROM jobs WHERE status = 'running' AND job_type = ?",
                (job_type,),
            ).fetchone()
            active_count = row["cnt"] if row else 0

        limit = max_concurrent if max_concurrent is not None else 1
        if active_count >= limit:
            return False, f"Concurrency limit reached for '{job_type}' ({active_count}/{limit} active)."

        # Check host CPU & RAM pressure via psutil if available (skipped in testing environment to avoid test runner CPU contention)
        if psutil is not None and getattr(self.settings, "environment", "") != "testing" and not os.environ.get("PYTEST_CURRENT_TEST"):
            try:
                vm = psutil.virtual_memory()
                if vm.percent > 98.0 and vm.available < 256 * 1024 * 1024:
                    return False, f"Host memory pressure ({vm.percent:.1f}% used, {vm.available // (1024 * 1024)}MB available), holding new jobs."
                cpu = psutil.cpu_percent(interval=None)
                if cpu > 98.0:
                    return False, f"Host CPU saturated ({cpu:.1f}% used > 98%), holding new jobs."
            except Exception as e:
                logger.warning("Resource check failed: %s", e)

        return True, "Dispatch capacity available."

    def get_next_queued_job(self) -> Optional[JobRecord]:
        """Retrieve highest priority queued job according to priority and FIFO scheduling."""
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE status = 'queued' ORDER BY priority DESC, created_at ASC LIMIT 1"
            ).fetchone()
            return self._row_to_record(row) if row else None

    def cleanup_stale_queued_jobs(self, max_queued_age_seconds: float = 1800.0) -> List[str]:
        """Detect and mark any jobs that remained in 'queued' without worker dispatch beyond timeout."""
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat()
        stale_ids: List[str] = []
        with sqlite_session(self.db_path) as conn:
            rows = conn.execute(
                "SELECT id, created_at, job_type FROM jobs WHERE status = 'queued'"
            ).fetchall()
            for r in rows:
                jid = r["id"]
                cat = r["created_at"]
                age = 0.0
                if cat:
                    try:
                        cat_dt = datetime.fromisoformat(cat.replace("Z", "+00:00"))
                        age = (now_dt - cat_dt).total_seconds()
                    except Exception:
                        pass
                if age > max_queued_age_seconds:
                    timeout_msg = f"Job timed out in queue: no worker claimed this task within {int(max_queued_age_seconds)}s."
                    conn.execute(
                        """
                        UPDATE jobs
                        SET status = 'failed',
                            error_message = ?,
                            current_stage = 'queue_timeout',
                            updated_at = ?,
                            completed_at = ?
                        WHERE id = ? AND status = 'queued'
                        """,
                        (timeout_msg, now, now, jid),
                    )
                    stale_ids.append(jid)
        return stale_ids

    def claim_next_queued_job(self, worker_id: str = "worker_default") -> Optional[JobRecord]:
        """Atomically claim the highest-priority, oldest queued job whose capacity is available."""
        now = datetime.now(timezone.utc).isoformat()
        current_pid = os.getpid()
        with sqlite_session(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT id, job_type FROM jobs 
                WHERE status = 'queued' AND job_type IN ('export_render', 'candidate_generation', 'media_analysis', 'timeline_render')
                ORDER BY priority DESC, created_at ASC
                """
            ).fetchall()
            for r in rows:
                jid = r["id"]
                jtype = r["job_type"]
                can_dispatch, _ = self.can_dispatch_job(jtype)
                if not can_dispatch:
                    continue
                cur = conn.execute(
                    """
                    UPDATE jobs
                    SET status = 'running',
                        started_at = COALESCE(started_at, ?),
                        worker_id = ?,
                        worker_pid = ?,
                        current_stage = 'running',
                        updated_at = ?
                    WHERE id = ? AND status = 'queued'
                    """,
                    (now, worker_id, current_pid, now, jid),
                )
                if cur.rowcount == 1:
                    return self.get_job(jid)
        return None

    def dispatch_queued_jobs(self) -> List[JobRecord]:
        """Process queue: cleans up stale jobs, checks stalls, and claims available queued jobs."""
        self.cleanup_stale_queued_jobs(max_queued_age_seconds=1800.0)
        dispatched: List[JobRecord] = []
        while True:
            job = self.claim_next_queued_job()
            if not job:
                break
            dispatched.append(job)
            self._execute_claimed_job_async(job)
        return dispatched

    def _execute_claimed_job_async(self, job: JobRecord) -> None:
        """Spawn background execution thread for a claimed job."""
        import threading

        def _worker():
            try:
                register_live_worker(job.id)
                if job.job_type == "export_render":
                    from app.services.export_service import ExportService
                    svc = ExportService(settings=self.settings, db_path=self.db_path)
                    svc.execute_render_job(job.id)
                elif job.job_type == "candidate_generation":
                    from app.services.highlight_discovery import HighlightDiscoveryEngine
                    engine = HighlightDiscoveryEngine(settings=self.settings, db_path=self.db_path)
                    cfg = job.input_config
                    media_asset_id = cfg.get("media_asset_id", job.media_asset_id or "")
                    results = engine.discover_highlights(
                        project_id=job.project_id or "default",
                        media_asset_id=media_asset_id,
                        analysis_run_id=cfg.get("analysis_run_id"),
                        job_id=job.id,
                        creative_direction=cfg.get("creative_direction", "best_overall"),
                        aspect_ratio=cfg.get("aspect_ratio", "9:16"),
                        min_duration=cfg.get("min_duration"),
                        max_duration=cfg.get("max_duration"),
                        target_clip_count=cfg.get("target_clip_count"),
                        duration_preference=cfg.get("duration_preference", "ai_best_duration"),
                        novelty_mode=cfg.get("novelty_mode", "strict"),
                        generation_type=cfg.get("generation_type"),
                        use_ai_explanations=cfg.get("use_ai_explanations", True),
                        selected_scene_ids=cfg.get("selected_scene_ids"),
                        excluded_scene_ids=cfg.get("excluded_scene_ids"),
                        force_rediscovery=cfg.get("force_rediscovery"),
                        custom_weights=cfg.get("custom_weights"),
                        min_score=cfg.get("min_score", 0.0),
                        min_separation_seconds=cfg.get("min_separation_seconds", 0.0),
                        edit_mode=cfg.get("edit_mode", "single"),
                        artistic_style=cfg.get("artistic_style", "natural"),
                        story_mode=cfg.get("story_mode", "auto"),
                    )
                    if cfg.get("auto_render") and results:
                        try:
                            from app.services.export_service import ExportService
                            from app.models.export import RenderExportRequest
                            exp_svc = ExportService(settings=self.settings, db_path=self.db_path)
                            preset_map = {
                                "9:16": "shorts_reels_9_16",
                                "1:1": "square_1_1",
                                "16:9": "landscape_16_9",
                                "4:5": "portrait_4_5",
                            }
                            target_preset = preset_map.get(cfg.get("aspect_ratio", "9:16"), "shorts_reels_9_16")
                            for c_item in results:
                                cid = c_item.get("id")
                                if cid:
                                    try:
                                        exp_svc.submit_export_job(
                                            project_id=job.project_id or "default",
                                            request=RenderExportRequest(
                                                candidate_id=cid,
                                                preset_id=target_preset,
                                            ),
                                            auto_dispatch=False,
                                        )
                                    except Exception:
                                        pass
                        except Exception:
                            pass
                    self.complete_job(job.id, result_summary={"status": "completed", "count": len(results)})
                elif job.job_type == "media_analysis":
                    from app.services.analysis_pipeline import VideoAnalysisPipeline
                    pipeline = VideoAnalysisPipeline(settings=self.settings, db_path=self.db_path)
                    run_id = job.input_config.get("run_id")
                    if run_id:
                        import asyncio
                        asyncio.run(pipeline.execute_analysis(run_id, job_id=job.id))
                    else:
                        raise ValueError(f"Job {job.id} missing run_id in input_config.")
                elif job.job_type == "timeline_render":
                    from app.models.export import STANDARD_EXPORT_PRESETS
                    from app.models.timeline import TimelineRenderRequest
                    from app.services.timeline_renderer import TimelineRenderer

                    tl_renderer = TimelineRenderer(settings=self.settings, db_path=self.db_path)
                    cfg = job.input_config or {}
                    tl_id = cfg.get("timeline_id")
                    if not tl_id:
                        raise ValueError(f"Job {job.id} missing timeline_id in input_config.")
                    preset_id = str(cfg.get("preset_id") or "shorts_reels_9_16")
                    preset = STANDARD_EXPORT_PRESETS.get(preset_id) or STANDARD_EXPORT_PRESETS["shorts_reels_9_16"]
                    req_obj = TimelineRenderRequest(
                        preset_id=preset_id,
                        title=cfg.get("title"),
                        crf=cfg.get("crf"),
                        include_audio=bool(cfg.get("include_audio", True)),
                        acceleration_mode=cfg.get("acceleration_mode", "auto"),
                    )
                    tl_renderer._execute_timeline_render(
                        job_id=job.id,
                        project_id=job.project_id or "default",
                        timeline_id=tl_id,
                        preset=preset,
                        request=req_obj,
                    )
                else:
                    raise ValueError(f"Unsupported job type for background execution: '{job.job_type}'")
            except Exception as exc:
                logger.exception("Background execution of claimed job %s failed: %s", job.id, exc)
                try:
                    cur_job = self.get_job(job.id)
                    if cur_job.status not in ("cancelling", "cancelled", "paused"):
                        self.fail_job(job.id, str(exc))
                except Exception:
                    pass
            finally:
                unregister_live_worker(job.id)
                try:
                    self.dispatch_queued_jobs()
                except Exception:
                    pass

        t = threading.Thread(target=_worker, name=f"worker-{job.id}", daemon=True)
        t.start()

    def recover_interrupted_jobs(self) -> List[str]:
        """Detect and mark any jobs left 'running' or 'cancelling' from an unclean backend crash.
        
        Checks checkpoint data and preserves intermediate artifacts for idempotent resume.
        """
        now = datetime.now(timezone.utc).isoformat()
        recovered_ids: List[str] = []
        # First cleanup any jobs left queued beyond stale timeout across sessions
        stale_queued = self.cleanup_stale_queued_jobs(max_queued_age_seconds=1800.0)
        recovered_ids.extend(stale_queued)
        with sqlite_session(self.db_path) as conn:
            rows = conn.execute(
                "SELECT id, status, checkpoint_data_json, job_type FROM jobs WHERE status IN ('running', 'cancelling')"
            ).fetchall()
            for r in rows:
                jid = r["id"]
                has_cp = bool(r["checkpoint_data_json"])
                err_msg = (
                    "Backend restarted while job was active. Checkpoint preserved for resume."
                    if has_cp
                    else "Backend process restarted while job was active."
                )
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = 'interrupted',
                        error_message = ?,
                        current_stage = 'interrupted',
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (err_msg, now, jid),
                )
                try:
                    conn.execute(
                        """
                        UPDATE analysis_runs
                        SET status = 'interrupted',
                            error_message = ?,
                            current_stage = 'interrupted',
                            updated_at = ?,
                            completed_at = COALESCE(completed_at, ?)
                        WHERE job_id = ? AND status IN ('running', 'pending', 'queued')
                        """,
                        (err_msg, now, now, jid),
                    )
                    conn.execute(
                        """
                        UPDATE exports
                        SET status = 'failed',
                            error_message = ?,
                            completed_at = COALESCE(completed_at, ?)
                        WHERE render_job_id = ? AND status IN ('rendering', 'queued')
                        """,
                        (err_msg, now, jid),
                    )
                except Exception:
                    pass
                recovered_ids.append(jid)

            # Reconcile any orphaned analysis_runs or exports whose jobs are already terminal or missing
            try:
                conn.execute(
                    """
                    UPDATE analysis_runs
                    SET status = 'interrupted',
                        error_message = 'Process was interrupted during previous session.',
                        current_stage = 'interrupted',
                        updated_at = ?,
                        completed_at = COALESCE(completed_at, ?)
                    WHERE (status = 'running')
                       OR (status IN ('pending', 'queued') AND (job_id IS NULL OR job_id NOT IN (SELECT id FROM jobs WHERE status = 'queued')))
                    """,
                    (now, now),
                )
                conn.execute(
                    """
                    UPDATE exports
                    SET status = 'failed',
                        error_message = 'Render process was interrupted during previous session.',
                        completed_at = COALESCE(completed_at, ?)
                    WHERE (status = 'rendering')
                       OR (status = 'queued' AND (render_job_id IS NULL OR render_job_id NOT IN (SELECT id FROM jobs WHERE status = 'queued')))
                    """,
                    (now,),
                )
            except Exception:
                pass
        return recovered_ids

    def get_queue_stats(self) -> dict:
        """Calculate aggregate job counts across all execution statuses and job types."""
        with sqlite_session(self.db_path) as conn:
            rows = conn.execute("SELECT status, job_type, id FROM jobs").fetchall()
            stats = {
                "total_jobs": len(rows),
                "queued": 0,
                "running": 0,
                "paused": 0,
                "completed": 0,
                "failed": 0,
                "cancelled": 0,
                "by_type": {},
                "active_job_ids": [],
            }
            for r in rows:
                status = r["status"]
                jtype = r["job_type"]
                jid = r["id"]

                # Group statuses
                if status == "running":
                    stats["running"] += 1
                    stats["active_job_ids"].append(jid)
                elif status == "paused":
                    stats["paused"] += 1
                    stats["active_job_ids"].append(jid)
                elif status in ("queued", "pending"):
                    stats["queued"] += 1
                elif status == "completed":
                    stats["completed"] += 1
                elif status in ("failed", "interrupted"):
                    stats["failed"] += 1
                elif status in ("cancelled", "cancelling"):
                    stats["cancelled"] += 1

                stats["by_type"][jtype] = stats["by_type"].get(jtype, 0) + 1

            return stats

    def get_job_logs(self, job_id: str) -> dict:
        """Retrieve detailed timeline logs and execution messages for a job."""
        job = self.get_job(job_id)
        logs: List[str] = [
            f"[{job.created_at}] Job '{job.id}' created (type: {job.job_type}, priority: {job.priority})."
        ]

        if job.started_at:
            logs.append(f"[{job.started_at}] Worker started execution. PID: {job.worker_pid or 'local'}.")
        if job.current_stage:
            logs.append(f"[{job.updated_at}] Current stage: '{job.current_stage}' (Progress: {job.progress_pct:.1f}%).")

        # Pull any related project events
        with sqlite_session(self.db_path) as conn:
            events = conn.execute(
                "SELECT event_type, event_summary, created_at FROM project_events WHERE payload_json LIKE ? ORDER BY created_at ASC",
                (f"%{job_id}%",),
            ).fetchall()
            for ev in events:
                logs.append(f"[{ev['created_at']}] {ev['event_type'].upper()}: {ev['event_summary']}")

        if job.completed_at and job.status == "completed":
            logs.append(f"[{job.completed_at}] Job completed successfully.")
        elif job.completed_at and job.status in ("failed", "interrupted"):
            logs.append(f"[{job.completed_at}] Job ended with status '{job.status}'.")
        if job.cancelled_at:
            logs.append(f"[{job.cancelled_at}] Job cancelled by user.")
        if job.error_message:
            logs.append(f"[{job.updated_at}] ERROR: {job.error_message}")

        return {
            "job_id": job.id,
            "job_type": job.job_type,
            "status": job.status,
            "current_stage": job.current_stage,
            "progress_percent": job.progress_pct,
            "error_message": job.error_message,
            "logs": logs,
            "created_at": job.created_at,
            "started_at": job.started_at,
            "completed_at": job.completed_at,
        }

    def record_heartbeat(
        self,
        job_id: str,
        progress_pct: Optional[float] = None,
        stage: Optional[str] = None,
        stage_details: Optional[Dict[str, Any]] = None,
    ) -> JobRecord:
        """Record periodic worker heartbeat, updating updated_at and optional checkpoint data for running jobs only."""
        job = self.get_job(job_id)
        if job.status in ("completed", "cancelled", "failed", "cancelling", "interrupted", "paused"):
            # Terminal, cancelling, and paused states must never be mutated by late worker heartbeats
            return job

        # Enforce monotonic non-decreasing progress and 99.0% cap during heartbeat
        effective_pct = None
        if progress_pct is not None:
            pct_val = float(progress_pct)
            if job.progress_pct is not None:
                pct_val = max(float(job.progress_pct), pct_val)
            effective_pct = round(min(99.0, max(0.0, pct_val)), 1)

        now = datetime.now(timezone.utc).isoformat()
        with sqlite_session(self.db_path) as conn:
            if stage_details is not None:
                cp_row = conn.execute("SELECT checkpoint_data_json FROM jobs WHERE id = ?", (job_id,)).fetchone()
                existing_cp = {}
                if cp_row and cp_row["checkpoint_data_json"]:
                    try:
                        existing_cp = json.loads(cp_row["checkpoint_data_json"])
                    except Exception:
                        existing_cp = {}
                existing_cp["last_heartbeat"] = now
                existing_cp["stage_details"] = stage_details
                if stage:
                    existing_cp["stage"] = stage
                if effective_pct is not None:
                    existing_cp["progress_pct"] = effective_pct
                conn.execute(
                    """
                    UPDATE jobs
                    SET updated_at = ?,
                        progress_pct = COALESCE(?, progress_pct),
                        current_stage = COALESCE(?, current_stage),
                        checkpoint_data_json = ?
                    WHERE id = ? AND status = 'running'
                    """,
                    (now, effective_pct, stage, json.dumps(existing_cp), job_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE jobs
                    SET updated_at = ?,
                        progress_pct = COALESCE(?, progress_pct),
                        current_stage = COALESCE(?, current_stage)
                    WHERE id = ? AND status = 'running'
                    """,
                    (now, effective_pct, stage, job_id),
                )
        try:
            self.dispatch_queued_jobs()
        except Exception:
            pass
        return self.get_job(job_id)

    def start_job(self, job_id: str, stage: str = "running", worker_pid: Optional[int] = None) -> JobRecord:
        """Convenience method to transition a queued job to running."""
        return self.transition_job_state(job_id, "running", stage=stage, worker_pid=worker_pid)

    def complete_job(self, job_id: str, result_summary: Optional[dict] = None) -> JobRecord:
        """Convenience method to transition an active job to completed."""
        job = self.get_job(job_id)
        if job.status == "completed":
            return job
        if job.status in ("cancelled", "failed"):
            raise AppError(
                code="INVALID_JOB_TRANSITION",
                message=f"Cannot transition job {job_id} from terminal '{job.status}' to 'completed'.",
                status_code=400,
            )
        return self.transition_job_state(
            job_id, "completed", progress_pct=100.0, stage="completed", result_metadata=result_summary, error_message=None
        )

    def fail_job(self, job_id: str, error_message: str) -> JobRecord:
        """Convenience method to transition a job to failed with an error message."""
        job = self.get_job(job_id)
        if job.status == "completed":
            raise AppError(
                code="INVALID_JOB_TRANSITION",
                message=f"Cannot transition job {job_id} from 'completed' to 'failed'.",
                status_code=400,
            )
        if job.status in ("failed", "cancelled"):
            return job
        return self.transition_job_state(job_id, "failed", error_message=error_message, stage="failed")

    def check_stalled_jobs(self, timeout_seconds: float = 600.0) -> List[str]:
        """Detect and mark jobs that stopped sending heartbeats while in running status."""
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat()
        current_backend_pid = os.getpid()
        stalled_ids: List[str] = []
        # Also clean up any jobs that remained queued beyond stale threshold
        stale_queued = self.cleanup_stale_queued_jobs(max_queued_age_seconds=1800.0)
        stalled_ids.extend(stale_queued)
        with sqlite_session(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT id, status, updated_at, worker_pid, current_stage, progress_pct 
                FROM jobs 
                WHERE status = 'running'
                """
            ).fetchall()
            for r in rows:
                jid = r["id"]
                upd = r["updated_at"]
                pid = r["worker_pid"]
                stage = r["current_stage"]
                pct = r["progress_pct"] if r["progress_pct"] is not None else 0.0

                # 1. Never mark completed or 100% jobs as stalled
                if stage == "completed" or pct >= 100.0:
                    continue

                is_stalled = False
                age = 0.0
                if upd:
                    try:
                        upd_dt = datetime.fromisoformat(upd.replace("Z", "+00:00"))
                        age = (now_dt - upd_dt).total_seconds()
                    except Exception:
                        pass

                # Normalize pid to integer if possible
                numeric_pid: Optional[int] = None
                if pid is not None:
                    try:
                        numeric_pid = int(pid)
                    except (ValueError, TypeError):
                        numeric_pid = None

                # 2. Check worker process liveness ONLY if worker_pid is a dedicated external/child process (pid != current_backend_pid)
                if numeric_pid is not None and numeric_pid != current_backend_pid and psutil is not None:
                    try:
                        if psutil.pid_exists(numeric_pid):
                            # Dedicated child worker process (e.g. ffmpeg.exe) is still actively running in OS
                            # Only stall if completely silent for over 30 minutes
                            if age > 1800.0:
                                is_stalled = True
                        else:
                            # Dedicated child process PID is truly terminated from OS
                            # Allow 30s buffer for orchestrator thread to finalize
                            if age > 30.0:
                                is_stalled = True
                    except Exception:
                        pass
                else:
                    # In-process worker thread (pid == current_backend_pid or non-numeric/None like 'local')
                    # Governed by timeout_seconds (default 600s / 10 min)
                    if age > timeout_seconds:
                        is_stalled = True

                if is_stalled:
                    stalled_pct = min(pct, 99.0)
                    stall_msg = f"Job stalled: no worker heartbeat or progress update for {int(age)}s."
                    conn.execute(
                        """
                        UPDATE jobs
                        SET status = 'failed',
                            error_message = ?,
                            current_stage = 'stalled_timeout',
                            progress_pct = ?,
                            updated_at = ?,
                            completed_at = ?
                        WHERE id = ? AND status = 'running' AND (current_stage != 'completed' AND progress_pct < 100.0)
                        """,
                        (stall_msg, stalled_pct, now, now, jid),
                    )
                    try:
                        conn.execute(
                            """
                            UPDATE analysis_runs
                            SET status = 'failed',
                                error_message = ?,
                                current_stage = 'stalled_timeout',
                                updated_at = ?,
                                completed_at = COALESCE(completed_at, ?)
                            WHERE job_id = ? AND status IN ('running', 'pending', 'queued')
                            """,
                            (stall_msg, now, now, jid),
                        )
                        conn.execute(
                            """
                            UPDATE exports
                            SET status = 'failed',
                                error_message = ?,
                                completed_at = COALESCE(completed_at, ?)
                            WHERE render_job_id = ? AND status IN ('rendering', 'queued')
                            """,
                            (stall_msg, now, jid),
                        )
                    except Exception:
                        pass
                    stalled_ids.append(jid)
        return stalled_ids

    def _row_to_record(self, row) -> JobRecord:
        keys = row.keys() if hasattr(row, "keys") else []
        cp_data = None
        if "checkpoint_data_json" in keys and row["checkpoint_data_json"]:
            try:
                cp_data = json.loads(row["checkpoint_data_json"])
            except Exception:
                cp_data = None

        media_asset_id = row["media_asset_id"] if "media_asset_id" in keys else None
        parent_job_id = row["parent_job_id"] if "parent_job_id" in keys else None
        video_title = row["video_title"] if "video_title" in keys else None

        input_cfg = json.loads(row["input_config_json"] or "{}")
        if not media_asset_id:
            media_asset_id = input_cfg.get("media_asset_id") or input_cfg.get("asset_id")
        if not video_title:
            video_title = input_cfg.get("video_title") or input_cfg.get("filename") or input_cfg.get("title")

        return JobRecord(
            id=row["id"],
            project_id=row["project_id"],
            job_type=row["job_type"],
            status=row["status"],
            priority=row["priority"],
            progress_pct=row["progress_pct"],
            current_stage=row["current_stage"],
            worker_id=row["worker_id"],
            worker_pid=row["worker_pid"],
            input_config=input_cfg,
            result_metadata=json.loads(row["result_metadata_json"])
            if row["result_metadata_json"]
            else None,
            error_message=row["error_message"],
            retry_count=row["retry_count"],
            max_attempts=row["max_attempts"],
            created_at=row["created_at"],
            started_at=row["started_at"],
            completed_at=row["completed_at"],
            cancellation_requested_at=row["cancellation_requested_at"],
            cancelled_at=row["cancelled_at"],
            updated_at=row["updated_at"],
            checkpoint_data=cp_data,
            media_asset_id=media_asset_id,
            parent_job_id=parent_job_id,
            video_title=video_title,
        )
