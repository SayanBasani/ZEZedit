"""Phase 8 tests: ZE-8.1 Custom Prompt-Driven Edit (Style 25) & Saved Style Presets."""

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
from app.services.media_probe import probe_media_file
from app.services.output_validator import OutputValidator
from app.services.timeline_renderer import TimelineRenderer


def _setup_env(tmp_path: Path):
    mig_path = Path(__file__).resolve().parents[1] / "migrations" / "0054_creative_style_presets.sql"
    assert b"\r\n" not in mig_path.read_bytes(), "Migration 0054 must use LF line endings"
    storage_root = tmp_path / "storage"
    db_dir = storage_root / "db"
    db_dir.mkdir(parents=True, exist_ok=True)
    db_path = db_dir / "zezedit.db"
    run_migrations(db_path, Path(__file__).resolve().parents[1] / "migrations")
    return Settings(storage_root=storage_root), db_path


def _seed_project(db_path: Path, vid_path: Path):
    now = "2026-12-26T00:45:00Z"
    pr = probe_media_file(vid_path)
    with sqlite_session(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, status, storage_subdir, project_config_json, created_at, updated_at) "
            "VALUES ('proj_p8', 'Phase 8 Custom Prompt', 'active', 'proj_p8', '{}', ?, ?)",
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
            ) VALUES ('vid_p8', 'proj_p8', ?, ?, 0, 'video', ?, ?, ?, ?, ?, ?, ?, 'available', 'extracted', '{}', 'none', ?, ?)
            """,
            (
                vid_path.name,
                str(vid_path),
                vid_path.stat().st_size,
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
            "VALUES ('run_p8', 'proj_p8', 'vid_p8', 'completed', 'balanced', '{}', 100.0, ?, ?)",
            (now, now),
        )
        conn.execute(
            "INSERT INTO narrative_characters (id, analysis_run_id, media_asset_id, character_key, appearance_count, descriptor_json, first_seen_time, last_seen_time, created_at) "
            "VALUES ('nc_elena', 'run_p8', 'vid_p8', 'char_elena', 2, ?, 0.0, 2.8, ?)",
            (json.dumps({"display_name": "Elena"}), now),
        )
        conn.execute(
            """
            INSERT INTO scene_narrative_metadata (
                id, analysis_run_id, media_asset_id, scene_index, start_time, end_time,
                motion_score, camera_shot, character_count, interaction_mode,
                character_ids_json, signals_json, prosody_json, summary_text, created_at
            ) VALUES ('sc_p8_a', 'run_p8', 'vid_p8', 0, 0.0, 1.4, 0.85, 'close', 1, 'solo',
                      '["char_elena"]', ?, '{}', 'Elena sprints forward into action fight sequence', ?)
            """,
            (
                json.dumps(
                    {
                        "emotions": {"determination": 0.9, "anger": 0.5},
                        "actions": {"physical_action_combat": 0.9, "chase_motion": 0.7},
                        "genres": {"action": 0.95},
                    }
                ),
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO scene_narrative_metadata (
                id, analysis_run_id, media_asset_id, scene_index, start_time, end_time,
                motion_score, camera_shot, character_count, interaction_mode,
                character_ids_json, signals_json, prosody_json, summary_text, created_at
            ) VALUES ('sc_p8_b', 'run_p8', 'vid_p8', 1, 1.4, 2.9, 0.65, 'medium', 1, 'solo',
                      '["char_elena"]', ?, '{}', 'Emotional hero confrontation and betrayal reveal', ?)
            """,
            (
                json.dumps(
                    {
                        "emotions": {"sadness": 0.75, "fear_tension": 0.7},
                        "actions": {"confrontation_argument": 0.85},
                        "genres": {"dramatic": 0.9, "emotional": 0.8},
                    }
                ),
                now,
            ),
        )
        conn.commit()


def _render_validate(settings: Settings, db_path: Path, tl: TimelineRecord, out_mp4: Path, tmp_dir: Path):
    with sqlite_session(db_path) as conn:
        rows = conn.execute("SELECT id, storage_path FROM media_assets").fetchall()
        media_paths = {str(r[0]): Path(str(r[1])) for r in rows}
    media_info = {}
    for mid, p in media_paths.items():
        pr = probe_media_file(p, ffprobe_path=settings.ffprobe_path)
        media_info[mid] = {
            "has_audio": pr.audio_stream_count > 0,
            "audio_codec": pr.audio_codec,
            "width": pr.width or 720,
            "height": pr.height or 1280,
            "duration": pr.duration_seconds or 3.0,
        }
    tmp_dir.mkdir(parents=True, exist_ok=True)
    renderer = TimelineRenderer(settings=settings, db_path=db_path)
    preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"].model_copy(
        update={"target_width": 720, "target_height": 1280, "fps": 30.0}
    )
    cmd, exp_dur = renderer._compile_ffmpeg_command(
        timeline=tl,
        media_paths=media_paths,
        media_info=media_info,
        preset=preset,
        output_path=out_mp4,
        job_temp_dir=tmp_dir,
        include_audio=True,
    )
    proc = subprocess.run(cmd, cwd=str(tmp_dir), capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, f"FFmpeg failed:\n{proc.stderr}"
    details = OutputValidator(ffprobe_path=settings.ffprobe_path, ffmpeg_path=settings.ffmpeg_path).validate_export(
        out_mp4, expected_duration=exp_dur, expected_width=720, expected_height=1280
    )
    assert details.is_valid is True, f"Validation failed: {details.errors}"
    assert details.playable is True


def test_ze_8_1_prompt_preview_parsing_and_subtitles_policy(tmp_path: Path):
    vid = Path(__file__).resolve().parents[2] / "scratch" / "test_fixtures_p5" / "f01_landscape_16_9.mp4"
    if not vid.exists():
        pytest.skip("Required fixture missing")

    settings, db_path = _setup_env(tmp_path)
    _seed_project(db_path, vid)

    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        # 1. Action + noir + velocity + character detection; subtitles OFF by default
        r1 = client.post(
            "/api/v1/styles/prompt/preview",
            json={
                "prompt_text": "Make a 20s fast cut dark noir action edit of Elena with speed ramps and whoosh sfx",
                "media_asset_ids": ["vid_p8"],
                "has_music": True,
            },
        )
        assert r1.status_code == 200, r1.text
        p1 = r1.json()
        assert p1["resolved_delegate_style_id"] == "action_music_sync"
        assert p1["mood_preset"] == "dark_cinematic"
        assert p1["resolved_config"]["color"]["is_grayscale"] is True
        assert p1["cut_density"] == "high"
        assert p1["target_duration_sec"] == 20.0
        assert p1["matched_character"] == "char_elena"
        assert "velocity_edit" in p1["inferred_modifiers"]
        assert "sound_design" in p1["inferred_modifiers"]
        assert p1["subtitles_enabled"] is False
        assert p1["resolved_config"]["primary_style_id"] == "custom_prompt_edit"
        assert p1["resolved_config"]["subtitles_enabled"] is False

        # 2. Explicit caption opt-in vs explicit negation
        r_cap = client.post(
            "/api/v1/styles/prompt/preview",
            json={"prompt_text": "Emotional betrayal story 45 sec with captions and hook \"Never Back Down\""},
        )
        assert r_cap.status_code == 200, r_cap.text
        p_cap = r_cap.json()
        assert p_cap["resolved_delegate_style_id"] == "emotional_montage" or p_cap["resolved_delegate_style_id"] == "multi_clip_storytelling"
        assert p_cap["target_duration_sec"] == 45.0
        assert p_cap["subtitles_enabled"] is True
        assert p_cap["hook_text"] == "Never Back Down"

        r_neg = client.post(
            "/api/v1/styles/prompt/preview",
            json={"prompt_text": "Cinematic dark moody edit without subtitles and music only"},
        )
        assert r_neg.status_code == 200, r_neg.text
        assert r_neg.json()["subtitles_enabled"] is False
        assert r_neg.json()["preserve_original_audio"] is False

        # 3. Blank prompt fails validation cleanly
        r_bad = client.post("/api/v1/styles/prompt/preview", json={"prompt_text": "   "})
        assert r_bad.status_code in {400, 422}


def test_ze_8_1_custom_prompt_generate_saved_presets_and_real_renders(tmp_path: Path):
    vid = Path(__file__).resolve().parents[2] / "scratch" / "test_fixtures_p5" / "f01_landscape_16_9.mp4"
    mp3 = Path(__file__).resolve().parents[2] / "scratch" / "test_fixtures_p5" / "f07_bgm_track.mp3"
    if not vid.exists() or not mp3.exists():
        pytest.skip("Required fixtures missing")

    settings, db_path = _setup_env(tmp_path)
    _seed_project(db_path, vid)

    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        with open(mp3, "rb") as fh:
            r_bgm = client.post(
                "/api/v1/projects/proj_p8/music/upload",
                files={"file": ("bgm.mp3", fh, "audio/mpeg")},
                data={"title": "Prompt Edit Beat"},
            )
        assert r_bgm.status_code == 201
        music_track = r_bgm.json()

        # 1. Direct Style 25 (custom_prompt_edit) generation + real FFmpeg render
        r_gen = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "proj_p8",
                "media_asset_ids": ["vid_p8"],
                "primary_style_id": "custom_prompt_edit",
                "prompt_text": "Fast noir action compilation of Elena with velocity slow mo and beat sync",
                "music_track_id": music_track["id"],
                "target_duration_sec": 3.5,
                "canvas_width": 720,
                "canvas_height": 1280,
            },
        )
        assert r_gen.status_code == 200, r_gen.text
        g_data = r_gen.json()
        assert g_data["plan"]["style"]["primary_style_id"] == "custom_prompt_edit"
        assert g_data["plan"]["style"]["subtitles_enabled"] is False
        assert g_data["plan"]["style"]["color"]["is_grayscale"] is True
        assert g_data["parsed_prompt"]["matched_character"] == "char_elena"
        tl1 = TimelineRecord(**g_data["timeline"])
        _render_validate(settings, db_path, tl1, tmp_path / "custom_prompt_noir.mp4", tmp_path / "t_cp")

        # 2. Create, List, Update, Apply & Delete a reusable Preset
        r_create = client.post(
            "/api/v1/styles/presets",
            json={
                "project_id": "proj_p8",
                "name": "Elena Hero Teaser Recipe",
                "description": "Dramatic betrayal narrative with warm cinematic grade",
                "primary_style_id": "custom_prompt_edit",
                "modifier_ids": ["sound_design"],
                "prompt_text": "Dramatic betrayal hero story with warm cinematic grade and sfx",
                "config": {"cut_density": "medium", "sfx_intensity": 0.65},
                "is_favorite": True,
            },
        )
        assert r_create.status_code == 201, r_create.text
        preset = r_create.json()
        preset_id = preset["id"]
        assert preset["use_count"] == 0
        assert preset["is_favorite"] is True

        r_list = client.get("/api/v1/styles/presets?project_id=proj_p8")
        assert r_list.status_code == 200
        assert any(p["id"] == preset_id for p in r_list.json())

        r_patch = client.patch(
            f"/api/v1/styles/presets/{preset_id}",
            json={"name": "Elena Warm Drama v2", "is_favorite": False},
        )
        assert r_patch.status_code == 200
        assert r_patch.json()["name"] == "Elena Warm Drama v2"
        assert r_patch.json()["is_favorite"] is False

        # 3. Apply preset -> creates new editable TimelineRecord + bumps use_count + validates FFmpeg render
        r_apply = client.post(
            f"/api/v1/styles/presets/{preset_id}/apply",
            json={
                "project_id": "proj_p8",
                "media_asset_ids": ["vid_p8"],
                "target_duration_sec": 3.5,
                "canvas_width": 720,
                "canvas_height": 1280,
            },
        )
        assert r_apply.status_code == 200, r_apply.text
        applied = r_apply.json()
        assert applied["plan"]["title"] == "Elena Warm Drama v2"
        assert applied["plan"]["style"]["primary_style_id"] == "custom_prompt_edit"
        assert applied["plan"]["style"]["subtitles_enabled"] is False
        tl2 = TimelineRecord(**applied["timeline"])
        _render_validate(settings, db_path, tl2, tmp_path / "preset_applied.mp4", tmp_path / "t_pre")

        r_get = client.get(f"/api/v1/styles/presets/{preset_id}")
        assert r_get.status_code == 200
        assert r_get.json()["use_count"] == 1

        # 4. Delete preset cleanly
        r_del = client.delete(f"/api/v1/styles/presets/{preset_id}")
        assert r_del.status_code == 200
        assert r_del.json()["deleted"] is True

        r_gone = client.get(f"/api/v1/styles/presets/{preset_id}")
        assert r_gone.status_code == 404
