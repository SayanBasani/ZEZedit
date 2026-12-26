"""Phase 5 tests: ZE-5.1 Velocity, ZE-5.2 Cinematic Mood/Emotional, ZE-5.3 Match-Cut Transitions, ZE-5.4 Typography/SFX/Parallel/Trailer."""

from __future__ import annotations

import json
import sqlite3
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
from app.services.advanced_visual_planner import CINEMATIC_MOOD_PRESETS, EMOTIONAL_THEMES
from app.services.media_probe import probe_media_file
from app.services.output_validator import OutputValidator
from app.services.timeline_renderer import TimelineRenderer


def _setup_env(tmp_path: Path):
    storage_root = tmp_path / "storage"
    db_dir = storage_root / "db"
    db_dir.mkdir(parents=True, exist_ok=True)
    db_path = db_dir / "zezedit.db"
    run_migrations(db_path, Path(__file__).resolve().parents[1] / "migrations")
    return Settings(storage_root=storage_root), db_path


def _seed_assets(db_path: Path, vid1: Path, vid2: Path):
    now = "2026-12-25T18:50:00Z"
    with sqlite_session(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, status, storage_subdir, project_config_json, created_at, updated_at) "
            "VALUES ('proj_p5', 'Phase 5 Visuals', 'active', 'proj_p5', '{}', ?, ?)",
            (now, now),
        )
        for mid, vp in (("v1", vid1), ("v2", vid2)):
            conn.execute(
                """
                INSERT INTO media_assets (
                    id, project_id, original_filename, storage_path, is_external, media_type,
                    file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                    availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
                ) VALUES (?, 'proj_p5', ?, ?, 0, 'video', ?, 3.0, 640, 360, 30.0, 'h264', 'aac',
                          'available', 'extracted', '{}', 'none', ?, ?)
                """,
                (mid, vp.name, str(vp), vp.stat().st_size, now, now),
            )
            conn.execute(
                "INSERT INTO analysis_runs (id, project_id, media_asset_id, status, profile, config_json, progress_pct, created_at, updated_at) "
                "VALUES (?, 'proj_p5', ?, 'completed', 'balanced', '{}', 100.0, ?, ?)",
                (f"run_{mid}", mid, now, now),
            )

        rows = [
            ("sc1", "run_v1", "v1", 0, 0.0, 1.4, 0.85, {"emotions": {"sadness": 0.9}, "actions": {"physical_action_combat": 0.8}, "genres": {"dramatic": 0.8}}, "Hero opening action"),
            ("sc2", "run_v1", "v1", 1, 1.4, 2.9, 0.65, {"emotions": {"hope": 0.85}, "actions": {"transformation_reveal": 0.75}, "genres": {"emotional": 0.8}}, "Rising hope reveal"),
            ("sc3", "run_v2", "v2", 0, 0.2, 2.0, 0.92, {"emotions": {"determination": 0.9}, "actions": {"explosion_impact": 0.92}, "genres": {"action": 0.9}}, "Explosion clash"),
        ]
        for r in rows:
            conn.execute(
                """
                INSERT INTO scene_narrative_metadata (
                    id, analysis_run_id, media_asset_id, scene_index, start_time, end_time,
                    motion_score, camera_shot, character_count, interaction_mode,
                    character_ids_json, signals_json, prosody_json, summary_text, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'medium', 1, 'solo', '["c1"]', ?, '{}', ?, ?)
                """,
                (r[0], r[1], r[2], r[3], r[4], r[5], r[6], json.dumps(r[7]), r[8], now),
            )
        conn.commit()


def _media_paths_from_db(db_path: Path) -> dict[str, Path]:
    with sqlite_session(db_path) as conn:
        rows = conn.execute("SELECT id, storage_path FROM media_assets").fetchall()
        return {str(r[0]): Path(str(r[1])) for r in rows}


def _render_and_validate(
    settings: Settings,
    db_path: Path,
    timeline: TimelineRecord,
    out_mp4: Path,
    job_temp_dir: Path,
    *,
    width: int = 720,
    height: int = 1280,
):
    renderer = TimelineRenderer(settings=settings, db_path=db_path)
    media_paths = _media_paths_from_db(db_path)
    media_info = {}
    for mid, p in media_paths.items():
        pr = probe_media_file(p, ffprobe_path=settings.ffprobe_path)
        media_info[mid] = {
            "has_audio": pr.audio_stream_count > 0,
            "audio_codec": pr.audio_codec,
            "width": pr.width or 640,
            "height": pr.height or 360,
            "duration": pr.duration_seconds or 3.0,
        }
    preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"].model_copy(
        update={"target_width": width, "target_height": height, "fps": 30.0}
    )
    job_temp_dir.mkdir(parents=True, exist_ok=True)
    cmd, exp_dur = renderer._compile_ffmpeg_command(
        timeline=timeline,
        media_paths=media_paths,
        media_info=media_info,
        preset=preset,
        output_path=out_mp4,
        job_temp_dir=job_temp_dir,
        include_audio=True,
    )
    proc = subprocess.run(cmd, cwd=str(job_temp_dir), capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, f"FFmpeg failed:\n{proc.stderr}"
    val = OutputValidator(ffprobe_path=settings.ffprobe_path, ffmpeg_path=settings.ffmpeg_path)
    details = val.validate_export(out_mp4, expected_duration=exp_dur, expected_width=width, expected_height=height)
    assert details.is_valid is True, f"Validation failed: {details.errors}"
    assert details.playable is True
    return details


def test_ze_5_2_presets_completeness():
    assert len(CINEMATIC_MOOD_PRESETS) == 15
    assert len(EMOTIONAL_THEMES) == 14


def test_ze_5_1_to_5_4_advanced_visual_styles_and_real_renders(tmp_path: Path):
    vid1 = Path(__file__).resolve().parents[2] / "scratch" / "test_fixtures_p5" / "f01_landscape_16_9.mp4"
    vid2 = Path(__file__).resolve().parents[2] / "scratch" / "test_fixtures_p5" / "f08_scene_cuts.mp4"
    if not vid1.exists() or not vid2.exists():
        pytest.skip("Required real video fixtures missing")

    settings, db_path = _setup_env(tmp_path)
    _seed_assets(db_path, vid1, vid2)

    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        # 1. Style 6: Velocity Edit -> speed_segments populated + renders cleanly
        r_vel = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "proj_p5",
                "media_asset_ids": ["v1", "v2"],
                "primary_style_id": "velocity_edit",
                "slow_mo_intensity": 0.8,
                "speed_up_intensity": 0.8,
                "target_duration_sec": 3.5,
                "canvas_width": 720,
                "canvas_height": 1280,
            },
        )
        assert r_vel.status_code == 200, r_vel.text
        assert any(seg["speed_segments"] for seg in r_vel.json()["plan"]["segments"])
        _render_and_validate(settings, db_path, TimelineRecord(**r_vel.json()["timeline"]), tmp_path / "vel.mp4", tmp_path / "t_vel")

        # 2. Style 7: Cinematic Mood ('vintage') + Style 10: Emotional Montage ('hope')
        r_mood = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "proj_p5",
                "media_asset_ids": ["v1", "v2"],
                "primary_style_id": "cinematic_mood",
                "mood_preset": "vintage",
                "target_duration_sec": 3.5,
                "canvas_width": 720,
                "canvas_height": 1280,
            },
        )
        assert r_mood.status_code == 200, r_mood.text
        assert r_mood.json()["plan"]["style"]["mood"] == "vintage"
        _render_and_validate(settings, db_path, TimelineRecord(**r_mood.json()["timeline"]), tmp_path / "mood.mp4", tmp_path / "t_mood")

        r_emo = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "proj_p5",
                "media_asset_ids": ["v1", "v2"],
                "primary_style_id": "emotional_montage",
                "theme": "hope",
                "target_duration_sec": 3.5,
            },
        )
        assert r_emo.status_code == 200, r_emo.text

        # 3. Style 16: Transition-Based Edit with OpenCV match-cut pairing & zoomin/whip transitions
        r_tr = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "proj_p5",
                "media_asset_ids": ["v1", "v2"],
                "primary_style_id": "transition_based",
                "match_cut_enabled": True,
                "transition_intensity": 0.9,
                "target_duration_sec": 3.5,
                "canvas_width": 720,
                "canvas_height": 1280,
            },
        )
        assert r_tr.status_code == 200, r_tr.text
        _render_and_validate(settings, db_path, TimelineRecord(**r_tr.json()["timeline"]), tmp_path / "trans.mp4", tmp_path / "t_tr")

        # 4. Style 11 (Typography + Sound Design modifier) & Style 17 & Style 19
        r_typo = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "proj_p5",
                "media_asset_ids": ["v1", "v2"],
                "primary_style_id": "typography_based",
                "modifier_ids": ["sound_design"],
                "hook_text": "Watch The Turnaround",
                "closing_text": "Stay Sharp",
                "target_duration_sec": 3.5,
                "canvas_width": 720,
                "canvas_height": 1280,
            },
        )
        assert r_typo.status_code == 200, r_typo.text
        assert len(r_typo.json()["plan"]["text_overlays"]) == 2
        assert len(r_typo.json()["plan"]["sfx_events"]) >= 1
        _render_and_validate(settings, db_path, TimelineRecord(**r_typo.json()["timeline"]), tmp_path / "typo_sfx.mp4", tmp_path / "t_typo")

        r_trl = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "proj_p5",
                "media_asset_ids": ["v1", "v2"],
                "primary_style_id": "trailer_teaser",
                "target_duration_sec": 3.5,
            },
        )
        assert r_trl.status_code == 200, r_trl.text
        assert len(r_trl.json()["plan"]["sfx_events"]) >= 1

        # 5. Style 15: Parallel Split-Screen Comparison -> Real Dual-Track Composite Render
        r_par = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "proj_p5",
                "media_asset_ids": ["v1", "v2"],
                "primary_style_id": "parallel_comparison",
                "layout_mode": "split_vertical",
                "target_duration_sec": 3.0,
                "canvas_width": 720,
                "canvas_height": 1280,
            },
        )
        assert r_par.status_code == 200, r_par.text
        par_tl = TimelineRecord(**r_par.json()["timeline"])
        secondary_tracks = [t for t in par_tl.tracks if t.track_subtype == "secondary_video"]
        assert len(secondary_tracks) == 1
        assert secondary_tracks[0].clips[0].transform_props.crop_reference.startswith("box:")
        _render_and_validate(settings, db_path, par_tl, tmp_path / "parallel.mp4", tmp_path / "t_par")
