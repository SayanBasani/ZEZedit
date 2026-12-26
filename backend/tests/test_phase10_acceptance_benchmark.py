"""Phase 10 ZE-10.2: Multi-Category CPU Acceptance Benchmark across heterogeneous media & styles."""

from __future__ import annotations

import json
import subprocess
import time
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


def test_ze_10_2_multi_category_cpu_acceptance_benchmark(tmp_path: Path):
    fixtures = Path(__file__).resolve().parents[2] / "scratch" / "test_fixtures_p5"
    f_land = fixtures / "f01_landscape_16_9.mp4"
    f_port = fixtures / "f02_portrait_9_16.mp4"
    f_dial = fixtures / "f05_landscape_dialogue.mp4"
    f_silent = fixtures / "f06_silent_video.mp4"
    f_cuts = fixtures / "f08_scene_cuts.mp4"
    f_bgm = fixtures / "f07_bgm_track.mp3"
    for p in (f_land, f_port, f_dial, f_silent, f_cuts, f_bgm):
        if not p.exists():
            pytest.skip(f"Missing fixture: {p}")

    storage_root = tmp_path / "storage"
    db_dir = storage_root / "db"
    db_dir.mkdir(parents=True, exist_ok=True)
    db_path = db_dir / "zezedit.db"
    run_migrations(db_path, Path(__file__).resolve().parents[1] / "migrations")
    settings = Settings(storage_root=storage_root)

    now = "2026-12-26T01:30:00Z"
    assets = {
        "m_land": f_land,
        "m_port": f_port,
        "m_dial": f_dial,
        "m_silent": f_silent,
        "m_cuts": f_cuts,
    }
    with sqlite_session(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, status, storage_subdir, project_config_json, created_at, updated_at) "
            "VALUES ('proj_bench', 'CPU Acceptance Benchmark', 'active', 'proj_bench', '{}', ?, ?)",
            (now, now),
        )
        for aid, path in assets.items():
            pr = probe_media_file(path, ffprobe_path=settings.ffprobe_path)
            dur = float(pr.duration_seconds or 3.0)
            conn.execute(
                """
                INSERT INTO media_assets (
                    id, project_id, original_filename, storage_path, is_external, media_type,
                    file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                    availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
                ) VALUES (?, 'proj_bench', ?, ?, 0, 'video', ?, ?, ?, ?, ?, ?, ?, 'available', 'extracted', '{}', 'none', ?, ?)
                """,
                (
                    aid,
                    path.name,
                    str(path),
                    path.stat().st_size,
                    dur,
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
                "VALUES (?, 'proj_bench', ?, 'completed', 'balanced', '{}', 100.0, ?, ?)",
                (f"run_{aid}", aid, now, now),
            )
            conn.execute(
                """
                INSERT INTO scene_narrative_metadata (
                    id, analysis_run_id, media_asset_id, scene_index, start_time, end_time,
                    motion_score, camera_shot, character_count, interaction_mode,
                    character_ids_json, signals_json, prosody_json, summary_text, created_at
                ) VALUES (?, ?, ?, 0, 0.0, ?, 0.78, 'medium', 1, 'solo', '[]', ?, '{}', ?, ?)
                """,
                (
                    f"sc_{aid}_0",
                    f"run_{aid}",
                    aid,
                    round(max(1.0, dur - 0.1), 3),
                    json.dumps(
                        {
                            "emotions": {"determination": 0.85, "joy": 0.5},
                            "actions": {"physical_action_combat": 0.85},
                            "genres": {"action": 0.85, "dramatic": 0.75},
                        }
                    ),
                    f"Primary highlight scene in {path.name}",
                    now,
                ),
            )
        conn.commit()

    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        # Verify complete 25-style registry
        r_styles = client.get("/api/v1/styles")
        assert r_styles.status_code == 200
        assert len(r_styles.json()) == 25

        with open(f_bgm, "rb") as fh:
            r_bgm = client.post(
                "/api/v1/projects/proj_bench/music/upload",
                files={"file": ("bgm.mp3", fh, "audio/mpeg")},
                data={"title": "Benchmark Beat"},
            )
        assert r_bgm.status_code == 201
        music_id = r_bgm.json()["id"]

        cases = [
            (
                "narrative_multisource",
                {
                    "project_id": "proj_bench",
                    "media_asset_ids": ["m_land", "m_cuts"],
                    "primary_style_id": "multi_clip_storytelling",
                    "theme": "character_journey",
                    "target_duration_sec": 3.5,
                    "canvas_width": 720,
                    "canvas_height": 1280,
                },
            ),
            (
                "action_music_velocity",
                {
                    "project_id": "proj_bench",
                    "media_asset_ids": ["m_land", "m_port"],
                    "primary_style_id": "action_music_sync",
                    "modifier_ids": ["velocity_edit"],
                    "music_track_id": music_id,
                    "target_duration_sec": 3.5,
                    "canvas_width": 720,
                    "canvas_height": 1280,
                },
            ),
            (
                "content_transcript",
                {
                    "project_id": "proj_bench",
                    "media_asset_ids": ["m_dial"],
                    "primary_style_id": "transcript_based",
                    "target_duration_sec": 3.5,
                    "canvas_width": 720,
                    "canvas_height": 1280,
                },
            ),
            (
                "voice_silent_ducking",
                {
                    "project_id": "proj_bench",
                    "media_asset_ids": ["m_silent"],
                    "primary_style_id": "ai_voice_commentary",
                    "script_text": "Quiet footage narrated smoothly.",
                    "music_track_id": music_id,
                    "target_duration_sec": 3.5,
                    "canvas_width": 720,
                    "canvas_height": 1280,
                },
            ),
            (
                "custom_prompt_preset",
                {
                    "project_id": "proj_bench",
                    "media_asset_ids": ["m_land", "m_cuts"],
                    "primary_style_id": "custom_prompt_edit",
                    "prompt_text": "Fast dark noir action edit with speed ramps",
                    "music_track_id": music_id,
                    "target_duration_sec": 3.5,
                    "canvas_width": 720,
                    "canvas_height": 1280,
                },
            ),
        ]

        renderer = TimelineRenderer(settings=settings, db_path=db_path)
        validator = OutputValidator(ffprobe_path=settings.ffprobe_path, ffmpeg_path=settings.ffmpeg_path)
        preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"].model_copy(
            update={"target_width": 720, "target_height": 1280, "fps": 30.0}
        )

        with sqlite_session(db_path) as conn:
            rows = conn.execute("SELECT id, storage_path FROM media_assets").fetchall()
            base_media_paths = {str(r[0]): Path(str(r[1])) for r in rows}

        bench_t0 = time.perf_counter()
        for label, payload in cases:
            r_gen = client.post("/api/v1/styles/generate", json=payload)
            assert r_gen.status_code == 200, f"{label} failed: {r_gen.text}"
            g = r_gen.json()
            assert g["plan"]["style"]["subtitles_enabled"] is False
            tl = TimelineRecord(**g["timeline"])

            with sqlite_session(db_path) as conn:
                mrows = conn.execute("SELECT id, storage_path FROM media_assets").fetchall()
                media_paths = {**base_media_paths, **{str(r[0]): Path(str(r[1])) for r in mrows}}
            media_info = {}
            for mid, p in media_paths.items():
                mpr = probe_media_file(p, ffprobe_path=settings.ffprobe_path)
                media_info[mid] = {
                    "has_audio": mpr.audio_stream_count > 0,
                    "audio_codec": mpr.audio_codec,
                    "width": mpr.width or 720,
                    "height": mpr.height or 1280,
                    "duration": mpr.duration_seconds or 3.0,
                }

            out_mp4 = tmp_path / f"bench_{label}.mp4"
            tmp_dir = tmp_path / f"tmp_{label}"
            tmp_dir.mkdir(parents=True, exist_ok=True)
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
            assert proc.returncode == 0, f"{label} FFmpeg error:\n{proc.stderr}"
            val = validator.validate_export(out_mp4, expected_duration=exp_dur, expected_width=720, expected_height=1280)
            assert val.is_valid is True, f"{label} invalid: {val.errors}"
            assert val.playable is True

        total_elapsed = time.perf_counter() - bench_t0
        assert total_elapsed < 120.0
