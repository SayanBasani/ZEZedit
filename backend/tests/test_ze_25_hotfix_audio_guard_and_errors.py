"""Regression tests for pre-Phase 26 hotfixes:
  1. Reject audio-only assets in single & batch Creative Style generation.
  2. Hide imported music MP3s (mus_yt_/mus_url_/mus_ext_) from Video Library listings.
  3. Preserve tail FFmpeg error lines in sanitize_diagnostic_message(keep_tail=True).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import ValidationError
from app.db.connection import sqlite_session
from app.main import create_app
from app.services.creative_batch_service import CreativeBatchRequest, CreativeBatchService
from app.services.creative_style_planner import CoreStylePlannerService, CreativeGenerateRequest
from app.services.hardware_acceleration import sanitize_diagnostic_message
from app.services.media import MediaService


def _setup_db(tmp_path: Path):
    storage_root = tmp_path / "storage"
    settings = Settings(storage_root=str(storage_root))
    app = create_app(settings)
    with TestClient(app):
        pass  # runs lifespan schema migrations into tmp storage_root
    db_file = storage_root / "db" / "zezedit.db"
    now = "2026-12-28T00:00:00+00:00"
    with sqlite_session(db_file) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO projects (id, name, description, created_at, updated_at, storage_subdir) "
            "VALUES ('p1', 'Test', '', ?, ?, 'p1')",
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, availability_status, metadata_status,
                metadata_json, proxy_status, created_at, updated_at
            ) VALUES
              ('med_aud_1', 'p1', 'mus_yt_abc123_Anime_Track.mp3', 'storage/media/p1/mus_yt_abc123.mp3', 0, 'audio', 1024, 60.0, 'available', 'extracted', '{}', 'none', ?, ?),
              ('med_vid_1', 'p1', 'Mashle_EP12.mkv', 'storage/media/p1/Mashle_EP12.mkv', 0, 'video', 4096, 120.0, 'available', 'extracted', '{}', 'none', ?, ?)
            """,
            (now, now, now, now),
        )
        conn.commit()
    return settings, db_file


def test_single_and_batch_generation_reject_audio_only_asset(tmp_path: Path) -> None:
    settings, db_file = _setup_db(tmp_path)
    planner = CoreStylePlannerService(settings=settings, db_path=db_file)
    req = CreativeGenerateRequest(
        project_id="p1",
        media_asset_ids=["med_aud_1"],
        primary_style_id="action_compilation",
    )
    with pytest.raises(ValidationError, match="Audio-only"):
        planner.generate(req)

    batches = CreativeBatchService(settings=settings, db_path=db_file)
    with pytest.raises(ValidationError, match="Audio-only"):
        batches.submit_batch(CreativeBatchRequest(request=req, output_count=3))


def test_video_library_hides_imported_music_mp3s(tmp_path: Path) -> None:
    settings, db_file = _setup_db(tmp_path)
    svc = MediaService(settings=settings, db_path=db_file)
    assets, total = svc.list_media_assets(project_id="p1", include_internal=False, return_total=True)
    ids = [a.id for a in assets]
    assert "med_vid_1" in ids
    assert "med_aud_1" not in ids
    assert total == 1


def test_sanitize_diagnostic_message_keep_tail_preserves_real_error() -> None:
    noisy = (
        "Input #4, mp3, from 'C:\\Users\\demo\\mus_yt_123.mp3': "
        "Metadata: encoder : Lavf63.16.100 Duration: 00:01:21.07, bitrate: 254 kb/s "
        + ("Stream metadata filler line. " * 12)
        + "Stream specifier ':v' matches no streams. Error binding filtergraph inputs/outputs: Invalid argument"
    )
    out = sanitize_diagnostic_message(noisy, max_len=320, keep_tail=True)
    assert "matches no streams" in out
    assert "Invalid argument" in out
    assert len(out) <= 320
