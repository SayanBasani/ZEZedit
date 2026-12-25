"""Task 5.7 tests: flexible up-to-90s duration bounds and legacy single-cut mode preservation."""

import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import PROJECT_ROOT, Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.main import create_app


def _seed_90s_story(tmp_path: Path):
    settings = Settings(storage_root=tmp_path, environment="test")
    layout = StorageLayout.from_root(tmp_path)
    layout.ensure_directories()
    run_migrations(layout.db_file, PROJECT_ROOT / "backend" / "migrations", layout.backups)

    proj_id = f"proj_{uuid.uuid4().hex[:8]}"
    asset_id = f"med_{uuid.uuid4().hex[:8]}"
    run_id = f"run_{uuid.uuid4().hex[:8]}"

    with sqlite_session(layout.db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES (?, 'Flex90', 'flex90', '2026-01-01', '2026-01-01')",
            (proj_id,),
        )
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, original_filename, storage_path, media_type, duration_seconds, created_at, updated_at)
            VALUES (?, ?, 'story90.mp4', '/tmp/story90.mp4', 'video', 200.0, '2026-01-01', '2026-01-01')
            """,
            (asset_id, proj_id),
        )
        conn.execute(
            """
            INSERT INTO analysis_runs (id, media_asset_id, project_id, status, profile, created_at, updated_at)
            VALUES (?, ?, ?, 'completed', 'balanced', '2026-01-01', '2026-01-01')
            """,
            (run_id, asset_id, proj_id),
        )
        # Seed a continuous 80-second story chapter (should fit under 90s max without 60s rejection!)
        conn.execute(
            """
            INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at)
            VALUES ('sc_80', ?, ?, 0, 10.0, 90.0, 50.0, 0.55, '2026-01-01')
            """,
            (run_id, asset_id),
        )
        conn.execute(
            """
            INSERT INTO speech_turns (id, analysis_run_id, media_asset_id, start_time, end_time, speaker_label, text, segment_ids_json, turn_type, created_at)
            VALUES ('turn_80', ?, ?, 10.0, 90.0, 'Speaker 1', 'Why did the hero guard this valley for twenty long years without telling anyone the truth?! Because the oath bound his family forever!', '[]', 'question', '2026-01-01')
            """,
            (run_id, asset_id),
        )
        conn.execute(
            """
            INSERT INTO transcript_segments (id, analysis_run_id, media_asset_id, start_time, end_time, text, words_json, created_at)
            VALUES ('seg_80', ?, ?, 10.0, 90.0, 'Why did the hero guard this valley for twenty long years without telling anyone the truth?! Because the oath bound his family forever!', '[]', '2026-01-01')
            """,
            (run_id, asset_id),
        )

    return settings, proj_id, asset_id, run_id


def test_api_allows_flexible_90s_duration_and_preserves_legacy_single_cut(tmp_path: Path):
    settings, proj_id, asset_id, run_id = _seed_90s_story(tmp_path)
    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        # 1. Legacy Standard Single Cut with flexible_90s preset (must allow 80s cut without clamping to 60s!)
        resp = client.post(
            f"/api/v1/projects/{proj_id}/media/{asset_id}/highlights/discover",
            json={
                "analysis_run_id": run_id,
                "creative_direction": "dramatic",
                "duration_preference": "flexible_90s",
                "edit_mode": "single",
                "story_mode": "auto",
                "target_clip_count": 2,
                "run_synchronously": True,
                "auto_render": False,
            },
        )
        assert resp.status_code == 202, resp.text
        items = resp.json()
        assert len(items) >= 1
        assert any(65.0 <= it["duration"] <= 90.0 for it in items)
        assert all(it.get("edit_mode", "single") == "single" for it in items)

        # Verify generation run recorded 90.0 max_duration rather than old forced 60.0
        runs_resp = client.get(f"/api/v1/projects/{proj_id}/media/{asset_id}/highlights/runs")
        assert runs_resp.status_code == 200
        runs = runs_resp.json()
        assert runs[0]["duration_preference"] == "flexible_90s"
        assert runs[0]["max_duration"] == 90.0
