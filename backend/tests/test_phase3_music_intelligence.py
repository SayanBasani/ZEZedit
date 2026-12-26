"""Phase 3 tests: ZE-3.1 Music Import, ZE-3.2 CPU Beat/Drop/Section Analyzer, ZE-3.3 Beat-Sync Matcher & Real Render."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.main import create_app
from app.models.export import STANDARD_EXPORT_PRESETS
from app.models.timeline import TimelineRecord
from app.services.music_analyzer import analyze_pcm_signal, recommend_music_segments, BeatDropEvent, MusicSection
from app.services.output_validator import OutputValidator
from app.services.timeline_renderer import TimelineRenderer


def _make_env(tmp_path: Path):
    storage_root = tmp_path / "storage"
    db_dir = storage_root / "db"
    db_dir.mkdir(parents=True, exist_ok=True)
    db_path = db_dir / "zezedit.db"
    run_migrations(db_path, Path(__file__).resolve().parents[1] / "migrations")
    return Settings(storage_root=storage_root), db_path


def _seed_project(db_path: Path, video_path: Path):
    now = "2026-12-25T18:20:00Z"
    with sqlite_session(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, status, storage_subdir, project_config_json, created_at, updated_at) "
            "VALUES ('proj_m3', 'Music Phase 3', 'active', 'proj_m3', '{}', ?, ?)",
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
            ) VALUES (
                'vid_m3', 'proj_m3', ?, ?, 0, 'video', ?, 3.0, 640, 360, 30.0, 'h264', 'aac',
                'available', 'extracted', '{}', 'none', ?, ?
            )
            """,
            (video_path.name, str(video_path), video_path.stat().st_size, now, now),
        )
        conn.commit()


def test_ze_3_2_synthetic_bpm_drop_and_section_accuracy():
    """Verify numpy beat/drop/section DSP on a synthetic 120 BPM track with an energy drop at 6.0s."""
    sr = 22050
    dur = 16.0
    n = int(sr * dur)
    t = np.arange(n, dtype=np.float32) / float(sr)
    sig = np.zeros(n, dtype=np.float32)

    # Calm 0..6s harmonic bed + gentle pulses; 6..16s loud drop with 120 BPM kick transients every 0.500s
    sig += 0.08 * np.sin(2.0 * np.pi * 220.0 * t)
    drop_idx = int(6.0 * sr)
    sig[drop_idx:] += 0.28 * np.sin(2.0 * np.pi * 55.0 * t[drop_idx:])

    beat_times = np.arange(0.5, dur - 0.1, 0.5)
    for bt in beat_times:
        i0 = int(bt * sr)
        amp = 0.22 if bt < 6.0 else 0.90
        env_len = min(int(0.08 * sr), n - i0)
        tau = np.arange(env_len, dtype=np.float32) / float(sr)
        # Pitch-swept kick burst (120 -> 45 Hz) + crisp transient click
        burst = amp * np.exp(-tau * 35.0) * np.sin(2.0 * np.pi * (95.0 - 500.0 * tau) * tau)
        sig[i0 : i0 + env_len] += burst

    sig = np.clip(sig, -1.0, 1.0)
    res = analyze_pcm_signal(sig, sample_rate=sr)

    assert 115.0 <= res["bpm"] <= 125.0, f"Unexpected BPM: {res['bpm']}"
    assert len(res["beats"]) >= 20
    assert len(res["downbeats"]) >= 4
    # Drop near 6.0s (+/- 1.0s)
    assert any(5.0 <= d["timestamp"] <= 7.0 for d in res["drops"]), f"Drops missed 6s: {res['drops']}"
    assert len(res["sections"]) >= 2

    drops_objs = [BeatDropEvent(**d) for d in res["drops"]]
    secs_objs = [MusicSection(**s) for s in res["sections"]]
    recs = recommend_music_segments(
        res["duration_seconds"],
        res["energy_curve"],
        res["beats"],
        drops_objs,
        secs_objs,
        window_duration=6.0,
    )
    assert recs["explosive"].avg_energy > recs["low"].avg_energy
    assert recs["explosive"].has_drop is True


def test_ze_3_1_to_3_3_real_mp3_upload_extract_sync_and_render(tmp_path: Path):
    mig_path = Path(__file__).resolve().parents[1] / "migrations" / "0053_music_intelligence.sql"
    assert b"\r\n" not in mig_path.read_bytes(), "Migration 0053 must use LF line endings"

    mp3_fixture = Path(__file__).resolve().parents[2] / "scratch" / "test_fixtures_p5" / "f07_bgm_track.mp3"
    vid_fixture = Path(__file__).resolve().parents[2] / "scratch" / "test_fixtures_p5" / "f01_landscape_16_9.mp4"
    if not mp3_fixture.exists() or not vid_fixture.exists():
        pytest.skip("Required real fixtures missing")

    settings, db_path = _make_env(tmp_path)
    _seed_project(db_path, vid_fixture)

    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        # 1. Invalid / disallowed URL fails transparently (never bypasses restrictions)
        r_bad_url = client.post(
            "/api/v1/projects/proj_m3/music/from-url",
            json={"url": "file:///etc/passwd"},
        )
        assert r_bad_url.status_code == 400

        # 2. Extract audio cleanly from existing project video asset
        r_ext = client.post(
            "/api/v1/projects/proj_m3/music/from-library",
            json={"media_asset_id": "vid_m3", "title": "Extracted Video Audio"},
        )
        assert r_ext.status_code == 201, r_ext.text
        assert r_ext.json()["source_type"] == "video_extract"
        assert "NOT verified" in r_ext.json()["rights_note"]

        # 3. Upload real MP3 music track
        with open(mp3_fixture, "rb") as fh:
            r_up = client.post(
                "/api/v1/projects/proj_m3/music/upload",
                files={"file": ("bgm.mp3", fh, "audio/mpeg")},
                data={"title": "Test Action BGM", "artist": "Synth"},
            )
        assert r_up.status_code == 201, r_up.text
        track = r_up.json()
        assert track["codec"] in {"mp3", "mp3float"} or track["duration_seconds"] > 1.0

        # 4. Full-track analysis + SQLite cache verification
        r_an1 = client.post(f"/api/v1/music/{track['id']}/analyze?window_duration=3.0")
        assert r_an1.status_code == 200, r_an1.text
        a1 = r_an1.json()
        assert a1["is_cached"] is False
        assert a1["bpm"] > 0

        r_an2 = client.post(f"/api/v1/music/{track['id']}/analyze?window_duration=3.0")
        assert r_an2.status_code == 200
        assert r_an2.json()["is_cached"] is True

        # 5. Beat-Sync Match + Compile -> TimelineRecord (with 2 clips matched to music)
        r_sync = client.post(
            "/api/v1/music/beat-sync-plan",
            json={
                "project_id": "proj_m3",
                "media_asset_id": "vid_m3",
                "music_track_id": track["id"],
                "primary_style_id": "action_music_sync",
                "clips": [
                    {
                        "source_media_id": "vid_m3",
                        "source_in": 0.0,
                        "source_out": 1.5,
                        "label": "Peak Hit",
                        "motion_score": 0.95,
                    },
                    {
                        "source_media_id": "vid_m3",
                        "source_in": 1.5,
                        "source_out": 2.9,
                        "label": "Followup",
                        "motion_score": 0.65,
                    },
                ],
                "target_duration_sec": 3.0,
                "cut_density": "high",
                "canvas_width": 720,
                "canvas_height": 1280,
                "fps": 30,
            },
        )
        assert r_sync.status_code == 200, r_sync.text
        payload = r_sync.json()
        assert payload["plan"]["music_media_id"] == track["media_asset_id"]
        assert payload["plan"]["style"]["subtitles_enabled"] is False
        timeline = TimelineRecord(**payload["timeline"])

    # 6. Real FFmpeg render of beat-synced TimelineRecord with BGM + sidechain ducking
    # Look up uploaded audio asset storage path from SQLite
    with sqlite_session(db_path) as conn:
        row = conn.execute(
            "SELECT storage_path FROM media_assets WHERE id = ?",
            (track["media_asset_id"],),
        ).fetchone()
        music_path = Path(str(row[0]))

    renderer = TimelineRenderer(settings=settings, db_path=db_path)
    out_mp4 = tmp_path / "phase3_beat_synced.mp4"
    preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"].model_copy(
        update={"target_width": 720, "target_height": 1280, "fps": 30.0}
    )
    cmd, expected_dur = renderer._compile_ffmpeg_command(
        timeline=timeline,
        media_paths={"vid_m3": vid_fixture, track["media_asset_id"]: music_path},
        media_info={
            "vid_m3": {"has_audio": True, "width": 640, "height": 360, "duration": 3.0},
            track["media_asset_id"]: {"has_audio": True, "duration": track["duration_seconds"]},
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
        expected_duration=expected_dur,
        expected_width=720,
        expected_height=1280,
    )
    assert details.is_valid is True, f"Validation errors: {details.errors}"
    assert details.playable is True
    assert details.audio_codec is not None
