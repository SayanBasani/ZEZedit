"""Tests for ZE-15.5: Built-in/Custom PNG Stickers, Outlined Hook Banners & 1-Click Song Energy Matcher."""

from __future__ import annotations

import json
import sqlite3
import subprocess
from pathlib import Path

import cv2
import numpy as np
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.models.export import STANDARD_EXPORT_PRESETS
from app.models.timeline import TrackSubtype
from app.services.creative_style_planner import CoreStylePlannerService, CreativeGenerateRequest
from app.services.timeline_renderer import TimelineRenderer


def _make_source_mp4(path: Path, ffmpeg_path: str, duration: float = 5.0) -> None:
    subprocess.run(
        [
            ffmpeg_path, "-y",
            "-f", "lavfi", "-i", f"color=c=0x1e293b:s=360x640:r=24:d={duration}",
            "-f", "lavfi", "-i", f"sine=frequency=220:duration={duration}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            str(path), "-loglevel", "error",
        ],
        check=True,
    )


def _make_tone_mp3(path: Path, ffmpeg_path: str, freq: float = 80.0, duration: float = 8.0) -> None:
    # Low-bass pulsed track simulates slowed phonk vs high-freq sine simulating ambient/pop
    subprocess.run(
        [
            ffmpeg_path, "-y",
            "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={duration}",
            "-af", "tremolo=f=1.83:d=0.9",
            "-c:a", "libmp3lame", "-q:a", "4",
            str(path), "-loglevel", "error",
        ],
        check=True,
    )


def _seed_project(db_path: Path, src_video: Path) -> tuple[str, str]:
    pid = "proj_155"
    mid = "med_155"
    now = "2026-12-26T00:00:00+00:00"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, description, created_at, updated_at, storage_subdir) VALUES (?, ?, ?, ?, ?, ?)",
            (pid, "ZE-15.5 Project", "", now, now, pid),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 0, 'video', ?, 5.0, 360, 640, 24.0, 'h264', 'aac', 'available', 'extracted', '{}', 'none', ?, ?)
            """,
            (mid, pid, src_video.name, str(src_video), src_video.stat().st_size, now, now),
        )
        conn.execute(
            "INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at) VALUES ('r1', ?, ?, 'completed', ?, ?)",
            (pid, mid, now, now),
        )
        conn.execute(
            """
            INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at)
            VALUES ('sc_0', 'r1', ?, 0, 0.0, 4.5, 2.0, 0.85, ?)
            """,
            (mid, now),
        )
        conn.commit()
    return pid, mid


def test_stickers_api_upload_and_real_ffmpeg_overlay(tmp_path: Path):
    storage_root = tmp_path / "st_155"
    storage_root.mkdir()
    settings = Settings(storage_root=str(storage_root))
    src = tmp_path / "bg.mp4"
    _make_source_mp4(src, settings.ffmpeg_path, duration=4.0)

    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        db_path = Path(settings.storage_root) / "db" / "zezedit.db"
        pid, mid = _seed_project(db_path, src)

        # 1. Built-in royalty-free sticker library
        r_list = client.get(f"/api/v1/styles/stickers?project_id={pid}")
        assert r_list.status_code == 200
        builtins = r_list.json()
        keys = {s["id"] for s in builtins}
        assert {"lightning", "crown", "trophy", "shield", "fire", "skull_badge", "vs_badge"}.issubset(keys)

        # 2. Safe file serving + path traversal blocked
        r_png = client.get("/api/v1/styles/stickers/crown/file")
        assert r_png.status_code == 200 and r_png.headers["content-type"] == "image/png"
        assert r_png.content.startswith(b"\x89PNG")
        r_bad = client.get("/api/v1/styles/stickers/..%2Fsecret/file")
        assert r_bad.status_code in (400, 404)

        # 3. Upload a bright green custom PNG sticker (transparent around center)
        custom = np.zeros((128, 128, 4), dtype=np.uint8)
        cv2.circle(custom, (64, 64), 48, (32, 230, 32, 255), -1)
        ok, png_buf = cv2.imencode(".png", custom)
        assert ok
        r_up = client.post(
            "/api/v1/styles/stickers/upload",
            data={"project_id": pid, "label": "Green Dot"},
            files={"file": ("dot.png", png_buf.tobytes(), "image/png")},
        )
        assert r_up.status_code == 201, r_up.text
        custom_id = r_up.json()["id"]

        # 4. Generate a short with optional hook banner + custom sticker (subtitles strictly OFF)
        planner = CoreStylePlannerService(settings=settings, db_path=db_path)
        res = planner.generate(
            CreativeGenerateRequest(
                project_id=pid,
                media_asset_ids=[mid],
                primary_style_id="moment_highlight",
                hook_text="WAIT FOR IT",
                sticker_id=custom_id,
                sticker_position="top_right",
                sticker_start_sec=0.0,
                sticker_duration_sec=2.0,
                target_duration_sec=3.0,
                avoid_prior_segments=False,
                canvas_width=360,
                canvas_height=640,
                fps=24,
            )
        )
        assert res.plan.style.subtitles_enabled is False
        assert any("WAIT FOR IT" in ov.text for ov in res.plan.text_overlays)
        assert len(res.plan.sticker_overlays) == 1
        gfx_tr = next(t for t in res.timeline.tracks if t.track_subtype == TrackSubtype.GRAPHICS)
        assert len(gfx_tr.clips) == 1

        # 5. Real FFmpeg render confirms sticker pixel actually appears in top-right!
        mp_map, mi_map = {}, {}
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            for r in conn.execute("SELECT id, storage_path, width, height, audio_codec FROM media_assets").fetchall():
                p = Path(str(r["storage_path"]))
                if p.exists():
                    mp_map[str(r["id"])] = p
                    mi_map[str(r["id"])] = {"width": int(r["width"] or 360), "height": int(r["height"] or 640), "has_audio": bool(r["audio_codec"])}

        out_mp4 = tmp_path / "sticker_out.mp4"
        job_tmp = tmp_path / "sticker_tmp"
        job_tmp.mkdir(parents=True, exist_ok=True)
        renderer = TimelineRenderer(settings=settings, db_path=db_path)
        preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"].model_copy(
            update={"target_width": 360, "target_height": 640, "fps": 24.0}
        )
        cmd, _ = renderer._compile_ffmpeg_command(
            timeline=res.timeline,
            media_paths=mp_map,
            media_info=mi_map,
            preset=preset,
            output_path=out_mp4,
            job_temp_dir=job_tmp,
            include_audio=False,
        )
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, cwd=str(job_tmp))
        assert proc.returncode == 0, proc.stderr[-1200:]
        assert out_mp4.exists() and out_mp4.stat().st_size > 2000

        # Probe top-right region at t=0.5s — bright green dot should be visible
        raw = subprocess.run(
            [settings.ffmpeg_path, "-v", "error", "-ss", "0.5", "-i", str(out_mp4), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
            capture_output=True,
            check=True,
        ).stdout
        frame = np.frombuffer(raw, dtype=np.uint8).reshape((640, 360, 3))
        top_right = frame[45:115, 285:355, :]
        assert top_right[:, :, 1].max() > 180, f"Expected green sticker in top-right, got max G={top_right[:, :, 1].max()}"


def test_song_energy_matcher_ranks_uploaded_tracks(tmp_path: Path):
    storage_root = tmp_path / "st_match"
    storage_root.mkdir()
    settings = Settings(storage_root=str(storage_root))
    src = tmp_path / "bg.mp4"
    _make_source_mp4(src, settings.ffmpeg_path, duration=4.0)
    bass_mp3 = tmp_path / "phonk_bass.mp3"
    high_mp3 = tmp_path / "chill_high.mp3"
    _make_tone_mp3(bass_mp3, settings.ffmpeg_path, freq=70.0, duration=8.0)
    _make_tone_mp3(high_mp3, settings.ffmpeg_path, freq=660.0, duration=8.0)

    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        db_path = Path(settings.storage_root) / "db" / "zezedit.db"
        pid, _ = _seed_project(db_path, src)

        for fname, fp, title in (
            ("phonk_bass.mp3", bass_mp3, "Heavy Bass Phonk"),
            ("chill_high.mp3", high_mp3, "Bright Light Melody"),
        ):
            with open(fp, "rb") as fh:
                r_up = client.post(
                    f"/api/v1/projects/{pid}/music/upload",
                    files={"file": (fname, fh, "audio/mpeg")},
                    data={"title": title},
                )
            assert r_up.status_code == 201, r_up.text

        r_match = client.post(
            f"/api/v1/projects/{pid}/music/match-style",
            json={"style_id": "aura_sigma_freeze", "target_duration_sec": 6.0},
        )
        assert r_match.status_code == 200, r_match.text
        matches = r_match.json()
        assert len(matches) == 2
        assert matches[0]["title"] == "Heavy Bass Phonk"
        assert matches[0]["match_score"] >= matches[1]["match_score"]
        assert "BPM" in matches[0]["reason"]
