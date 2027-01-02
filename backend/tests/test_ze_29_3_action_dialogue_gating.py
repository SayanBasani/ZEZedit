"""ZE-29.3 Tests: Stricter Action-vs-Dialogue Gating & OP/ED Exclusion."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.services.creative_style_planner import CoreStylePlannerService, CreativeGenerateRequest
from app.services.universal_moment_index import MomentIndexEntry
from app.services.viral_style_planner import _score_impact


def _setup_temp_db(tmp_path: Path) -> tuple[Settings, Path]:
    storage_root = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_root)
    layout.ensure_directories()
    run_migrations(layout.db_file, Path(__file__).resolve().parent.parent / "migrations")
    return Settings(storage_root=str(storage_root)), layout.db_file


def test_viral_score_impact_strongly_penalizes_dialogue_and_pan():
    fight = MomentIndexEntry(
        id="f1", media_asset_id="ep", analysis_run_id="r", scene_index=1,
        start_time=200.0, end_time=204.0, duration=4.0, motion_score=0.90,
        camera_shot="medium", character_count=2, interaction_mode="action",
        actions={"physical_action_combat": 0.85},
        anime_action_score=0.72,
        flash_timestamps=[201.5],
        audio_impact_timestamps=[201.55],
    )
    talking_high_cut = MomentIndexEntry(
        id="t1", media_asset_id="ep", analysis_run_id="r", scene_index=2,
        start_time=120.0, end_time=124.0, duration=4.0, motion_score=0.80,
        camera_shot="closeup", character_count=1, interaction_mode="dialogue",
        actions={"physical_action_combat": 0.30},
        anime_action_score=0.35,  # Expressive talking gestures, no hits
    )
    pan_no_hit = MomentIndexEntry(
        id="p1", media_asset_id="ep", analysis_run_id="r", scene_index=3,
        start_time=150.0, end_time=154.0, duration=4.0, motion_score=0.85,
        camera_shot="wide", character_count=0, interaction_mode="scenery",
        actions={},
        anime_action_score=0.40,
        camera_pan_suspect=True,
    )
    s_fight = _score_impact(fight)
    s_talk = _score_impact(talking_high_cut)
    s_pan = _score_impact(pan_no_hit)
    assert s_fight > s_talk + 0.45, f"Fight ({s_fight}) should strongly outscore talking ({s_talk})"
    assert s_fight > s_pan + 0.55, f"Fight ({s_fight}) should strongly outscore pan ({s_pan})"


def test_action_family_blocks_op_ed_and_high_speech_talking_scenes(tmp_path: Path):
    settings, db_path = _setup_temp_db(tmp_path)
    now = datetime.now(timezone.utc).isoformat()
    with sqlite_session(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES ('p1', 'ZE293', 'p1', ?, ?)",
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, metadata_json, created_at, updated_at
            ) VALUES ('m1', 'p1', 'mashle.mkv', 'media/p1/mashle.mkv', 0, 'video', 1024, 1400.0, 1920, 1080, 24.0, 'h264', 'aac', 'available', 'ready', '{}', ?, ?)
            """,
            (now, now),
        )
        stage_details = {
            "anime_action_telemetry": {
                "op_ed_windows": [{"start_time": 30.0, "end_time": 115.0, "kind": "op"}],
                "flash_timestamps": [301.2, 401.2, 501.2, 601.2],
                "scene_action_weights": {
                    "1": 0.90,  # OP scene inside 30..115s — must be blocked!
                    "2": 0.48,  # Heavy talking scene with NO hits — must be blocked!
                    "3": 0.45,  # Heavy talking scene with NO hits — must be blocked!
                    "4": 0.85,  # Real fight
                    "5": 0.82,  # Real fight
                    "6": 0.80,  # Real fight
                    "7": 0.78,  # Real fight
                },
            }
        }
        conn.execute(
            "INSERT INTO analysis_runs (id, media_asset_id, project_id, status, profile, progress_pct, stage_details_json, created_at, updated_at) VALUES ('r1', 'm1', 'p1', 'completed', 'balanced', 100.0, ?, ?, ?)",
            (json.dumps(stage_details), now, now),
        )
        # Transcript covers 100% of scenes 2 & 3 (heavy dialogue)
        conn.execute(
            "INSERT INTO transcript_segments (id, analysis_run_id, media_asset_id, start_time, end_time, text, created_at) VALUES ('ts1', 'r1', 'm1', 180.0, 260.0, 'Just two characters talking calmly for a long time.', ?)",
            (now,),
        )
        scenes_data = [
            (1, 45.0, 49.0, 1.0, "scenery"),
            (2, 190.0, 194.0, 0.95, "group"),
            (3, 210.0, 214.0, 0.95, "duo"),
            (4, 300.0, 304.0, 0.90, "solo"),
            (5, 400.0, 404.0, 0.88, "duo"),
            (6, 500.0, 504.0, 0.86, "solo"),
            (7, 600.0, 604.0, 0.84, "group"),
        ]
        for idx, st, et, mot, mode in scenes_data:
            conn.execute(
                "INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at) VALUES (?, 'r1', 'm1', ?, ?, ?, ?, ?, ?)",
                (f"vs_{idx}", idx, st, et, st + 1.5, mot, now),
            )
            conn.execute(
                """
                INSERT INTO scene_narrative_metadata (
                    id, analysis_run_id, media_asset_id, scene_id, scene_index, start_time, end_time,
                    motion_score, camera_shot, character_count, interaction_mode,
                    character_ids_json, signals_json, prosody_json, summary_text, created_at
                ) VALUES (?, 'r1', 'm1', ?, ?, ?, ?, ?, 'medium', 1, ?, '[]', '{}', '{}', ?, ?)
                """,
                (f"snm_{idx}", f"vs_{idx}", idx, st, et, mot, mode, f"Scene {idx}", now),
            )

    planner = CoreStylePlannerService(settings=settings, db_path=db_path)
    res = planner.generate(
        CreativeGenerateRequest(
            project_id="p1",
            media_asset_ids=["m1"],
            primary_style_id="velocity_edit",
            target_duration_sec=14.0,
            compile_timeline=False,
            save_to_db=False,
            music_mode="none",
        )
    )
    picked_starts = [round(s.source_in, 1) for s in res.plan.segments]
    assert 45.0 not in picked_starts, f"OP scene (45s) leaked into velocity_edit: {picked_starts}"
    assert 190.0 not in picked_starts and 210.0 not in picked_starts, f"Talking scenes leaked: {picked_starts}"
    assert all(st >= 300.0 for st in picked_starts), f"Expected only genuine fight scenes >=300s, got {picked_starts}"
