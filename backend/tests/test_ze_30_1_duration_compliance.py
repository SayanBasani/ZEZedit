"""Tests for ZE-30.1: Short Output Truncation Fix (parallel_comparison & moment_highlight + true dual-track duration)."""

from __future__ import annotations

import shutil
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.services.advanced_visual_planner import plan_parallel_comparison_segments
from app.services.creative_style_planner import CoreStylePlannerService, CreativeGenerateRequest
from app.services.universal_moment_index import MomentIndexEntry


def _make_pool(dur_each: float = 2.0, n: int = 8) -> list[MomentIndexEntry]:
    return [
        MomentIndexEntry(
            id=f"m_{i}",
            media_asset_id="v1",
            analysis_run_id="r1",
            scene_index=i,
            start_time=float(i * 40.0 + 10.0),
            end_time=float(i * 40.0 + 10.0 + dur_each),
            duration=dur_each,
            motion_score=0.92 - i * 0.03,
            camera_shot="medium",
            character_count=2,
            interaction_mode="action",
            summary_text=f"Scene {i}",
        )
        for i in range(n)
    ]


@pytest.mark.parametrize("layout_mode", ["split_vertical", "side_by_side", "pip", "sequential"])
@pytest.mark.parametrize("target_dur", [12.0, 30.0, 40.0])
def test_parallel_comparison_fills_full_target_duration_from_2s_scenes(layout_mode: str, target_dur: float):
    pool = _make_pool(dur_each=2.0, n=8)
    segs = plan_parallel_comparison_segments(
        pool,
        layout_mode=layout_mode,
        canvas_width=1080,
        canvas_height=1920,
        target_duration_sec=target_dur,
        media_durations={"v1": 400.0},
    )
    assert len(segs) == 2
    if layout_mode == "sequential":
        total = segs[0].timeline_duration + segs[1].timeline_duration
        assert total == pytest.approx(target_dur, abs=0.1)
    else:
        assert segs[0].timeline_duration == pytest.approx(target_dur, abs=0.1)
        assert segs[1].timeline_duration == pytest.approx(target_dur, abs=0.1)
        # Panels from the same episode must NOT overlap each other
        ov = max(0.0, min(segs[0].source_out, segs[1].source_out) - max(segs[0].source_in, segs[1].source_in))
        assert ov == 0.0


def test_parallel_comparison_and_moment_highlight_end_to_end_durations(tmp_path: Path):
    storage_root = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_root)
    layout.ensure_directories()
    run_migrations(layout.db_file, Path(__file__).resolve().parent.parent / "migrations")
    settings = Settings(storage_root=str(storage_root))
    now = datetime.now(timezone.utc).isoformat()

    with sqlite_session(layout.db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES ('p1', 'ZE301', 'p1', ?, ?)",
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, metadata_json, created_at, updated_at
            ) VALUES ('v1', 'p1', 'ep.mkv', 'media/p1/ep.mkv', 0, 'video', 1024, 300.0, 1920, 1080, 24.0, 'h264', 'aac', 'available', 'ready', '{}', ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            "INSERT INTO analysis_runs (id, media_asset_id, project_id, status, profile, progress_pct, stage_details_json, created_at, updated_at) VALUES ('r1', 'v1', 'p1', 'completed', 'balanced', 100.0, '{}', ?, ?)",
            (now, now),
        )
        # Peak scene is 13.43s (matching live DB bug), others are 2.0s
        scenes = [(0, 100.0, 113.43, 0.95), (1, 180.0, 182.0, 0.90), (2, 240.0, 242.0, 0.85)]
        for idx, st, et, mot in scenes:
            conn.execute(
                "INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at) VALUES (?, 'r1', 'v1', ?, ?, ?, ?, ?, ?)",
                (f"vs_{idx}", idx, st, et, st + 1.0, mot, now),
            )
            conn.execute(
                """
                INSERT INTO scene_narrative_metadata (
                    id, analysis_run_id, media_asset_id, scene_id, scene_index, start_time, end_time,
                    motion_score, camera_shot, character_count, interaction_mode,
                    character_ids_json, signals_json, prosody_json, summary_text, created_at
                ) VALUES (?, 'r1', 'v1', ?, ?, ?, ?, ?, 'medium', 2, 'action', '[]', '{}', '{}', ?, ?)
                """,
                (f"snm_{idx}", f"vs_{idx}", idx, st, et, mot, f"Moment {idx}", now),
            )
        conn.commit()

    planner = CoreStylePlannerService(settings=settings, db_path=layout.db_file)
    for target in (12.0, 30.0, 40.0):
        mh = planner.generate(
            CreativeGenerateRequest(
                project_id="p1", media_asset_ids=["v1"], primary_style_id="moment_highlight",
                target_duration_sec=target, music_mode="none", compile_timeline=False, save_to_db=False,
            )
        )
        assert mh.plan.total_duration_seconds == pytest.approx(target, abs=0.1)
        assert mh.plan.segments[0].source_in >= 0.0
        assert mh.plan.segments[0].source_out <= 300.0

        pc = planner.generate(
            CreativeGenerateRequest(
                project_id="p1", media_asset_ids=["v1"], primary_style_id="parallel_comparison",
                layout_mode="split_vertical", target_duration_sec=target, music_mode="none",
                compile_timeline=False, save_to_db=False,
            )
        )
        # Simultaneous dual-track must NOT double-count secondary track in total_duration_seconds!
        assert pc.plan.total_duration_seconds == pytest.approx(target, abs=0.1)
        assert len(pc.plan.segments) == 2


LIVE_DB = Path(r"D:\ZezEdit\storage\db\zezedit.db")


@pytest.mark.skipif(not LIVE_DB.is_file(), reason="Live DB not available")
def test_ze30_1_live_db_copy_fixes_all_short_duration_offenders():
    tmp_dir = Path(tempfile.mkdtemp(prefix="zezedit_ze301_"))
    try:
        tmp_db = tmp_dir / "zezedit.db"
        src = sqlite3.connect(f"file:{LIVE_DB.as_posix()}?mode=ro", uri=True)
        dst = sqlite3.connect(str(tmp_db))
        src.backup(dst)
        src.close()
        asset = dst.execute(
            """
            SELECT m.id, m.project_id FROM media_assets m
            JOIN analysis_runs r ON r.media_asset_id = m.id AND r.status='completed'
            WHERE m.media_type='video'
            ORDER BY (SELECT COUNT(*) FROM video_scenes vs WHERE vs.media_asset_id = m.id) DESC
            LIMIT 1
            """
        ).fetchone()
        dst.close()
        if not asset:
            pytest.skip("No analyzed video in live DB")
        mid, pid = str(asset[0]), str(asset[1])
        planner = CoreStylePlannerService(settings=Settings(storage_root=r"D:\ZezEdit\storage"), db_path=tmp_db)
        for style_id in ("parallel_comparison", "moment_highlight", "gaming_montage"):
            for target in (12.0, 30.0, 40.0):
                resp = planner.generate(
                    CreativeGenerateRequest(
                        project_id=pid, media_asset_ids=[mid], primary_style_id=style_id,
                        target_duration_sec=target, music_mode="auto", compile_timeline=False,
                        save_to_db=False, avoid_prior_segments=False,
                    )
                )
                actual = float(resp.plan.total_duration_seconds or 0.0)
                assert actual >= target * 0.85, f"{style_id} target={target}s returned short {actual}s"
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
