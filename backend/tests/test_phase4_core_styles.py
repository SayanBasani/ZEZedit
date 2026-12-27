"""Phase 4 tests: ZE-4.1 to ZE-4.4 Core Narrative, Action, Character & Music-Driven Styles + Real Renders."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.main import create_app
from app.models.export import STANDARD_EXPORT_PRESETS
from app.models.timeline import TimelineRecord
from app.services.output_validator import OutputValidator
from app.services.timeline_renderer import TimelineRenderer


def _setup_env(tmp_path: Path):
    storage_root = tmp_path / "storage"
    db_dir = storage_root / "db"
    db_dir.mkdir(parents=True, exist_ok=True)
    db_path = db_dir / "zezedit.db"
    run_migrations(db_path, Path(__file__).resolve().parents[1] / "migrations")
    return Settings(storage_root=storage_root), db_path


def _seed_rich_project(db_path: Path, video_path: Path, second_video_path: Path):
    now = "2026-12-25T18:30:00Z"
    with sqlite_session(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, status, storage_subdir, project_config_json, created_at, updated_at) "
            "VALUES ('proj_p4', 'Core Styles', 'active', 'proj_p4', '{}', ?, ?)",
            (now, now),
        )
        for mid, vp in (("vid_main", video_path), ("vid_alt", second_video_path)):
            conn.execute(
                """
                INSERT INTO media_assets (
                    id, project_id, original_filename, storage_path, is_external, media_type,
                    file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                    availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
                ) VALUES (?, 'proj_p4', ?, ?, 0, 'video', ?, 3.0, 640, 360, 30.0, 'h264', 'aac',
                          'available', 'extracted', '{}', 'none', ?, ?)
                """,
                (mid, vp.name, str(vp), vp.stat().st_size, now, now),
            )
            conn.execute(
                "INSERT INTO analysis_runs (id, project_id, media_asset_id, status, profile, config_json, progress_pct, created_at, updated_at) "
                "VALUES (?, 'proj_p4', ?, 'completed', 'balanced', '{}', 100.0, ?, ?)",
                (f"run_{mid}", mid, now, now),
            )

        scenes = [
            # Calm friendship moment (vid_main)
            (
                "s1", "run_vid_main", "vid_main", 0, 0.0, 1.0, 0.20, 2, "duo", ["char_hero", "char_ally"],
                {"emotions": {"joy": 0.9, "compassion": 0.85}, "actions": {"celebration_triumph": 0.6}, "genres": {"emotional": 0.7}},
                "Two friends celebrate together smiling warmly",
            ),
            # High action sword/combat scene (vid_main, char_hero)
            (
                "s2", "run_vid_main", "vid_main", 1, 1.0, 2.0, 0.93, 1, "solo", ["char_hero"],
                {"emotions": {"determination": 0.9, "confidence_attitude": 0.85}, "actions": {"physical_action_combat": 0.96, "transformation_reveal": 0.8}, "genres": {"action": 0.98}},
                "Hero unleashed combat strike and aura transformation",
            ),
            # Dramatic confrontation (vid_main, char_villain)
            (
                "s3", "run_vid_main", "vid_main", 2, 2.0, 3.0, 0.55, 2, "duo", ["char_hero", "char_villain"],
                {"emotions": {"anger": 0.92, "fear_tension": 0.7}, "actions": {"confrontation_argument": 0.90}, "genres": {"dramatic": 0.95}},
                "Rival villain confrontation and fierce betrayal",
            ),
            # Extra explosion burst on second video source (vid_alt)
            (
                "s4", "run_vid_alt", "vid_alt", 0, 0.2, 1.6, 0.96, 1, "solo", ["char_hero"],
                {"emotions": {"determination": 0.8}, "actions": {"explosion_impact": 0.95, "physical_action_combat": 0.88}, "genres": {"action": 0.94}},
                "Explosive impact clash in second clip",
            ),
        ]
        for row in scenes:
            conn.execute(
                """
                INSERT INTO scene_narrative_metadata (
                    id, analysis_run_id, media_asset_id, scene_index, start_time, end_time,
                    motion_score, camera_shot, character_count, interaction_mode,
                    character_ids_json, signals_json, prosody_json, summary_text, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'medium', ?, ?, ?, ?, '{}', ?, ?)
                """,
                (
                    row[0], row[1], row[2], row[3], row[4], row[5], row[6],
                    row[7], row[8], json.dumps(row[9]), json.dumps(row[10]), row[11], now,
                ),
            )

        conn.execute(
            "INSERT INTO narrative_characters (id, analysis_run_id, media_asset_id, character_key, appearance_count, descriptor_json, first_seen_time, last_seen_time, created_at) "
            "VALUES ('c_h', 'run_vid_main', 'vid_main', 'char_hero', 3, ?, 0.0, 3.0, ?)",
            (json.dumps({"display_name": "Kuro"}), now),
        )
        conn.execute(
            "INSERT INTO narrative_characters (id, analysis_run_id, media_asset_id, character_key, appearance_count, descriptor_json, first_seen_time, last_seen_time, created_at) "
            "VALUES ('c_v', 'run_vid_main', 'vid_main', 'char_villain', 1, ?, 2.0, 3.0, ?)",
            (json.dumps({"display_name": "Rival"}), now),
        )
        conn.commit()


def test_ze_4_1_to_4_4_all_eight_core_styles_and_real_renders(tmp_path: Path):
    vid1 = Path(__file__).resolve().parents[2] / "scratch" / "test_fixtures_p5" / "f01_landscape_16_9.mp4"
    vid2 = Path(__file__).resolve().parents[2] / "scratch" / "test_fixtures_p5" / "f08_scene_cuts.mp4"
    mp3 = Path(__file__).resolve().parents[2] / "scratch" / "test_fixtures_p5" / "f07_bgm_track.mp3"
    if not vid1.exists() or not vid2.exists() or not mp3.exists():
        pytest.skip("Required fixtures missing")

    settings, db_path = _setup_env(tmp_path)
    _seed_rich_project(db_path, vid1, vid2)

    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        with open(mp3, "rb") as fh:
            r_up = client.post(
                "/api/v1/projects/proj_p4/music/upload",
                files={"file": ("bgm.mp3", fh, "audio/mpeg")},
                data={"title": "Phase 4 Beat"},
            )
        assert r_up.status_code == 201
        music_track = r_up.json()

        # ZE-4.1 Style 2: Moment Highlight (emotional funny picks joy/friendship; dramatic picks confrontation)
        r_hl = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "proj_p4",
                "media_asset_ids": ["vid_main"],
                "primary_style_id": "moment_highlight",
                "highlight_category": "funny",
                "target_duration_sec": 3.0,
            },
        )
        assert r_hl.status_code == 200, r_hl.text
        assert len(r_hl.json()["plan"]["segments"]) == 1
        assert r_hl.json()["plan"]["style"]["subtitles_enabled"] is False

        # ZE-4.1 Style 1: Multi-Clip Storytelling with 'betrayal' theme
        r_story = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "proj_p4",
                "media_asset_ids": ["vid_main"],
                "primary_style_id": "multi_clip_storytelling",
                "theme": "betrayal",
                "target_duration_sec": 3.0,
                "avoid_prior_segments": False,
            },
        )
        assert r_story.status_code == 200
        assert len(r_story.json()["plan"]["segments"]) >= 2

        # ZE-4.2 Style 8: Action Compilation across TWO video sources (multi-source)
        r_acomp = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "proj_p4",
                "media_asset_ids": ["vid_main", "vid_alt"],
                "primary_style_id": "action_compilation",
                "target_duration_sec": 3.5,
            },
        )
        assert r_acomp.status_code == 200
        assert {s["source_media_id"] for s in r_acomp.json()["plan"]["segments"]}.issubset({"vid_main", "vid_alt"})

        # ZE-4.2 Style 3 & Style 4: Action & Music Sync + Anime/Cartoon Action
        for style_id in ("action_music_sync", "anime_cartoon_action"):
            r_act = client.post(
                "/api/v1/styles/generate",
                json={
                    "project_id": "proj_p4",
                    "media_asset_ids": ["vid_main", "vid_alt"],
                    "primary_style_id": style_id,
                    "music_track_id": music_track["id"],
                    "target_duration_sec": 3.0,
                    "cut_density": "high",
                },
            )
            assert r_act.status_code == 200, r_act.text
            assert r_act.json()["music_analysis"]["bpm"] > 0
            assert r_act.json()["plan"]["music_media_id"] == music_track["media_asset_id"]

        # ZE-4.3 Style 5: Character Edit with renamed 'Kuro' entity override
        r_char = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "proj_p4",
                "media_asset_ids": ["vid_main"],
                "primary_style_id": "character_edit",
                "character_key": "char_hero",
                "theme": "transformation",
                "music_track_id": music_track["id"],
                "target_duration_sec": 3.0,
            },
        )
        assert r_char.status_code == 200, r_char.text
        assert r_char.json()["selected_character"] == "Kuro"

        # ZE-4.4 Styles 9 & 18: Beat-Sync Edit & Music-Driven Visual Montage
        r_bs = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "proj_p4",
                "media_asset_ids": ["vid_main", "vid_alt"],
                "primary_style_id": "beat_sync",
                "music_track_id": music_track["id"],
                "target_duration_sec": 3.0,
                "cut_density": "high",
            },
        )
        assert r_bs.status_code == 200

        r_mdm = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "proj_p4",
                "media_asset_ids": ["vid_main"],
                "primary_style_id": "music_driven_montage",
                "music_track_id": music_track["id"],
                "target_duration_sec": 3.0,
                "canvas_width": 720,
                "canvas_height": 1280,
            },
        )
        assert r_mdm.status_code == 200
        mdm_timeline = TimelineRecord(**r_mdm.json()["timeline"])

    # Real FFmpeg render of generated Music-Driven Visual Montage timeline -> OutputValidator
    with sqlite_session(db_path) as conn:
        m_row = conn.execute(
            "SELECT storage_path FROM media_assets WHERE id = ?",
            (music_track["media_asset_id"],),
        ).fetchone()
        music_path = Path(str(m_row[0]))

    renderer = TimelineRenderer(settings=settings, db_path=db_path)
    out_mp4 = tmp_path / "phase4_music_montage.mp4"
    preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"].model_copy(
        update={"target_width": 720, "target_height": 1280, "fps": 30.0}
    )
    cmd, exp_dur = renderer._compile_ffmpeg_command(
        timeline=mdm_timeline,
        media_paths={"vid_main": vid1, music_track["media_asset_id"]: music_path},
        media_info={
            "vid_main": {"has_audio": True, "width": 640, "height": 360, "duration": 3.0},
            music_track["media_asset_id"]: {"has_audio": True, "duration": music_track["duration_seconds"]},
        },
        preset=preset,
        output_path=out_mp4,
        job_temp_dir=tmp_path / "render_tmp",
        include_audio=True,
    )
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, f"FFmpeg failed:\n{proc.stderr}"
    validator = OutputValidator(ffprobe_path=settings.ffprobe_path, ffmpeg_path=settings.ffmpeg_path)
    details = validator.validate_export(
        out_mp4,
        expected_duration=exp_dur,
        expected_width=720,
        expected_height=1280,
    )
    assert details.is_valid is True, f"Validation errors: {details.errors}"
    assert details.playable is True
