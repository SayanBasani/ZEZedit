import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services.creative_style_planner import CoreStylePlannerService, CreativeGenerateRequest


def _seed_multi_scene_video(db_path: Path, media_path: Path) -> tuple[str, str]:
    pid = "proj_novelty_test"
    mid = "med_novelty_test"
    now = "2026-12-26T00:00:00+00:00"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, description, created_at, updated_at, storage_subdir) VALUES (?, ?, ?, ?, ?, ?)",
            (pid, "Novelty Test", "", now, now, pid),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 0, 'video', 1024, 60.0, 1280, 720, 24.0, 'h264', 'aac', 'available', 'extracted', '{}', 'none', ?, ?)
            """,
            (mid, pid, "sample.mp4", str(media_path), now, now),
        )
        conn.execute(
            "INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at) VALUES (?, ?, ?, 'completed', ?, ?)",
            ("run_1", pid, mid, now, now),
        )
        for i in range(10):
            s_t = float(i * 6.0)
            e_t = s_t + 5.5
            conn.execute(
                """
                INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at)
                VALUES (?, 'run_1', ?, ?, ?, ?, ?, ?, ?)
                """,
                (f"sc_{i}", mid, i, s_t, e_t, s_t + 2.5, 0.9 - i * 0.02, now),
            )
        conn.commit()
    return pid, mid


def test_repeat_creative_style_runs_avoid_prior_segments(tmp_path: Path):
    storage_root = tmp_path / "storage"
    storage_root.mkdir()
    media_file = storage_root / "sample.mp4"
    media_file.write_bytes(b"\x00" * 1024)
    settings = Settings(storage_root=str(storage_root))
    app = create_app(settings)
    with TestClient(app):
        db_path = Path(settings.storage_root) / "db" / "zezedit.db"
        pid, mid = _seed_multi_scene_video(db_path, media_file)
        planner = CoreStylePlannerService(settings=settings, db_path=db_path)

        req = CreativeGenerateRequest(
            project_id=pid,
            media_asset_ids=[mid],
            primary_style_id="multi_clip_storytelling",
            target_duration_sec=15.0,
            compile_timeline=False,
            save_to_db=True,
            avoid_prior_segments=True,
        )

        res1 = planner.generate(req)
        seg1_windows = {(round(s.source_in, 1), round(s.source_out, 1)) for s in res1.plan.segments}
        assert len(seg1_windows) >= 1

        res2 = planner.generate(req)
        seg2_windows = {(round(s.source_in, 1), round(s.source_out, 1)) for s in res2.plan.segments}
        assert len(seg2_windows) >= 1

        # Second run must select fresh, non-overlapping segment windows
        assert seg1_windows.isdisjoint(seg2_windows), f"Expected disjoint windows, got {seg1_windows} vs {seg2_windows}"
