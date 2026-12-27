"""Regression test ensuring generated presenter/TTS/SFX/export helper assets never leak into the Short Video Generator library."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def test_media_library_excludes_generated_presenter_tts_sfx_and_exports(tmp_path: Path):
    storage_root = tmp_path / "st_lib_filter"
    storage_root.mkdir()
    settings = Settings(storage_root=str(storage_root))
    app = create_app(settings_override=settings)

    with TestClient(app) as client:
        db_path = Path(settings.storage_root) / "db" / "zezedit.db"
        now = "2026-12-27T05:45:00+00:00"
        pid = "proj_lib_1"
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                "INSERT INTO projects (id, name, description, created_at, updated_at, storage_subdir) VALUES (?, ?, ?, ?, ?, ?)",
                (pid, "Lib Filter", "", now, now, pid),
            )
            rows = [
                ("med_real_01", "Mashle_S01E12.mkv", "video", str(storage_root / "media" / pid / "Mashle_S01E12.mkv")),
                ("avt_pres_01", "presenter_e5b7640b9f.mp4", "video", str(storage_root / "media" / pid / "_presenter" / "presenter_e5b7640b9f.mp4")),
                ("tts_narr_01", "50/50 Split Narration", "audio", str(storage_root / "media" / pid / "_tts" / "narration.wav")),
                ("sfx_whoosh_01", "whoosh.wav", "audio", str(storage_root / "media" / pid / "_sfx" / "whoosh.wav")),
                ("stk_fire_01", "fire.png", "image", str(storage_root / "media" / pid / "_stickers" / "fire.png")),
                ("med_exp_leak", "short_export.mp4", "video", str(storage_root / "exports" / pid / "short_export.mp4")),
            ]
            for aid, fname, mtype, spath in rows:
                conn.execute(
                    """
                    INSERT INTO media_assets (
                        id, project_id, original_filename, storage_path, is_external, media_type,
                        file_size_bytes, duration_seconds, availability_status, metadata_status,
                        metadata_json, proxy_status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 0, ?, 1024, 30.0, 'available', 'extracted', '{}', 'none', ?, ?)
                    """,
                    (aid, pid, fname, spath, mtype, now, now),
                )
            conn.commit()

        # Global library endpoint (used by Short Video Generator & sidebar badge)
        r_global = client.get("/api/v1/media?media_type=video")
        assert r_global.status_code == 200
        g_ids = [item["id"] for item in r_global.json()["items"]]
        assert g_ids == ["med_real_01"], f"Leaked internal assets into global library: {g_ids}"

        # Project media endpoint
        r_proj = client.get(f"/api/v1/projects/{pid}/media")
        assert r_proj.status_code == 200
        p_ids = [item["id"] for item in r_proj.json()["items"]]
        assert p_ids == ["med_real_01"], f"Leaked internal assets into project media: {p_ids}"
