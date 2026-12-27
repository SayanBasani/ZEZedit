"""Tests for ZE-16.3: Manual Hook Windows, Prompt Notes & Byte-Range Streaming API."""

from __future__ import annotations

import sqlite3
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def _make_mp3(path: Path, ffmpeg_path: str, duration: float = 12.0) -> None:
    subprocess.run(
        [
            ffmpeg_path, "-y",
            "-f", "lavfi", "-i", f"sine=frequency=110:duration={duration}",
            "-af", "tremolo=f=2.0:d=0.85",
            "-c:a", "libmp3lame", "-b:a", "128k",
            str(path), "-loglevel", "error",
        ],
        check=True,
    )


def test_hooks_crud_priority_promotion_and_byte_range_streaming(tmp_path: Path):
    storage_root = tmp_path / "st_163"
    storage_root.mkdir()
    settings = Settings(storage_root=str(storage_root))
    mp3_path = tmp_path / "hook_song.mp3"
    _make_mp3(mp3_path, settings.ffmpeg_path, duration=12.0)

    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        db_path = Path(settings.storage_root) / "db" / "zezedit.db"
        now = "2026-12-26T00:00:00+00:00"
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                "INSERT INTO projects (id, name, description, created_at, updated_at, storage_subdir) VALUES ('p1', 'P1', '', ?, ?, 'p1')",
                (now, now),
            )
            conn.commit()

        with open(mp3_path, "rb") as fh:
            r_up = client.post(
                "/api/v1/projects/p1/music/upload",
                files={"file": ("hook_song.mp3", fh, "audio/mpeg")},
                data={"title": "Hook Test Song"},
            )
        assert r_up.status_code == 201, r_up.text
        tid = r_up.json()["id"]

        # 1. Run GET /analysis convenience endpoint -> populates AI hooks
        r_an = client.get(f"/api/v1/music/{tid}/analysis?window_duration=6.0")
        assert r_an.status_code == 200, r_an.text
        assert len(r_an.json()["hooks"]) >= 1

        # 2. Validation rejects invalid hook bounds / unsupported moods
        assert client.post(f"/api/v1/music/{tid}/hooks", json={"label": "Bad", "start_time": 5.0, "end_time": 4.0}).status_code == 400
        assert client.post(f"/api/v1/music/{tid}/hooks", json={"label": "Too Short", "start_time": 1.0, "end_time": 1.2}).status_code == 400
        assert client.post(f"/api/v1/music/{tid}/hooks", json={"label": "Past End", "start_time": 2.0, "end_time": 99.0}).status_code == 400
        assert client.post(f"/api/v1/music/{tid}/hooks", json={"label": "Bad Mood", "start_time": 1.0, "end_time": 4.0, "mood_tag": "banana"}).status_code == 400

        # 3. Create manual pinned hook -> must appear FIRST ahead of AI hooks!
        r_cr = client.post(
            f"/api/v1/music/{tid}/hooks",
            json={
                "label": "My Best Drop",
                "start_time": 3.0,
                "end_time": 8.5,
                "mood_tag": "romantic",
                "prompt_note": "Save for slow-motion couple reveal",
                "is_pinned": True,
            },
        )
        assert r_cr.status_code == 201, r_cr.text
        manual_hk = r_cr.json()
        assert manual_hk["source"] == "manual" and manual_hk["is_pinned"] is True
        assert abs(manual_hk["duration"] - 5.5) < 0.01

        hooks = client.get(f"/api/v1/music/{tid}/hooks").json()
        assert hooks[0]["id"] == manual_hk["id"]
        assert len(client.get(f"/api/v1/music/{tid}/hooks?mood=romantic").json()) == 1

        # 4. Promote an AI hook by editing/pinning it, then force_refresh -> BOTH survive!
        ai_hk = next(h for h in hooks if h["source"] == "ai")
        r_prom = client.patch(
            f"/api/v1/music/{tid}/hooks/{ai_hk['id']}",
            json={"is_pinned": True, "prompt_note": "Keep this section too"},
        )
        assert r_prom.status_code == 200, r_prom.text
        assert r_prom.json()["source"] == "manual" and r_prom.json()["is_pinned"] is True

        client.post(f"/api/v1/music/{tid}/analyze?window_duration=6.0&force_refresh=true")
        after_hooks = client.get(f"/api/v1/music/{tid}/hooks").json()
        after_ids = {h["id"] for h in after_hooks}
        assert manual_hk["id"] in after_ids and ai_hk["id"] in after_ids

        # 5. Delete manual hook
        r_del = client.delete(f"/api/v1/music/{tid}/hooks/{manual_hk['id']}")
        assert r_del.status_code == 200 and r_del.json()["deleted"] is True

        # 6. RFC 7233 Byte-Range Audio Streaming
        expected_bytes = mp3_path.read_bytes()
        r_full = client.get(f"/api/v1/music/{tid}/stream")
        assert r_full.status_code == 200
        assert r_full.headers["accept-ranges"] == "bytes"
        assert r_full.headers["content-type"].startswith("audio/")
        assert len(r_full.content) == len(expected_bytes)

        r_part1 = client.get(f"/api/v1/music/{tid}/stream", headers={"Range": "bytes=0-99"})
        assert r_part1.status_code == 206
        assert r_part1.headers["content-range"] == f"bytes 0-99/{len(expected_bytes)}"
        assert r_part1.headers["content-length"] == "100"
        assert r_part1.content == expected_bytes[:100]

        r_part2 = client.get(f"/api/v1/music/{tid}/stream", headers={"Range": "bytes=500-999"})
        assert r_part2.status_code == 206
        assert r_part2.content == expected_bytes[500:1000]

        r_oor = client.get(f"/api/v1/music/{tid}/stream", headers={"Range": "bytes=99999999-"})
        assert r_oor.status_code == 416
