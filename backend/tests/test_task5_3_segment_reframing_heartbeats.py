"""Task 5.3 tests: segment-only reframing for montages and render watchdog heartbeats."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.services.export_service import ExportService
from app.services.framing_engine import CropKeyframe


def test_resolve_keyframes_tracks_only_active_montage_segments_with_heartbeats(tmp_path: Path):
    db_path = tmp_path / "test_reframe.db"
    run_migrations(db_path, Path(r"D:\ZezEdit\backend\migrations"))

    svc = ExportService(db_path=db_path)
    svc.jobs = MagicMock()
    svc.reframing_service = MagicMock()

    calls = []

    def fake_plan(**kwargs):
        calls.append((kwargs["start_time"], kwargs["end_time"], kwargs["candidate_id"]))
        ms = kwargs["start_time"]
        me = kwargs["end_time"]
        return SimpleNamespace(
            keyframes=[
                CropKeyframe(timestamp=ms, crop_x=100, crop_y=0, crop_w=405, crop_h=720),
                CropKeyframe(timestamp=me, crop_x=120, crop_y=0, crop_w=405, crop_h=720),
            ]
        )

    svc.reframing_service.analyze_and_create_plan.side_effect = fake_plan

    montage_segments = [
        {"start_time": 21.0, "end_time": 26.0},
        {"start_time": 580.0, "end_time": 586.0},
        {"start_time": 1130.0, "end_time": 1135.0},
    ]

    with sqlite_session(db_path) as conn:
        kfs = svc._resolve_keyframes(
            conn=conn,
            project_id="proj_1",
            media_asset_id="med_1",
            candidate_id="cand_1",
            plan_id=None,
            revision_id=None,
            target_aspect="9:16",
            start_time=21.0,
            end_time=1135.0,
            source_w=1280,
            source_h=720,
            clip_edit=None,
            job_id="job_1",
            montage_segments=montage_segments,
        )

    # Must NEVER scan the 1114s outer span [21.0, 1135.0]
    assert calls == [(21.0, 26.0, None), (580.0, 586.0, None), (1130.0, 1135.0, None)]
    assert len(kfs) == 6
    # Heartbeat emitted before and after each segment + initial check
    assert svc.jobs.record_heartbeat.call_count >= 7


def test_resolve_keyframes_montage_falls_back_per_segment_on_error(tmp_path: Path):
    db_path = tmp_path / "test_reframe_fb.db"
    run_migrations(db_path, Path(r"D:\ZezEdit\backend\migrations"))

    svc = ExportService(db_path=db_path)
    svc.jobs = MagicMock()
    svc.reframing_service = MagicMock()
    svc.reframing_service.analyze_and_create_plan.side_effect = [
        RuntimeError("OpenCV unavailable on seg 1"),
        SimpleNamespace(
            keyframes=[CropKeyframe(timestamp=500.0, crop_x=200, crop_y=0, crop_w=405, crop_h=720)]
        ),
    ]

    montage_segments = [
        {"start_time": 10.0, "end_time": 15.0},
        {"start_time": 500.0, "end_time": 505.0},
    ]

    with sqlite_session(db_path) as conn:
        kfs = svc._resolve_keyframes(
            conn=conn,
            project_id="proj_1",
            media_asset_id="med_1",
            candidate_id="cand_1",
            plan_id=None,
            revision_id=None,
            target_aspect="9:16",
            start_time=10.0,
            end_time=505.0,
            source_w=1280,
            source_h=720,
            clip_edit=None,
            job_id="job_2",
            montage_segments=montage_segments,
        )

    assert len(kfs) == 4
    assert kfs[0].timestamp == 10.0
    assert kfs[-1].timestamp == 500.0
    assert kfs[-1].crop_x == 200
