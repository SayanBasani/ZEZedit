"""Regression tests for ZE-29.6: Render Heartbeat, Full-Episode Pool, Motion/Intro Gates & Clean Labels."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import uuid

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.services.creative_style_planner import (
    CoreStylePlannerService,
    CreativeGenerateRequest,
)
from app.services.jobs import JobOrchestrator
from app.services.universal_moment_index import (
    MomentIndexEntry,
    MomentSearchRequest,
    UniversalMomentIndexService,
)


def _setup_temp_db(tmp_path: Path) -> tuple[Settings, Path]:
    storage_root = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_root)
    layout.ensure_directories()
    migrations_dir = Path(__file__).resolve().parent.parent / "migrations"
    run_migrations(layout.db_file, migrations_dir)
    settings = Settings(storage_root=str(storage_root))
    return settings, layout.db_file


def _seed_partial_episode(db_path: Path, project_id: str, media_id: str, run_id: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with sqlite_session(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (project_id, "ZE-29.6 Test", project_id, now, now),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, metadata_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 0, 'video', ?, ?, 1920, 1080, 24.0, 'h264', 'aac',
                'available', 'ready', '{}', ?, ?)
            """,
            (media_id, project_id, "ep.mkv", f"media/{project_id}/ep.mkv", 1024, 1400.0, now, now),
        )
        conn.execute(
            """
            INSERT INTO analysis_runs (id, media_asset_id, project_id, status, profile, progress_pct, stage_details_json, created_at, updated_at)
            VALUES (?, ?, ?, 'completed', 'balanced', 100.0, '{}', ?, ?)
            """,
            (run_id, media_id, project_id, now, now),
        )
        # Seed 100 video_scenes (simulating 336-scene episode), with ONLY 10 in scene_narrative_metadata
        for i in range(100):
            s_id = f"sc_{i:03d}"
            start = i * 4.0
            end = start + 3.5
            # Include intro logo (scene 0), frozen scenes (motion=0.00/0.03/0.17), and rich action scenes
            if i == 0:
                chg = 0.95
            elif i in (1, 2, 3):
                chg = 0.02
            else:
                chg = 0.72 if i % 2 == 0 else 0.55
            conn.execute(
                """
                INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (s_id, run_id, media_id, i, start, end, start + 1.5, chg, now),
            )
            if i < 10:
                motion_val = 0.0 if i == 1 else (0.03 if i == 2 else (0.17 if i == 3 else 0.85))
                conn.execute(
                    """
                    INSERT INTO scene_narrative_metadata (
                        id, analysis_run_id, media_asset_id, scene_id, scene_index, start_time, end_time,
                        motion_score, camera_shot, character_count, interaction_mode,
                        character_ids_json, signals_json, prosody_json, summary_text, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'medium', 1, 'action', '[]', '{}', '{}', ?, ?)
                    """,
                    (
                        f"snm_{i:03d}", run_id, media_id, s_id, i, start, end, motion_val,
                        f"Multi-frame strip (50.7 KB, motion={motion_val:.2f}, emotion=neutral_calm, activity=physical_action_combat).",
                        now,
                    ),
                )


def test_timeline_renderer_has_no_broken_update_job_progress_call():
    src = Path(r"D:\ZezEdit\backend\app\services\timeline_renderer.py").read_text(encoding="utf-8")
    assert "update_job_progress(" not in src, "Found nonexistent self.jobs.update_job_progress() call!"
    assert "last_progress_push_mono" in src


def test_moment_index_keeps_unindexed_video_scenes_without_telemetry(tmp_path: Path):
    settings, db_path = _setup_temp_db(tmp_path)
    _seed_partial_episode(db_path, "proj_296", "med_296", "run_296")

    idx = UniversalMomentIndexService(settings=settings, db_path=db_path)
    results = idx.search_moments(MomentSearchRequest(media_asset_ids=["med_296"], limit=500))
    # Previously ONLY 10 rows came back (because `if not tel: continue` dropped 90 un-indexed scenes!)
    assert len(results) == 100, f"Expected all 100 scenes surfaced without telemetry, got {len(results)}"


def test_action_family_drops_intro_and_frozen_scenes_and_cleans_labels(tmp_path: Path):
    settings, db_path = _setup_temp_db(tmp_path)
    _seed_partial_episode(db_path, "proj_296b", "med_296b", "run_296b")

    planner = CoreStylePlannerService(settings=settings, db_path=db_path)
    req = CreativeGenerateRequest(
        project_id="proj_296b",
        media_asset_ids=["med_296b"],
        primary_style_id="velocity_edit",
        target_duration_sec=25.0,
        compile_timeline=False,
        save_to_db=False,
        music_mode="none",
    )
    res = planner.generate(req)
    segs = res.plan.segments
    assert len(segs) >= 3

    for seg in segs:
        # Must NOT pick intro logo (0.0..3.5s) or frozen scenes (change/motion < 0.35)
        assert not (seg.source_in < 5.0 and seg.source_out <= 15.0), f"Intro logo leaked: {seg}"
        m_score = float(seg.metadata.get("motion_score", 1.0)) if seg.metadata else 1.0
        assert m_score >= 0.35, f"Frozen low-motion scene leaked: {seg}"
        # Must NOT expose raw debug telemetry label
        assert "Multi-frame strip" not in seg.label, f"Raw debug label leaked: {seg.label}"
        assert "KB" not in seg.label, f"Raw KB debug label leaked: {seg.label}"


def test_heartbeat_transition_updates_progress_and_timestamp(tmp_path: Path):
    settings, db_path = _setup_temp_db(tmp_path)
    orch = JobOrchestrator(settings, db_path)
    job = orch.create_job(job_type="timeline_render", input_config={"test": True}, auto_dispatch=False)
    orch.transition_job_state(job.id, "running", progress_pct=30.0, stage="rendering_timeline")
    before = orch.get_job(job.id)
    orch.transition_job_state(job.id, "running", progress_pct=62.5, stage="rendering_timeline")
    after = orch.get_job(job.id)
    assert after.status == "running"
    assert after.progress_pct == 62.5
    assert after.updated_at >= before.updated_at


def test_clean_clip_label_helper():
    m_debug = MomentIndexEntry(
        id="m1", media_asset_id="med1", analysis_run_id="r1", scene_index=4,
        start_time=12.3, end_time=15.0, duration=2.7, motion_score=0.9,
        camera_shot="medium", character_count=1, interaction_mode="action",
        summary_text="Multi-frame strip (50.7 KB, motion=1.00, emotion=neutral_calm).",
    )
    assert CoreStylePlannerService._clean_clip_label(m_debug) == "Scene 5 · 12.3s"

    m_real = MomentIndexEntry(
        id="m2", media_asset_id="med1", analysis_run_id="r1", scene_index=7,
        start_time=20.0, end_time=24.0, duration=4.0, motion_score=0.9,
        camera_shot="closeup", character_count=1, interaction_mode="action",
        summary_text="Hero blocks energy slash",
    )
    assert CoreStylePlannerService._clean_clip_label(m_real) == "Hero blocks energy slash"
