"""Tests for ZE-16.1: Music Library Schema, Metadata Auto-Extractor & Safe Delete API."""

from __future__ import annotations

import sqlite3
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services.music_metadata import extract_music_metadata_hints


def _make_tagged_mp3(path: Path, ffmpeg_path: str, *, title: str, artist: str, genre: str, comment: str) -> None:
    subprocess.run(
        [
            ffmpeg_path, "-y",
            "-f", "lavfi", "-i", "sine=frequency=220:duration=4.0",
            "-metadata", f"title={title}",
            "-metadata", f"artist={artist}",
            "-metadata", f"genre={genre}",
            "-metadata", f"comment={comment}",
            "-c:a", "libmp3lame", "-q:a", "4",
            str(path), "-loglevel", "error",
        ],
        check=True,
    )


def test_migration_0056_is_lf_and_mood_extractor_covers_all_moods():
    mig = Path(__file__).resolve().parents[1] / "migrations" / "0056_music_library_hooks.sql"
    raw = mig.read_bytes()
    assert b"\r\n" not in raw, "Migration 0056 must use LF line endings"

    cases = [
        ("Sad Rainy Piano Heartbreak", "Soft crying memories #sad #rain", "sad"),
        ("Montagem Slowed Phonk Fight Drop", "Aggressive anime edit", "action"),
        ("Romantic Sunset Violin Love Theme", "Sweet couple date", "romantic"),
        ("Dark Horror Suspense Thriller", "Scary mystery chase", "suspense"),
        ("Funny Goofy Meme Comedy Beat", "Hilarious blooper cartoon", "comedy"),
        ("Epic Orchestral Heroic Trailer", "Rising cinematic climax", "dramatic"),
        ("Chill Peaceful Scenic Ambient", "Dreamy sunset nature travel", "ambient"),
        ("90s Retro Memories Throwback", "Nostalgic flashback vibes", "nostalgic"),
    ]
    for title, desc, expected in cases:
        res = extract_music_metadata_hints(title=title, description=desc)
        assert expected in res.mood_tags, f"Expected '{expected}' in {res.mood_tags} for '{title}'"


def test_music_library_metadata_crud_filtering_and_safe_delete(tmp_path: Path):
    storage_root = tmp_path / "st_161"
    storage_root.mkdir()
    settings = Settings(storage_root=str(storage_root))
    sad_mp3 = tmp_path / "sad_piano.mp3"
    act_mp3 = tmp_path / "phonk_drop.mp3"
    _make_tagged_mp3(
        sad_mp3,
        settings.ffmpeg_path,
        title="Rainy Tears Piano",
        artist="Solo Keys",
        genre="Piano",
        comment="Sad heartbreak breakup emotional #sad #memories",
    )
    _make_tagged_mp3(
        act_mp3,
        settings.ffmpeg_path,
        title="Montagem Fury Phonk",
        artist="DJ Test",
        genre="Phonk",
        comment="Aggressive anime fight bass drop #phonk #amv",
    )

    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        db_path = Path(settings.storage_root) / "db" / "zezedit.db"
        now = "2026-12-26T00:00:00+00:00"
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                "INSERT INTO projects (id, name, description, created_at, updated_at, storage_subdir) VALUES ('p1', 'Proj 1', '', ?, ?, 'p1')",
                (now, now),
            )
            conn.execute(
                "INSERT INTO projects (id, name, description, created_at, updated_at, storage_subdir) VALUES ('p2', 'Proj 2', '', ?, ?, 'p2')",
                (now, now),
            )
            conn.commit()

        # 1. Upload with embedded ID3 tags (no manual mood specified -> auto-extracted!)
        with open(sad_mp3, "rb") as fh:
            r1 = client.post(
                "/api/v1/projects/p1/music/upload",
                files={"file": ("sad_piano.mp3", fh, "audio/mpeg")},
            )
        assert r1.status_code == 201, r1.text
        t_sad = r1.json()
        assert t_sad["title"] == "Rainy Tears Piano"
        assert t_sad["artist"] == "Solo Keys"
        assert "sad" in t_sad["mood_tags"]
        assert t_sad["genre_hint"] in ("piano", "phonk")
        assert t_sad["is_global"] is True

        with open(act_mp3, "rb") as fh:
            r2 = client.post(
                "/api/v1/projects/p1/music/upload",
                files={"file": ("phonk_drop.mp3", fh, "audio/mpeg")},
                data={"user_notes": "Best for fight climax", "is_global": "false"},
            )
        assert r2.status_code == 201, r2.text
        t_act = r2.json()
        assert "action" in t_act["mood_tags"]
        assert t_act["genre_hint"] == "phonk"
        assert t_act["is_global"] is False

        # 2. Global library listing & mood/search filtering
        r_all = client.get("/api/v1/music")
        assert r_all.status_code == 200 and len(r_all.json()) == 2

        r_p2 = client.get("/api/v1/music?project_id=p2&include_global=true")
        assert [t["id"] for t in r_p2.json()] == [t_sad["id"]]  # Only global track visible to p2

        r_sad_f = client.get("/api/v1/music?mood=sad&query=rainy")
        assert [t["id"] for t in r_sad_f.json()] == [t_sad["id"]]

        # 3. PATCH metadata updates persisted
        r_patch = client.patch(
            f"/api/v1/music/{t_sad['id']}",
            json={
                "user_notes": "Use 0:12-0:28 for quiet flashback",
                "mood_tags": ["sad", "nostalgic"],
                "tags": ["piano", "flashback"],
            },
        )
        assert r_patch.status_code == 200, r_patch.text
        assert r_patch.json()["user_notes"] == "Use 0:12-0:28 for quiet flashback"
        assert "nostalgic" in r_patch.json()["mood_tags"]

        # 4. Safe DELETE on unreferenced track removes DB row, hooks, analyses, media row, AND disk file
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            m_row = conn.execute("SELECT storage_path FROM media_assets WHERE id = ?", (t_sad["media_asset_id"],)).fetchone()
            sad_disk = Path(str(m_row["storage_path"]))
            assert sad_disk.is_file()
            # Attach a hook row to confirm cascade cleanup
            conn.execute(
                "INSERT INTO music_hooks (id, music_track_id, source, label, start_time, end_time, created_at, updated_at) VALUES ('hk1', ?, 'manual', 'Intro', 0.0, 2.0, ?, ?)",
                (t_sad["id"], now, now),
            )
            conn.commit()

        r_del1 = client.delete(f"/api/v1/music/{t_sad['id']}?delete_file=true")
        assert r_del1.status_code == 200, r_del1.text
        assert r_del1.json()["deleted"] is True
        assert r_del1.json()["file_deleted"] is True
        assert not sad_disk.exists()

        with sqlite3.connect(db_path) as conn:
            assert conn.execute("SELECT COUNT(*) FROM music_hooks WHERE id = 'hk1'").fetchone()[0] == 0
            assert conn.execute("SELECT COUNT(*) FROM media_assets WHERE id = ?", (t_sad["media_asset_id"],)).fetchone()[0] == 0

        # 5. Safe DELETE on referenced track (used by creative_editing_plans) keeps file intact!
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            m_row2 = conn.execute("SELECT storage_path FROM media_assets WHERE id = ?", (t_act["media_asset_id"],)).fetchone()
            act_disk = Path(str(m_row2["storage_path"]))
            assert act_disk.is_file()
            conn.execute(
                """
                INSERT INTO creative_editing_plans (
                    id, project_id, media_asset_id, title, primary_style_id,
                    music_media_id, plan_json, created_at, updated_at
                ) VALUES ('cep_ref', 'p1', ?, 'Ref Plan', 'action_music_sync', ?, '{}', ?, ?)
                """,
                (t_act["media_asset_id"], t_act["media_asset_id"], now, now),
            )
            conn.commit()

        r_del2 = client.delete(f"/api/v1/music/{t_act['id']}?delete_file=true")
        assert r_del2.status_code == 200, r_del2.text
        assert r_del2.json()["deleted"] is True
        assert r_del2.json()["file_deleted"] is False
        assert "referenced" in (r_del2.json()["reason"] or "")
        assert act_disk.is_file(), "Referenced audio file must be preserved on disk!"
