"""Phase 6 tests: ZE-6.1 Transcript & Educational, ZE-6.2 Comedy/Sports/Gaming/Travel + Real FFmpeg Renders."""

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
    storage_root = tmp_path / "storage"
    db_dir = storage_root / "db"
    db_dir.mkdir(parents=True, exist_ok=True)
    db_path = db_dir / "zezedit.db"
    run_migrations(db_path, Path(__file__).resolve().parents[1] / "migrations")
    return Settings(storage_root=storage_root), db_path


def _seed_project(db_path: Path, vid_dialogue: Path, vid_action: Path):
    now = "2026-12-25T19:00:00Z"
    with sqlite_session(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, status, storage_subdir, project_config_json, created_at, updated_at) "
            "VALUES ('proj_p6', 'Phase 6 Content', 'active', 'proj_p6', '{}', ?, ?)",
            (now, now),
        )
        for mid, vp in (("vid_dlg", vid_dialogue), ("vid_act", vid_action)):
            pr = probe_media_file(vp)
            conn.execute(
                """
                INSERT INTO media_assets (
                    id, project_id, original_filename, storage_path, is_external, media_type,
                    file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                    availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
                ) VALUES (?, 'proj_p6', ?, ?, 0, 'video', ?, ?, ?, ?, ?, ?, ?, 'available', 'extracted', '{}', 'none', ?, ?)
                """,
                (
                    mid, vp.name, str(vp), vp.stat().st_size,
                    float(pr.duration_seconds or 3.0), pr.width or 640, pr.height or 360,
                    float(pr.fps or 30.0), pr.video_codec or "h264", pr.audio_codec, now, now,
                ),
            )
            conn.execute(
                "INSERT INTO analysis_runs (id, project_id, media_asset_id, status, profile, config_json, progress_pct, created_at, updated_at) "
                "VALUES (?, 'proj_p6', ?, 'completed', 'balanced', '{}', 100.0, ?, ?)",
                (f"run_{mid}", mid, now, now),
            )

        # Fragmented + complete transcript segments to verify sentence grouping & zero mid-word cuts
        conn.execute(
            """
            INSERT INTO transcript_segments (id, analysis_run_id, media_asset_id, start_time, end_time, text, language, confidence, words_json, created_at)
            VALUES (?, 'run_vid_dlg', 'vid_dlg', ?, ?, ?, 'en', 0.96, ?, ?)
            """,
            (
                "seg_1", 0.0, 1.3, "Why does pacing matter so much",
                json.dumps([{"word": "Why", "start": 0.1, "end": 0.3}, {"word": "much", "start": 1.0, "end": 1.25}]),
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO transcript_segments (id, analysis_run_id, media_asset_id, start_time, end_time, text, language, confidence, words_json, created_at)
            VALUES (?, 'run_vid_dlg', 'vid_dlg', ?, ?, ?, 'en', 0.95, ?, ?)
            """,
            (
                "seg_2", 1.35, 2.7, "because viewers stay longer on clear cuts?",
                json.dumps([{"word": "because", "start": 1.4, "end": 1.7}, {"word": "cuts?", "start": 2.3, "end": 2.6}]),
                now,
            ),
        )
        # Speech turns for comedy setup/punchline
        conn.execute(
            """
            INSERT INTO speech_turns (id, analysis_run_id, media_asset_id, start_time, end_time, speaker_label, text, segment_ids_json, turn_type, created_at)
            VALUES ('turn_1', 'run_vid_dlg', 'vid_dlg', 0.1, 2.6, 'S1', 'Wait bro that joke was hilarious!', '["seg_1","seg_2"]', 'statement', ?)
            """,
            (now,),
        )

        # Rich multimodal scenes across sports, gaming, travel, and comedy
        scenes = [
            ("sc_sp", "run_vid_act", "vid_act", 0, 0.0, 1.4, 0.91, "group", {"emotions": {"triumph": 0.9}, "actions": {"sports_play": 0.95}, "genres": {"sports": 0.95}}, "Championship goal celebration"),
            ("sc_gm", "run_vid_act", "vid_act", 1, 1.4, 2.7, 0.95, "solo", {"emotions": {"determination": 0.85}, "actions": {"gameplay_event": 0.96}, "genres": {"gaming": 0.95}}, "Clutch headshot combo"),
            ("sc_tr", "run_vid_dlg", "vid_dlg", 0, 0.2, 2.5, 0.32, "scenery", {"emotions": {"hope": 0.8, "nostalgia": 0.7}, "actions": {"animal_nature": 0.85}, "genres": {"travel_aesthetic": 0.92}}, "Golden mountain sunset landscape"),
        ]
        for s in scenes:
            conn.execute(
                """
                INSERT INTO scene_narrative_metadata (
                    id, analysis_run_id, media_asset_id, scene_index, start_time, end_time,
                    motion_score, camera_shot, character_count, interaction_mode,
                    character_ids_json, signals_json, prosody_json, summary_text, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'wide', 1, ?, '[]', ?, '{}', ?, ?)
                """,
                (s[0], s[1], s[2], s[3], s[4], s[5], s[6], s[7], json.dumps(s[8]), s[9], now),
            )
        conn.commit()


def _render_check(settings: Settings, db_path: Path, tl: TimelineRecord, out_mp4: Path, tmp_dir: Path):
    with sqlite_session(db_path) as conn:
        rows = conn.execute("SELECT id, storage_path FROM media_assets").fetchall()
        media_paths = {str(r[0]): Path(str(r[1])) for r in rows}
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


def test_ze_6_1_and_6_2_all_six_content_styles_and_renders(tmp_path: Path):
    vid_dlg = Path(__file__).resolve().parents[2] / "scratch" / "test_fixtures_p5" / "f05_landscape_dialogue.mp4"
    vid_act = Path(__file__).resolve().parents[2] / "scratch" / "test_fixtures_p5" / "f08_scene_cuts.mp4"
    if not vid_dlg.exists() or not vid_act.exists():
        pytest.skip("Required fixtures missing")

    settings, db_path = _setup_env(tmp_path)
    _seed_project(db_path, vid_dlg, vid_act)

    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        # 1. Style 12: Transcript-Based (subtitles OFF by default, complete sentence preserved)
        r_tr = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "proj_p6",
                "media_asset_ids": ["vid_dlg"],
                "primary_style_id": "transcript_based",
                "trim_silence": True,
                "target_duration_sec": 10.0,
                "canvas_width": 720,
                "canvas_height": 1280,
            },
        )
        assert r_tr.status_code == 200, r_tr.text
        assert r_tr.json()["plan"]["style"]["subtitles_enabled"] is False
        assert r_tr.json()["plan"]["segments"][0]["metadata"]["complete_sentence"] is True
        _render_check(settings, db_path, TimelineRecord(**r_tr.json()["timeline"]), tmp_path / "transcript.mp4", tmp_path / "td")

        # 2. Style 21: Educational / Explainer
        r_edu = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "proj_p6",
                "media_asset_ids": ["vid_dlg"],
                "primary_style_id": "educational_explainer",
                "topic_filter": "joke",
                "target_duration_sec": 10.0,
            },
        )
        assert r_edu.status_code == 200, r_edu.text
        assert r_edu.json()["plan"]["style"]["subtitles_enabled"] is False

        # 3. Style 20: Comedy / Meme (setup preserved + optional SFX)
        r_com = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "proj_p6",
                "media_asset_ids": ["vid_dlg"],
                "primary_style_id": "comedy_meme",
                "preserve_setup_sec": 1.2,
                "target_duration_sec": 10.0,
            },
        )
        assert r_com.status_code == 200, r_com.text
        assert len(r_com.json()["plan"]["segments"]) >= 1

        # 4. Style 22: Sports Highlight (with peak slow-mo)
        r_sp = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "proj_p6",
                "media_asset_ids": ["vid_act", "vid_dlg"],
                "primary_style_id": "sports_highlight",
                "slow_mo_on_peak": True,
                "target_duration_sec": 3.5,
                "canvas_width": 720,
                "canvas_height": 1280,
            },
        )
        assert r_sp.status_code == 200, r_sp.text
        assert any(s["speed_segments"] for s in r_sp.json()["plan"]["segments"])
        _render_check(settings, db_path, TimelineRecord(**r_sp.json()["timeline"]), tmp_path / "sports.mp4", tmp_path / "ts")

        # 5. Style 23: Gaming Montage
        r_gm = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "proj_p6",
                "media_asset_ids": ["vid_act"],
                "primary_style_id": "gaming_montage",
                "target_duration_sec": 3.5,
            },
        )
        assert r_gm.status_code == 200, r_gm.text

        # 6. Style 24: Travel / Aesthetic Montage (warm cinematic dissolve)
        r_tv = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "proj_p6",
                "media_asset_ids": ["vid_dlg", "vid_act"],
                "primary_style_id": "travel_aesthetic",
                "mood_preset": "warm_cinematic",
                "target_duration_sec": 5.0,
                "canvas_width": 720,
                "canvas_height": 1280,
            },
        )
        assert r_tv.status_code == 200, r_tv.text
        _render_check(settings, db_path, TimelineRecord(**r_tv.json()["timeline"]), tmp_path / "travel.mp4", tmp_path / "tt")
