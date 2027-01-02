"""Tests for ZE-30.3: job_id log_context in TimelineRenderer, stalled job trace fix, and WinError 10054 filter."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path

from app.core.config import Settings
from app.core.logging import WinError10054Filter, configure_logging, query_structured_logs
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.models.export import STANDARD_EXPORT_PRESETS
from app.models.timeline import TimelineRenderRequest
from app.services.jobs import JobOrchestrator
from app.services.timeline_renderer import TimelineRenderer


def test_ze30_3_winerror_10054_filter_drops_noise_only():
    flt = WinError10054Filter()
    noisy = logging.LogRecord(
        name="asyncio",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="Exception in callback _ProactorBasePipeTransport._call_connection_lost()",
        args=(),
        exc_info=(ConnectionResetError, ConnectionResetError("[WinError 10054] An existing connection was forcibly closed"), None),
    )
    real_err = logging.LogRecord(
        name="asyncio",
        level=logging.ERROR,
        pathname=__file__,
        lineno=2,
        msg="Task exception was never retrieved: RuntimeError('real bug')",
        args=(),
        exc_info=(RuntimeError, RuntimeError("real bug"), None),
    )
    assert flt.filter(noisy) is False
    assert flt.filter(real_err) is True


def test_ze30_3_failed_job_logs_do_not_say_completed_successfully(tmp_path: Path):
    storage_root = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_root)
    layout.ensure_directories()
    run_migrations(layout.db_file, Path(__file__).resolve().parent.parent / "migrations")
    settings = Settings(storage_root=str(storage_root))
    orch = JobOrchestrator(settings=settings, db_path=layout.db_file)
    now = datetime.now(timezone.utc).isoformat()
    with sqlite_session(layout.db_file) as conn:
        conn.execute(
            """
            INSERT INTO jobs (id, job_type, status, priority, progress_pct, current_stage, error_message, started_at, completed_at, created_at, updated_at)
            VALUES ('job_stall_1', 'timeline_render', 'failed', 100, 30.0, 'stalled_timeout', 'Job stalled: no heartbeat for 313s.', ?, ?, ?, ?)
            """,
            (now, now, now, now),
        )
        conn.commit()
    res = orch.get_job_logs("job_stall_1")
    joined = "\n".join(res["logs"])
    assert "Job completed successfully." not in joined
    assert "ended with status 'failed'" in joined
    assert "Job stalled" in joined


def test_ze30_3_timeline_renderer_binds_job_id_in_events_jsonl(tmp_path: Path):
    storage_root = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_root)
    layout.ensure_directories()
    run_migrations(layout.db_file, Path(__file__).resolve().parent.parent / "migrations")
    configure_logging("INFO", log_dir=layout.logs)
    try:
        settings = Settings(storage_root=str(storage_root))
        now = datetime.now(timezone.utc).isoformat()
        with sqlite_session(layout.db_file) as conn:
            conn.execute(
                "INSERT INTO jobs (id, job_type, status, priority, progress_pct, current_stage, created_at, updated_at) VALUES ('job_ctx_42', 'timeline_render', 'queued', 100, 0.0, 'queued', ?, ?)",
                (now, now),
            )
            conn.commit()
        renderer = TimelineRenderer(settings=settings, db_path=layout.db_file)
        # Missing timeline intentionally triggers error inside _execute_timeline_render
        renderer._execute_timeline_render(
            "job_ctx_42",
            "p1",
            "tl_missing",
            STANDARD_EXPORT_PRESETS["shorts_reels_9_16"],
            TimelineRenderRequest(preset_id="shorts_reels_9_16"),
        )
        found = query_structured_logs(layout.logs, job_id="job_ctx_42")
        assert found["total"] >= 2
        assert any("Starting timeline render job job_ctx_42" in r["message"] for r in found["items"])
        assert any(r["level"] == "ERROR" for r in found["items"])
    finally:
        configure_logging("INFO", log_dir=None)
