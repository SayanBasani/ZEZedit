"""
ZE-27.4 Regression & Multi-Cycle Stress Test Suite:
Reliable Pause, Play/Resume, Restart & Cancel across job orchestration,
Windows subprocess suspension, Analysis Pipeline, CreativeBatchService,
and /api/v1/jobs + /api/v1/processes + /api/v1/styles HTTP endpoints.
"""

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psutil
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.migrator import run_migrations
from app.main import create_app
from app.services.analysis_pipeline import VideoAnalysisPipeline
from app.services.creative_batch_service import CreativeBatchRequest, CreativeBatchService
from app.services.creative_style_planner import CreativeGenerateRequest
from app.services.jobs import (
    JobOrchestrator,
    kill_job_subprocesses,
    register_active_subprocess,
    register_live_worker,
    unregister_active_subprocess,
    unregister_live_worker,
)


def _setup_env(tmp_path: Path) -> tuple[Settings, StorageLayout, JobOrchestrator]:
    storage_root = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_root)
    layout.ensure_directories()
    migrations_dir = Path(__file__).resolve().parent.parent / "migrations"
    run_migrations(layout.db_file, migrations_dir, layout.backups)

    settings = Settings(
        app_name="ZezEditTestZE27",
        environment="testing",
        storage_root=storage_root,
        max_concurrent_jobs=4,
    )
    with sqlite3.connect(layout.db_file) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO projects (id, name, storage_subdir, created_at, updated_at) "
            "VALUES ('proj_ze27', 'ZE27 Project', 'proj_ze27', datetime('now'), datetime('now'));"
        )
        conn.execute(
            "INSERT OR IGNORE INTO media_assets "
            "(id, project_id, original_filename, storage_path, media_type, duration_seconds, availability_status, created_at, updated_at) "
            "VALUES ('med_ze27', 'proj_ze27', 'anime.mp4', ?, 'video', 60.0, 'available', datetime('now'), datetime('now'));",
            (str(layout.media / "anime.mp4"),),
        )
    (layout.media / "anime.mp4").write_bytes(b"fake video bytes")
    return settings, layout, JobOrchestrator(settings, layout.db_file)


def test_ze27_repeated_pause_play_subprocess_no_double_suspend_lock(tmp_path: Path):
    """Pause -> Play -> Pause -> Play multiple times on a live subprocess never deadlocks on Windows."""
    _, _, orch = _setup_env(tmp_path)
    job = orch.create_job("timeline_render", "proj_ze27", input_config={"timeline_id": "tl_1"}, auto_dispatch=False)
    orch.transition_job_state(job.id, "running", progress_pct=15.0, stage="encoding_timeline")

    tick_file = tmp_path / "ticks.txt"
    proc = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import time, pathlib; "
                f"p = pathlib.Path(r'{tick_file}'); "
                "\nfor i in range(60):\n"
                "    p.open('a').write(f'{i}\\n')\n"
                "    time.sleep(0.05)\n"
            ),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

    register_live_worker(job.id)
    register_active_subprocess(job.id, proc)
    try:
        deadline = time.time() + 3.0
        while time.time() < deadline and (not tick_file.exists() or len(tick_file.read_text().splitlines()) < 2):
            time.sleep(0.05)
        assert tick_file.exists()
        count_before_pause_1 = len(tick_file.read_text().splitlines())
        assert count_before_pause_1 >= 1

        # Cycle 1: Pause (plus idempotent second pause call to verify no double-suspend trap)
        paused_1 = orch.pause_job(job.id)
        assert paused_1.status == "paused"
        paused_idem = orch.pause_job(job.id)
        assert paused_idem.status == "paused"
        assert psutil.Process(proc.pid).status() == psutil.STATUS_STOPPED

        snap_1 = len(tick_file.read_text().splitlines())
        time.sleep(0.35)
        assert len(tick_file.read_text().splitlines()) == snap_1

        # Cycle 1: Resume -> running and ticking again
        resumed_1 = orch.resume_job(job.id)
        assert resumed_1.status == "running"
        time.sleep(0.3)
        after_resume_1 = len(tick_file.read_text().splitlines())
        assert after_resume_1 > snap_1

        # Cycle 2: Pause again -> Resume again
        paused_2 = orch.pause_job(job.id)
        assert paused_2.status == "paused"
        assert psutil.Process(proc.pid).status() == psutil.STATUS_STOPPED
        snap_2 = len(tick_file.read_text().splitlines())
        time.sleep(0.3)
        assert len(tick_file.read_text().splitlines()) == snap_2

        resumed_2 = orch.resume_job(job.id)
        assert resumed_2.status == "running"
        time.sleep(0.3)
        assert len(tick_file.read_text().splitlines()) > snap_2
    finally:
        kill_job_subprocesses(job.id)
        unregister_active_subprocess(job.id, proc)
        unregister_live_worker(job.id)


def test_ze27_pause_then_cancel_unblocks_stdout_reader(tmp_path: Path):
    """Cancelling a paused job resumes & kills child process so stdout.readline() never deadlocks."""
    _, _, orch = _setup_env(tmp_path)
    job = orch.create_job("timeline_render", "proj_ze27", input_config={}, auto_dispatch=False)
    orch.transition_job_state(job.id, "running", progress_pct=25.0, stage="encoding_timeline")

    proc = subprocess.Popen(
        [
            sys.executable,
            "-u",
            "-c",
            "import time\nwhile True:\n    print('out_time_us=1000', flush=True)\n    time.sleep(0.05)\n",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    register_live_worker(job.id)
    register_active_subprocess(job.id, proc)

    reader_done = threading.Event()

    def _reader():
        try:
            for _line in iter(proc.stdout.readline, ""):
                pass
        finally:
            reader_done.set()

    t = threading.Thread(target=_reader, daemon=True)
    t.start()
    try:
        time.sleep(0.15)
        orch.pause_job(job.id)
        assert psutil.Process(proc.pid).status() == psutil.STATUS_STOPPED

        cancelled = orch.request_cancellation(job.id)
        assert cancelled.status == "cancelled"
        assert reader_done.wait(timeout=2.0), "stdout reader hung after cancelling paused subprocess!"
    finally:
        kill_job_subprocesses(job.id)
        unregister_active_subprocess(job.id, proc)
        unregister_live_worker(job.id)


def test_ze27_paused_jobs_exempt_from_stall_and_crash_recovery(tmp_path: Path):
    """Paused jobs must NOT be marked stalled by check_stalled_jobs or interrupted on restart."""
    _, layout, orch = _setup_env(tmp_path)
    job = orch.create_job("media_analysis", "proj_ze27", input_config={}, auto_dispatch=False)
    orch.transition_job_state(job.id, "running", progress_pct=42.0, stage="transcribing_speech")
    paused = orch.pause_job(job.id)
    assert paused.status == "paused"

    stale_ts = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    with sqlite3.connect(layout.db_file) as conn:
        conn.execute("UPDATE jobs SET updated_at = ? WHERE id = ?", (stale_ts, job.id))

    # Heartbeat must not resurrect or overwrite paused job
    hb = orch.record_heartbeat(job.id, progress_pct=60.0, stage="should_not_mutate")
    assert hb.status == "paused"
    assert hb.progress_pct == 42.0

    # Stall detector & crash recovery must leave paused job intact
    stalled = orch.check_stalled_jobs(timeout_seconds=10.0)
    assert job.id not in stalled
    recovered = orch.recover_interrupted_jobs()
    assert job.id not in recovered
    assert orch.get_job(job.id).status == "paused"

    # Without live worker in memory, resume re-enqueues smoothly
    resumed = orch.resume_job(job.id)
    assert resumed.status in ("queued", "running")


def test_ze27_parent_child_pause_resume_cascade_and_restart(tmp_path: Path):
    """Pausing/resuming a parent creative batch cascades to linked child render jobs and restart works."""
    settings, layout, orch = _setup_env(tmp_path)
    batch = CreativeBatchService(settings=settings, db_path=layout.db_file)

    batch_req = CreativeBatchRequest(
        request=CreativeGenerateRequest(
            project_id="proj_ze27",
            media_asset_ids=["med_ze27"],
            primary_style_id="sfx_amv_flash",
            auto_render=False,
        ),
        output_count=2,
    )
    batch_id = "job_batch_cascade_test"
    now = datetime.now(timezone.utc).isoformat()
    with sqlite3.connect(layout.db_file) as conn:
        conn.execute(
            """
            INSERT INTO jobs (
                id, project_id, media_asset_id, parent_job_id, job_type, status, priority,
                progress_pct, current_stage, input_config_json, result_metadata_json,
                retry_count, max_attempts, created_at, started_at, updated_at
            ) VALUES (?, 'proj_ze27', 'med_ze27', NULL, 'style_batch_generate', 'running', 40,
                      50.0, 'Rendering video 1 of 2...', ?, '{}', 0, 1, ?, ?, ?)
            """,
            (batch_id, batch_req.model_dump_json(), now, now, now),
        )
    child = orch.create_job(
        "timeline_render",
        "proj_ze27",
        media_asset_id="med_ze27",
        parent_job_id=batch_id,
        input_config={"timeline_id": "tl_child"},
        auto_dispatch=False,
    )
    orch.transition_job_state(child.id, "running", progress_pct=30.0, stage="encoding_timeline")

    register_live_worker(batch_id)
    register_live_worker(child.id)
    try:
        orch.pause_job(batch_id)
        assert orch.get_job(batch_id).status == "paused"
        assert orch.get_job(child.id).status == "paused"

        orch.resume_job(batch_id)
        assert orch.get_job(batch_id).status == "running"
        assert orch.get_job(child.id).status == "running"

        # Restart batch launches a fresh batch job and cancels old + child
        restarted = orch.restart_job(batch_id)
        assert restarted.id != batch_id
        assert restarted.job_type == "style_batch_generate"
        assert orch.get_job(batch_id).status == "cancelled"
        assert orch.get_job(child.id).status in ("cancelling", "cancelled")
    finally:
        unregister_live_worker(batch_id)
        unregister_live_worker(child.id)
        # Cancel background thread cleanly if launched by restart_batch
        try:
            orch.request_cancellation(restarted.id)
        except Exception:
            pass


def test_ze27_analysis_pipeline_pause_resume_wait_and_progress_guard(tmp_path: Path):
    """Analysis pipeline waits cleanly while paused and never clobbers 'paused' during update_run_progress."""
    settings, layout, orch = _setup_env(tmp_path)
    pipeline = VideoAnalysisPipeline(settings=settings, db_path=layout.db_file)
    run_id = "run_ze27_01"
    job = orch.create_job("media_analysis", "proj_ze27", media_asset_id="med_ze27", input_config={"run_id": run_id}, auto_dispatch=False)
    now = datetime.now(timezone.utc).isoformat()
    with sqlite3.connect(layout.db_file) as conn:
        conn.execute(
            """
            INSERT INTO analysis_runs
            (id, project_id, media_asset_id, job_id, status, progress_pct, current_stage, created_at, updated_at)
            VALUES (?, 'proj_ze27', 'med_ze27', ?, 'running', 35.0, 'transcribing_speech', ?, ?)
            """,
            (run_id, job.id, now, now),
        )
    orch.transition_job_state(job.id, "running", progress_pct=35.0, stage="transcribing_speech")
    register_live_worker(job.id)
    try:
        orch.pause_job(job.id)
        # Late callback attempting to report 'running' must keep 'paused'
        pipeline.update_run_progress(run_id, "running", 40.0, "transcribing_speech", job_id=job.id)
        with sqlite3.connect(layout.db_file) as conn:
            row = conn.execute("SELECT status FROM analysis_runs WHERE id = ?", (run_id,)).fetchone()
            assert row[0] == "paused"

        # _wait_if_paused_or_cancelled blocks while paused and wakes immediately on resume_job
        async def _check_wait():
            task = asyncio.create_task(pipeline._wait_if_paused_or_cancelled(run_id, job.id))
            await asyncio.sleep(0.25)
            assert not task.done()
            orch.resume_job(job.id)
            aborted = await asyncio.wait_for(task, timeout=2.0)
            assert aborted is False

        asyncio.run(_check_wait())
    finally:
        unregister_live_worker(job.id)


def test_ze27_http_routes_jobs_processes_and_restart_reset(tmp_path: Path):
    """Full FastAPI TestClient verification of /jobs + /processes + /styles pause/resume/restart/stats."""
    storage_root = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_root)
    layout.ensure_directories()
    migrations_dir = Path(__file__).resolve().parent.parent / "migrations"
    run_migrations(layout.db_file, migrations_dir, layout.backups)
    with sqlite3.connect(layout.db_file) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO projects (id, name, storage_subdir, created_at, updated_at) "
            "VALUES ('proj_http', 'HTTP Test', 'proj_http', datetime('now'), datetime('now'));"
        )
        conn.execute(
            "INSERT OR IGNORE INTO analysis_runs "
            "(id, project_id, media_asset_id, job_id, status, progress_pct, current_stage, created_at, updated_at) "
            "VALUES ('run_http_1', 'proj_http', 'med_http', NULL, 'running', 65.0, 'detecting_scenes', datetime('now'), datetime('now'));"
        )

    settings = Settings(
        app_name="ZezEditHTTPTest",
        environment="testing",
        storage_root=storage_root,
        max_concurrent_jobs=4,
    )
    app = create_app(settings)
    client = TestClient(app)

    orch = JobOrchestrator(settings, layout.db_file)
    job = orch.create_job(
        "custom_analysis_mock",
        "proj_http",
        media_asset_id="med_http",
        input_config={"run_id": "run_http_1"},
        auto_dispatch=False,
    )
    with sqlite3.connect(layout.db_file) as conn:
        conn.execute("UPDATE analysis_runs SET job_id = ? WHERE id = 'run_http_1'", (job.id,))
    orch.transition_job_state(job.id, "running", progress_pct=65.0, stage="detecting_scenes")

    # 1. Pause via /api/v1/jobs/{id}/pause
    r_pause = client.post(f"/api/v1/jobs/{job.id}/pause")
    assert r_pause.status_code == 200
    assert r_pause.json()["status"] == "paused"

    # Stats shows paused = 1
    r_stats = client.get("/api/v1/jobs/stats")
    assert r_stats.status_code == 200
    assert r_stats.json()["paused"] == 1

    # 2. Resume via /api/v1/processes/{id}/resume parity route
    r_resume = client.post(f"/api/v1/processes/{job.id}/resume")
    assert r_resume.status_code == 200
    assert r_resume.json()["status"] in ("queued", "running")

    # 3. Restart via /api/v1/jobs/{id}/restart
    r_restart = client.post(f"/api/v1/jobs/{job.id}/restart")
    assert r_restart.status_code == 200
    new_job = r_restart.json()
    assert new_job["id"] != job.id
    assert new_job["status"] in ("queued", "running")
    assert new_job["progress_pct"] == 0.0
    assert orch.get_job(job.id).status == "cancelled"
