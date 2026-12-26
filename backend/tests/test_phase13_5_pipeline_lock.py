"""End-to-End Pipeline Lock Test for ZE-13.5.

Verifies that passing `presenter_profile_id` (with a locked exact face photo and linked
reference `voice_profile_id`) through `/api/v1/styles/generate` produces a real H.264/AAC
presenter asset with matching SHA-256 identity lock metadata and compiles a valid
corner-PiP timeline sequence.
"""

from __future__ import annotations

import io
import json
import math
import sqlite3
import struct
import subprocess
import wave
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def _make_png_bytes(width: int = 320, height: int = 320) -> bytes:
    img = np.full((height, width, 3), (38, 48, 70), dtype=np.uint8)
    cv2.circle(img, (width // 2, height // 2), 68, (205, 185, 165), -1)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return buf.tobytes()


def _make_wav_bytes(freq_hz: float = 125.0, duration_sec: float = 2.0, sr: int = 16000) -> bytes:
    n = int(sr * duration_sec)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n):
            t = i / sr
            env = 0.25 + 0.7 * max(0.0, math.sin(2.0 * math.pi * 2.2 * t))
            sig = math.sin(2.0 * math.pi * freq_hz * t)
            sample = int(max(-32767, min(32767, 15000 * env * sig)))
            frames.extend(struct.pack("<h", sample))
        wf.writeframes(bytes(frames))
    return buf.getvalue()


def _make_test_mp4(path: Path) -> Path:
    cmd = [
        "ffmpeg",
        "-y",
        "-f", "lavfi", "-i", "testsrc2=duration=4:size=640x360:rate=24",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
        str(path),
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    return path


def test_styles_generate_locks_presenter_identity_and_linked_voice(tmp_path: Path):
    storage_root = tmp_path / "storage"
    settings = Settings(environment="test", storage_root=storage_root, auto_initialize=True)
    app = create_app(settings)

    src_mp4 = _make_test_mp4(tmp_path / "src_clip.mp4")

    with TestClient(app) as client:
        proj_id = client.post("/api/v1/projects", json={"name": "ZE13.5 Lock Test"}).json()["id"]

        # Upload real source video
        with src_mp4.open("rb") as f:
            up_vid = client.post(
                f"/api/v1/projects/{proj_id}/media/upload",
                files={"file": ("src_clip.mp4", f, "video/mp4")},
            )
        assert up_vid.status_code in {200, 201}
        media_id = up_vid.json()["id"]

        # Seed minimal analyzed scene row so moment index finds footage deterministically
        db_path = storage_root / "db" / "zezedit.db"
        conn = sqlite3.connect(db_path)
        conn.execute(
            """
            INSERT INTO analysis_runs (
                id, project_id, media_asset_id, status, profile, config_json,
                progress_pct, created_at, updated_at
            ) VALUES ('run_ze135', ?, ?, 'completed', 'balanced', '{}', 100.0, '2026-12-26T00:00:00Z', '2026-12-26T00:00:00Z')
            """,
            (proj_id, media_id),
        )
        conn.execute(
            """
            INSERT INTO scene_narrative_metadata (
                id, analysis_run_id, media_asset_id, scene_index, start_time, end_time,
                motion_score, camera_shot, character_count, interaction_mode,
                character_ids_json, signals_json, prosody_json, summary_text, created_at
            ) VALUES (
                'scn_ze135_1', 'run_ze135', ?, 0, 0.0, 3.8, 0.72, 'medium', 1, 'solo',
                '[]', ?, '{}', 'Key moment unfolds on screen', '2026-12-26T00:00:00Z'
            )
            """,
            (
                media_id,
                json.dumps(
                    {
                        "emotions": {"determination": 0.9},
                        "actions": {"task_craft_demo": 0.5},
                        "genres": {"dramatic": 0.8},
                    }
                ),
            ),
        )
        conn.commit()
        conn.close()

        # Upload authorized reference voice sample
        wav_bytes = _make_wav_bytes(freq_hz=125.0, duration_sec=2.0)
        vref = client.post(
            "/api/v1/voice-studio/profiles/analyze-reference",
            data={
                "project_id": proj_id,
                "save_profile": "true",
                "name": "Locked Host Voice",
                "owner_authorized": "true",
                "authorization_note": "Authorized test voice",
            },
            files={"file": ("ref.wav", wav_bytes, "audio/wav")},
        )
        assert vref.status_code == 200
        vp_id = vref.json()["voice_profile_id"]

        # Create locked exact-photo presenter linked to that voice profile
        prs = client.post(
            "/api/v1/voice-studio/presenters",
            json={
                "project_id": proj_id,
                "name": "Locked Host Face",
                "source_type": "reference_photo",
                "provider_id": "cpu_photo_rig",
                "linked_voice_profile_id": vp_id,
                "default_layout": "pip_br",
                "consent_confirmed": True,
            },
        )
        assert prs.status_code == 201
        prs_id = prs.json()["id"]

        png_bytes = _make_png_bytes(320, 320)
        up_img = client.post(
            f"/api/v1/voice-studio/presenters/{prs_id}/reference-image",
            files={"file": ("me.png", png_bytes, "image/png")},
            data={"consent_confirmed": "true"},
        )
        assert up_img.status_code == 200
        expected_sha = up_img.json()["profile"]["reference_image_sha256"]

        # Generate Style #14 AI Avatar Presenter edit with locked identity & linked voice
        gen = client.post(
            "/api/v1/styles/generate",
            json={
                "project_id": proj_id,
                "media_asset_ids": [media_id],
                "primary_style_id": "ai_avatar_presenter",
                "presenter_profile_id": prs_id,
                "presenter_layout": "pip_br",
                "script_text": "Watch this key moment unfold right now.",
                "target_duration_sec": 4.0,
                "canvas_width": 360,
                "canvas_height": 640,
                "compile_timeline": True,
                "save_to_db": True,
            },
        )
        assert gen.status_code == 200, gen.text
        body = gen.json()
        assert body["voiceover_asset_id"] is not None
        assert body["presenter_asset_id"] is not None
        assert body["plan"]["timeline_id"] is not None

        # Verify persisted presenter asset metadata records the exact locked SHA-256
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT storage_path, video_codec, audio_codec, metadata_json FROM media_assets WHERE id = ?",
            (body["presenter_asset_id"],),
        ).fetchone()
        conn.close()
        assert row is not None
        assert row["video_codec"] == "h264"
        assert row["audio_codec"] == "aac"
        meta = json.loads(row["metadata_json"])
        assert meta["presenter_profile_id"] == prs_id
        assert meta["provider_id"] == "cpu_photo_rig"
        assert meta["identity_sha256"] == expected_sha
        assert meta["is_locked"] is True
        assert Path(row["storage_path"]).is_file()

        # Verify compiled segment includes PiP overlay box on secondary track
        segs = body["plan"]["segments"]
        overlay_segs = [s for s in segs if s.get("track_slot") == "secondary"]
        assert len(overlay_segs) == 1
        assert overlay_segs[0]["source_media_id"] == body["presenter_asset_id"]
        assert overlay_segs[0]["layout_box"].startswith("box:")
