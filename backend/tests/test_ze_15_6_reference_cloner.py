"""Tests for ZE-15.6: Reference Style Cloner (Local Video -> Reusable Preset)."""

from __future__ import annotations

import sqlite3
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def _make_reference_short_mp4(path: Path, ffmpeg_path: str) -> None:
    """Synthesize a ~4.5s vertical Short with rapid color cuts (0.5s), white flash, B&W tail, and 110 BPM bass."""
    cmd = [
        ffmpeg_path, "-y",
        "-f", "lavfi", "-i", "color=c=red:s=270x480:r=24:d=0.55",
        "-f", "lavfi", "-i", "color=c=white:s=270x480:r=24:d=0.10",
        "-f", "lavfi", "-i", "color=c=blue:s=270x480:r=24:d=0.55",
        "-f", "lavfi", "-i", "color=c=lime:s=270x480:r=24:d=0.55",
        "-f", "lavfi", "-i", "color=c=yellow:s=270x480:r=24:d=0.55",
        "-f", "lavfi", "-i", "color=c=magenta:s=270x480:r=24:d=0.55",
        "-f", "lavfi", "-i", "color=c=0x505050:s=270x480:r=24:d=1.65",
        "-f", "lavfi", "-i", "sine=frequency=85:duration=4.5",
        "-filter_complex", "[0:v][1:v][2:v][3:v][4:v][5:v][6:v]concat=n=7:v=1:a=0[v];[7:a]tremolo=f=1.83:d=0.92[a]",
        "-map", "[v]", "-map", "[a]",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
        str(path), "-loglevel", "error",
    ]
    subprocess.run(cmd, check=True)


def _seed_project_with_video(db_path: Path, video_path: Path) -> tuple[str, str]:
    pid = "proj_clone"
    mid = "med_clone"
    now = "2026-12-26T00:00:00+00:00"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, description, created_at, updated_at, storage_subdir) VALUES (?, ?, ?, ?, ?, ?)",
            (pid, "Clone Test Project", "", now, now, pid),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 0, 'video', ?, 4.5, 270, 480, 24.0, 'h264', 'aac', 'available', 'extracted', '{}', 'none', ?, ?)
            """,
            (mid, pid, video_path.name, str(video_path), video_path.stat().st_size, now, now),
        )
        conn.execute(
            "INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at) VALUES ('r_cl', ?, ?, 'completed', ?, ?)",
            (pid, mid, now, now),
        )
        for i in range(4):
            st = float(i * 1.1)
            conn.execute(
                """
                INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at)
                VALUES (?, 'r_cl', ?, ?, ?, ?, ?, 0.85, ?)
                """,
                (f"sc_cl_{i}", mid, i, st, st + 1.0, st + 0.5, now),
            )
        conn.commit()
    return pid, mid


def test_clone_reference_analyze_save_and_apply(tmp_path: Path):
    storage_root = tmp_path / "st_clone"
    storage_root.mkdir()
    settings = Settings(storage_root=str(storage_root))
    ref_mp4 = tmp_path / "ref_sigma.mp4"
    _make_reference_short_mp4(ref_mp4, settings.ffmpeg_path)

    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        db_path = Path(settings.storage_root) / "db" / "zezedit.db"
        pid, mid = _seed_project_with_video(db_path, ref_mp4)

        # 1. Preview analysis without saving
        with open(ref_mp4, "rb") as fh:
            r_prev = client.post(
                "/api/v1/styles/clone-reference",
                files={"file": ("ref_sigma.mp4", fh, "video/mp4")},
                data={"project_id": pid, "save_preset": "false"},
            )
        assert r_prev.status_code == 200, r_prev.text
        data = r_prev.json()
        tel = data["telemetry"]
        assert tel["aspect_ratio"] == "9:16"
        assert tel["cut_count"] >= 4
        assert tel["median_shot_sec"] < 1.2
        assert tel["flash_per_min"] >= 10.0
        assert tel["has_bw_freeze_ending"] is True
        assert tel["has_audio"] is True
        assert data["recommended_style_id"] == "aura_sigma_freeze"
        assert data["recommended_config"]["overrides"]["subtitles_enabled"] is False
        assert data["saved_preset"] is None

        # 2. Save as reusable preset and apply onto the project media!
        with open(ref_mp4, "rb") as fh:
            r_save = client.post(
                "/api/v1/styles/clone-reference",
                files={"file": ("ref_sigma.mp4", fh, "video/mp4")},
                data={"project_id": pid, "preset_name": "My Cloned Sigma", "save_preset": "true"},
            )
        assert r_save.status_code == 200, r_save.text
        saved = r_save.json()["saved_preset"]
        assert saved is not None and saved["name"] == "My Cloned Sigma"

        r_list = client.get(f"/api/v1/styles/presets?project_id={pid}")
        assert any(p["id"] == saved["id"] for p in r_list.json())

        r_apply = client.post(
            f"/api/v1/styles/presets/{saved['id']}/apply",
            json={
                "project_id": pid,
                "media_asset_ids": [mid],
                "target_duration_sec": 4.0,
                "canvas_width": 360,
                "canvas_height": 640,
                "fps": 24,
            },
        )
        assert r_apply.status_code == 200, r_apply.text
        assert r_apply.json()["plan"]["style"]["subtitles_enabled"] is False
        assert r_apply.json()["timeline"] is not None

        # 3. Also test cloning directly from an existing library asset
        r_asset = client.post(
            "/api/v1/styles/clone-reference/from-asset",
            json={"media_asset_id": mid, "project_id": pid, "save_preset": False},
        )
        assert r_asset.status_code == 200, r_asset.text
        assert r_asset.json()["telemetry"]["cut_count"] >= 4

        # 4. Unsupported extension rejected cleanly
        r_bad = client.post(
            "/api/v1/styles/clone-reference",
            files={"file": ("notes.txt", b"hello world", "text/plain")},
            data={"save_preset": "false"},
        )
        assert r_bad.status_code in (400, 422)
