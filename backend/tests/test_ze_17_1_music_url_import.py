"""Tests for ZE-17.1: Reliable Direct YouTube / URL Audio Import & Metadata Word-Boundaries."""

from __future__ import annotations

import shutil
import sqlite3
import subprocess
from pathlib import Path
from unittest.mock import patch

from app.core.config import Settings
from app.main import create_app
from app.services.music_import_service import MusicImportFromUrlRequest, MusicImportService
from app.services.music_metadata import extract_music_metadata_hints
from fastapi.testclient import TestClient


def test_restriction_error_matcher_avoids_false_positives():
    svc = MusicImportService()
    # Warnings/words containing 'age' or 'sign' must NOT be misclassified as DRM/auth-gated
    assert svc._is_real_restriction_error("WARNING: NPM package (deno) skipped; error in message average") is False
    assert svc._is_real_restriction_error("WARNING: language tag missing in stage output") is False
    # Real restriction phrases MUST still be classified cleanly
    assert svc._is_real_restriction_error("ERROR: Sign in to confirm you’re not a bot") is True
    assert svc._is_real_restriction_error("ERROR: This video is private video") is True
    assert svc._is_real_restriction_error("ERROR: Age-restricted video") is True
    assert svc._is_real_restriction_error("ERROR: HTTP Error 403: Forbidden") is True
    assert svc._is_real_restriction_error("ERROR: Video unavailable") is True


def test_genre_word_boundary_avoids_post_production_false_match():
    hints = extract_music_metadata_hints(
        title="Najariya (Official Video)",
        description="A romantic wedding tale. Costume Stylist & Post Production credits.",
        raw_tags=["Indie Pop", "Pop", "Wedding song"],
    )
    assert "romantic" in hints.mood_tags
    assert hints.genre_hint == "pop"


def test_yt_dlp_command_passes_ffmpeg_location_bestaudio_and_js_runtime(tmp_path: Path):
    storage_root = tmp_path / "st_171"
    storage_root.mkdir()
    settings = Settings(storage_root=str(storage_root))
    app = create_app(settings_override=settings)
    with TestClient(app):
        db_path = storage_root / "db" / "zezedit.db"
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                "INSERT INTO projects (id,name,description,created_at,updated_at,storage_subdir) "
                "VALUES ('p1','P1','','2026-12-27T00:00:00Z','2026-12-27T00:00:00Z','p1')"
            )
            conn.commit()

        svc = MusicImportService(settings=settings, db_path=db_path)
        captured_cmds: list[list[str]] = []

        real_run = subprocess.run

        def fake_run(cmd, **kwargs):
            if "yt-dlp" not in str(cmd[0]).lower():
                return real_run(cmd, **kwargs)
            captured_cmds.append(list(cmd))
            # Write a real tiny mp3 into temp output directory so the full pipeline succeeds
            out_idx = cmd.index("-o") + 1
            out_dir = Path(cmd[out_idx]).parent
            mp3_out = out_dir / "track_abc123.mp3"
            real_run(
                [
                    settings.ffmpeg_path, "-y",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                    "-c:a", "libmp3lame", "-b:a", "128k",
                    str(mp3_out), "-loglevel", "error",
                ],
                check=True,
            )
            (out_dir / "track_abc123.info.json").write_text(
                '{"title":"Demo Love Song","uploader":"Artist X","description":"romantic vibe","tags":["indie pop","love"]}',
                encoding="utf-8",
            )
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with patch("app.services.music_import_service.subprocess.run", side_effect=fake_run):
            rec = svc.import_from_url(
                "p1",
                MusicImportFromUrlRequest(url="https://youtu.be/abc123xyz", is_global=True),
            )

        assert captured_cmds, "yt-dlp subprocess was not invoked"
        cmd0 = captured_cmds[0]
        assert "-f" in cmd0 and cmd0[cmd0.index("-f") + 1] == "bestaudio/best"
        assert "--ffmpeg-location" in cmd0
        if shutil.which("deno") or shutil.which("node") or shutil.which("bun"):
            assert "--js-runtimes" in cmd0
        assert rec.title == "Demo Love Song"
        assert rec.source_type == "youtube"
        assert "romantic" in rec.mood_tags
        assert rec.genre_hint == "pop"
