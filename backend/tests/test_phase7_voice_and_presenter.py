"""Phase 7 tests: ZE-7.1 Natural TTS & Script Generation (Style 13) & ZE-7.2 Optional Synthetic Presenter (Style 14)."""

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


def _seed_project(db_path: Path, vid_path: Path):
    now = "2026-12-25T19:15:00Z"
    pr = probe_media_file(vid_path)
    with sqlite_session(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, status, storage_subdir, project_config_json, created_at, updated_at) "
            "VALUES ('proj_p7', 'Phase 7 Voice', 'active', 'proj_p7', '{}', ?, ?)",
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
            ) VALUES ('vid_p7', 'proj_p7', ?, ?, 0, 'video', ?, ?, ?, ?, ?, ?, ?, 'available', 'extracted', '{}', 'none', ?, ?)
            """,
            (
                vid_path.name, str(vid_path), vid_path.stat().st_size,
                float(pr.duration_seconds or 3.0), pr.width or 640, pr.height or 360,
                float(pr.fps or 30.0), pr.video_codec or "h264", pr.audio_codec, now, now,
            ),
        )
        conn.execute(
            "INSERT INTO analysis_runs (id, project_id, media_asset_id, status, profile, config_json, progress_pct, created_at, updated_at) "
            "VALUES ('run_p7', 'proj_p7', 'vid_p7', 'completed', 'balanced', '{}', 100.0, ?, ?)",
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO scene_narrative_metadata (
                id, analysis_run_id, media_asset_id, scene_index, start_time, end_time,
                motion_score, camera_shot, character_count, interaction_mode,
                character_ids_json, signals_json, prosody_json, summary_text, created_at
            ) VALUES ('sc_p7', 'run_p7', 'vid_p7', 0, 0.0, 2.9, 0.72, 'medium', 1, 'solo', '[]',
                      ?, '{}', 'Hero prepares for a dramatic turning point', ?)
            """,
            (json.dumps({"emotions": {"determination": 0.9}, "actions": {"task_craft_demo": 0.5}, "genres": {"dramatic": 0.8}}), now),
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
    assert details.audio_codec is not None


def test_ze_7_1_and_7_2_tts_script_voiceover_and_synthetic_presenter_renders(tmp_path: Path):
    vid = Path(__file__).resolve().parents[2] / "scratch" / "test_fixtures_p5" / "f01_landscape_16_9.mp4"
    mp3 = Path(__file__).resolve().parents[2] / "scratch" / "test_fixtures_p5" / "f07_bgm_track.mp3"
    if not vid.exists() or not mp3.exists():
        pytest.skip("Required fixtures missing")

    settings, db_path = _setup_env(tmp_path)
    _seed_project(db_path, vid)

    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        # 1. Honest provider capability check (must not fake neural packages if absent)
        r_prov = client.get("/api/v1/voice-studio/tts/providers")
        assert r_prov.status_code == 200
        prov_map = {p["provider_id"]: p for p in r_prov.json()}
        assert "windows_sapi" in prov_map
        assert "ffmpeg_flite" in prov_map
        assert prov_map["kokoro_onnx"]["availability_status"] in {"missing_dependencies", "missing_weights", "available_verified"}

        # Upload BGM to test sidechain ducking under voiceover
        with open(mp3, "rb") as fh:
            r_bgm = client.post(
                "/api/v1/projects/proj_p7/music/upload",
                files={"file": ("bgm.mp3", fh, "audio/mpeg")},
                data={"title": "Voiceover BGM"},
            )
        assert r_bgm.status_code == 201
        music_track = r_bgm.json()

        # 2. Editable script generation (ZE-7.1)
        r_scr = client.post(
            "/api/v1/voice-studio/tts/script",
            json={
                "project_id": "proj_p7",
                "media_asset_id": "vid_p7",
                "topic": "ZEZEdit pacing",
                "delivery_style": "storytelling",
                "target_duration_sec": 12.0,
            },
        )
        assert r_scr.status_code == 200, r_scr.text
        assert r_scr.json()["word_count"] >= 5

        # 3. Real speech synthesis with pronunciation & pause marker
        r_syn = client.post(
            "/api/v1/voice-studio/tts/synthesize",
            json={
                "project_id": "proj_p7",
                "text": "Welcome to ZEZEdit! [pause 250ms] Watch how fast scenes connect.",
                "pronunciation_map": {"ZEZEdit": "Zez Edit"},
                "speaking_rate": 1.05,
                "delivery_style": "conversational",
            },
        )
        assert r_syn.status_code == 201 or r_syn.status_code == 200, r_syn.text
        wav_file = Path(r_syn.json()["file_path"])
        assert wav_file.is_file() and wav_file.stat().st_size > 2000
        assert r_syn.json()["duration_seconds"] >= 1.0

        # 4. Style 13: AI Voice Commentary (subtitles OFF default, BGM ducked by A4 Voiceover)
        r_vo = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "proj_p7",
                "media_asset_ids": ["vid_p7"],
                "primary_style_id": "ai_voice_commentary",
                "script_text": "One moment changes everything. [pause 200ms] Watch closely.",
                "delivery_style": "dramatic",
                "music_track_id": music_track["id"],
                "target_duration_sec": 4.0,
                "canvas_width": 720,
                "canvas_height": 1280,
            },
        )
        assert r_vo.status_code == 200, r_vo.text
        vo_data = r_vo.json()
        assert vo_data["voiceover_asset_id"] is not None
        assert vo_data["plan"]["style"]["subtitles_enabled"] is False
        vo_tl = TimelineRecord(**vo_data["timeline"])
        vo_tracks = [t for t in vo_tl.tracks if t.track_subtype == "voiceover"]
        bgm_tracks = [t for t in vo_tl.tracks if t.track_subtype == "bgm"]
        assert len(vo_tracks) == 1
        assert bgm_tracks[0].ducking_source_track_id == vo_tracks[0].id
        _render_validate(settings, db_path, vo_tl, tmp_path / "ai_voice_commentary.mp4", tmp_path / "t_vo")

        # 5. Style 14: Optional Synthetic AI Presenter (PiP corner overlay synced to TTS WAV)
        r_pres_list = client.get("/api/v1/voice-studio/presenter/presets")
        assert r_pres_list.status_code == 200
        assert len(r_pres_list.json()) >= 3

        r_av = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": "proj_p7",
                "media_asset_ids": ["vid_p7"],
                "primary_style_id": "ai_avatar_presenter",
                "script_text": "Short studio briefing with virtual presenter.",
                "presenter_id": "alex_studio",
                "presenter_layout": "pip_br",
                "presenter_mood": "smile",
                "target_duration_sec": 4.0,
                "canvas_width": 720,
                "canvas_height": 1280,
            },
        )
        assert r_av.status_code == 200, r_av.text
        av_data = r_av.json()
        assert av_data["presenter_asset_id"] is not None
        assert av_data["plan"]["style"]["subtitles_enabled"] is False
        av_tl = TimelineRecord(**av_data["timeline"])
        sec_tracks = [t for t in av_tl.tracks if t.track_subtype == "secondary_video"]
        assert len(sec_tracks) == 1
        assert sec_tracks[0].clips[0].transform_props.crop_reference.startswith("box:")
        _render_validate(settings, db_path, av_tl, tmp_path / "ai_presenter_pip.mp4", tmp_path / "t_av")

        # 6. Audio asset thumbnail endpoint returns a waveform JPEG (200) and never crashes with HTTP 500
        r_vo_thumb_global = client.get(f"/api/v1/media/{vo_data['voiceover_asset_id']}/thumbnail")
        assert r_vo_thumb_global.status_code == 200, r_vo_thumb_global.text
        assert r_vo_thumb_global.headers["content-type"] == "image/jpeg"
        assert len(r_vo_thumb_global.content) > 200

        r_vo_thumb_proj = client.get(f"/api/v1/projects/proj_p7/media/{vo_data['voiceover_asset_id']}/thumbnail")
        assert r_vo_thumb_proj.status_code == 200, r_vo_thumb_proj.text
        assert r_vo_thumb_proj.headers["content-type"] == "image/jpeg"

        # Un-generatable source (unknown media_type on dummy bytes) cleanly yields 404, not 500
        bad_file = settings.storage_root / "media" / "corrupt.bin"
        bad_file.parent.mkdir(parents=True, exist_ok=True)
        bad_file.write_bytes(b"not-media")
        with sqlite_session(db_path) as conn:
            conn.execute(
                """
                INSERT INTO media_assets (
                    id, project_id, original_filename, storage_path, is_external, media_type,
                    file_size_bytes, availability_status, metadata_status, metadata_json, proxy_status,
                    created_at, updated_at
                ) VALUES ('bad_p7', 'proj_p7', 'corrupt.bin', ?, 0, 'unknown', 9, 'available', 'pending', '{}', 'none', '2026-12-25T19:15:00Z', '2026-12-25T19:15:00Z')
                """,
                (str(bad_file),),
            )
        r_bad_thumb = client.get("/api/v1/media/bad_p7/thumbnail")
        assert r_bad_thumb.status_code == 404, r_bad_thumb.text
