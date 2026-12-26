"""Phase 9 backend test: Timeline render job persistence & interrupted recovery (ZE-9.2)."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.main import create_app
from app.services.jobs import JobOrchestrator
from app.services.media_probe import probe_media_file
from app.services.output_validator import OutputValidator


def test_ze_9_2_timeline_render_interrupted_recovery(tmp_path: Path):
    vid = Path(__file__).resolve().parents[2] / "scratch" / "test_fixtures_p5" / "f01_landscape_16_9.mp4"
    if not vid.exists():
        pytest.skip("Required fixture missing")

    storage_root = tmp_path / "storage"
    db_dir = storage_root / "db"
    db_dir.mkdir(parents=True, exist_ok=True)
    db_path = db_dir / "zezedit.db"
    run_migrations(db_path, Path(__file__).resolve().parents[1] / "migrations")
    settings = Settings(storage_root=storage_root)

    pr = probe_media_file(vid, ffprobe_path=settings.ffprobe_path)
    now = "2026-12-26T01:05:00Z"
    with sqlite_session(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, status, storage_subdir, project_config_json, created_at, updated_at) "
            "VALUES ('proj_rec', 'Recovery Test', 'active', 'proj_rec', '{}', ?, ?)",
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
            ) VALUES ('med_rec', 'proj_rec', ?, ?, 0, 'video', ?, ?, ?, ?, ?, ?, ?, 'available', 'extracted', '{}', 'none', ?, ?)
            """,
            (
                vid.name,
                str(vid),
                vid.stat().st_size,
                float(pr.duration_seconds or 3.0),
                pr.width or 640,
                pr.height or 360,
                float(pr.fps or 30.0),
                pr.video_codec or "h264",
                pr.audio_codec,
                now,
                now,
            ),
        )
        conn.execute(
            "INSERT INTO analysis_runs (id, project_id, media_asset_id, status, profile, config_json, progress_pct, created_at, updated_at) "
            "VALUES ('run_rec', 'proj_rec', 'med_rec', 'completed', 'balanced', '{}', 100.0, ?, ?)",
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO scene_narrative_metadata (
                id, analysis_run_id, media_asset_id, scene_index, start_time, end_time,
                motion_score, camera_shot, character_count, interaction_mode,
                character_ids_json, signals_json, prosody_json, summary_text, created_at
            ) VALUES ('sc_rec_1', 'run_rec', 'med_rec', 0, 0.0, 2.5, 0.7, 'medium', 1, 'solo', '[]',
                      ?, '{}', 'Scene for job recovery', ?)
            """,
            (json.dumps({"emotions": {"determination": 0.8}, "actions": {}, "genres": {"dramatic": 0.8}}), now),
        )
        conn.commit()

    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        # 1. Generate creative sequence with compiled editable timeline
        r_gen = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "proj_rec",
                "media_asset_ids": ["med_rec"],
                "primary_style_id": "moment_highlight",
                "target_duration_sec": 3.0,
                "canvas_width": 720,
                "canvas_height": 1280,
            },
        )
        assert r_gen.status_code == 200, r_gen.text
        tl_id = r_gen.json()["plan"]["timeline_id"]
        assert tl_id

        # 2. Simulate an interrupted timeline_render job from a prior process crash
        orch = JobOrchestrator(settings=settings, db_path=db_path)
        interrupted_job = orch.create_job(
            job_type="timeline_render",
            project_id="proj_rec",
            media_asset_id="med_rec",
            input_config={
                "timeline_id": tl_id,
                "preset_id": "shorts_reels_9_16",
                "title": "Recovered Render MP4",
                "crf": 22,
                "include_audio": True,
                "acceleration_mode": "cpu",
            },
            auto_dispatch=False,
        )
        orch.transition_job_state(interrupted_job.id, "running", progress_pct=35.0, stage="rendering_timeline")
        recovered_ids = orch.recover_interrupted_jobs()
        assert interrupted_job.id in recovered_ids
        assert orch.get_job(interrupted_job.id).status == "interrupted"

        # 3. Retry via HTTP API (/jobs/{id}/retry?new_attempt=true) and wait for background FFmpeg render
        r_retry = client.post(f"/api/v1/jobs/{interrupted_job.id}/retry?new_attempt=true")
        assert r_retry.status_code == 200, r_retry.text
        new_job_id = r_retry.json()["id"]
        assert new_job_id != interrupted_job.id

        deadline = time.time() + 45.0
        final_job = None
        while time.time() < deadline:
            r_poll = client.get(f"/api/v1/jobs/{new_job_id}")
            assert r_poll.status_code == 200
            final_job = r_poll.json()
            if final_job["status"] in {"completed", "failed"}:
                break
            time.sleep(0.5)

        assert final_job is not None
        assert final_job["status"] == "completed", final_job
        out_path = Path(final_job["result_metadata"]["output_path"])
        assert out_path.is_file()
        val = OutputValidator(ffprobe_path=settings.ffprobe_path, ffmpeg_path=settings.ffmpeg_path).validate_export(
            out_path,
            expected_duration=float(final_job["result_metadata"].get("duration") or 3.0),
            expected_width=1080,
            expected_height=1920,
        )
        assert val.is_valid is True, val.errors
