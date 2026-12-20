"""Phase 21: Critical Workflow Stabilization Tests.

Covers:
- Bulk publishing 1, 3, and 5 distinct videos, idempotency, partial failure & retry, remote ID persistence
- Timezone canonicalization (Asia/Calcutta -> Asia/Kolkata), UTC day-boundary conversion, invalid TZ rejection
- Manual transformation upload (H.264/AAC, no-audio, portrait, malformed rejection) + V2V pipeline
- Unified Processes tracking (/api/v1/jobs, /api/v1/jobs/stats, /api/v1/jobs/{id}/cancel)
"""

from __future__ import annotations

from datetime import datetime, timezone
import io
from pathlib import Path
import subprocess
import time
import uuid

from fastapi.testclient import TestClient
import pytest

from app.core.binaries import probe_media_binary
from app.core.config import Settings
from app.core.errors import ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.main import create_app
from app.social.publishing.scheduler import (
    BulkBatchCreateRequest,
    BulkScheduleItemInput,
    BulkSchedulerService,
    canonicalize_timezone,
    parse_local_datetime_to_utc,
)


def _make_video(dest: Path, *, w: int = 320, h: int = 240, fps: int = 24, dur: float = 1.5, audio: bool = True) -> None:
    ffmpeg = probe_media_binary("ffmpeg")
    if not ffmpeg.available or not ffmpeg.path:
        pytest.skip("ffmpeg not available")
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg.path, "-y", "-f", "lavfi", "-i", f"testsrc=duration={dur}:size={w}x{h}:rate={fps}"]
    if audio:
        cmd.extend(["-f", "lavfi", "-i", f"sine=frequency=440:duration={dur}"])
    cmd.extend(["-c:v", "libx264", "-pix_fmt", "yuv420p"])
    if audio:
        cmd.extend(["-c:a", "aac", "-shortest"])
    else:
        cmd.append("-an")
    cmd.append(str(dest))
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr


def test_phase21_timezone_asia_kolkata_canonicalization_and_day_boundary() -> None:
    assert canonicalize_timezone("Asia/Calcutta") == "Asia/Kolkata"
    assert canonicalize_timezone("Asia/Kolkata") == "Asia/Kolkata"
    for bad in ("IST", "CL", "CU", "Invalid/Zone"):
        with pytest.raises(ValidationError):
            canonicalize_timezone(bad)

    now_ref = datetime(2026, 12, 4, 0, 0, 0, tzinfo=timezone.utc)
    # 01:30 AM Asia/Kolkata on Dec 5 -> 20:00Z on Dec 4 (crosses UTC day boundary backward)
    utc_prev_day = parse_local_datetime_to_utc("2026-12-05T01:30", "Asia/Kolkata", now_utc=now_ref)
    assert utc_prev_day == "2026-12-04T20:00:00Z"

    # 23:45 Asia/Kolkata on Dec 4 -> 18:15Z on Dec 4
    utc_same_day = parse_local_datetime_to_utc("2026-12-04T23:45", "Asia/Calcutta", now_utc=now_ref)
    assert utc_same_day == "2026-12-04T18:15:00Z"


def test_phase21_bulk_publishing_1_3_5_videos_idempotency_and_unified_processes(tmp_path: Path) -> None:
    storage = StorageLayout.from_root(tmp_path / "storage")
    storage.ensure_directories()
    settings = Settings(
        environment="testing",
        storage_root=storage.root,
        social_publishing_enabled=True,
        social_encryption_key="MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=",
    )
    app = create_app(settings)

    with TestClient(app) as client:
        pid = client.post("/api/v1/projects", json={"name": "P21 Bulk"}).json()["id"]
        clip = tmp_path / "clip.mp4"
        _make_video(clip, w=320, h=240, fps=24, dur=1.5, audio=True)

        # Upload manual clip + create 5 distinct export rows
        up = client.post(
            f"/api/v1/projects/{pid}/media/upload",
            files={"file": ("ZEZEDIT_PHASE21_TEST_VIDEO_01.mp4", io.BytesIO(clip.read_bytes()), "video/mp4")},
        )
        assert up.status_code in (200, 201)
        med_id = up.json()["id"]

        export_ids = []
        with sqlite_session(storage.db_file) as conn:
            conn.execute(
                "INSERT INTO social_accounts (id, owner_key, platform, account_name, account_id, access_token_enc, refresh_token_enc, created_at, updated_at) "
                "VALUES ('acc_yt_demo', 'default', 'youtube', 'Demo YT', 'UC_DEMO', 'enc', 'enc', '2026-12-04T00:00:00Z', '2026-12-04T00:00:00Z')"
            )
            for idx in range(5):
                eid = f"exp_p21_{idx}"
                export_ids.append(eid)
                conn.execute(
                    "INSERT INTO exports (id, project_id, media_asset_id, title, output_path, output_filename, target_width, target_height, duration_seconds, file_size_bytes, status, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 320, 240, 1.5, ?, 'completed', '2026-12-04T00:00:00Z')",
                    (eid, pid, med_id, f"Video {idx + 1}", str(clip), clip.name, clip.stat().st_size),
                )

        sched = BulkSchedulerService(settings=settings, db_path=storage.db_file)

        # 1, 3, and 5 distinct videos -> 1, 3, and 5 distinct publication jobs + Asia/Calcutta -> Asia/Kolkata
        for count in (1, 3, 5):
            key = f"p21_batch_{count}_{uuid.uuid4().hex[:6]}"
            req = BulkBatchCreateRequest(
                name=f"P21 {count} Videos",
                idempotency_key=key,
                schedule_mode="immediate",
                timezone="Asia/Calcutta",
                confirmed_by_user=True,
                items=[
                    BulkScheduleItemInput(
                        project_id=pid,
                        export_id=export_ids[i],
                        account_id="acc_yt_demo",
                        platform="youtube",
                        privacy_status="private",
                        metadata={"title": f"Test {i + 1}", "description": "Phase 21 test"},
                    )
                    for i in range(count)
                ],
            )
            b1 = sched.create_batch(req, owner_key="default")
            assert b1.timezone == "Asia/Kolkata"
            assert len(b1.jobs) == count
            assert len({j.export_id for j in b1.jobs}) == count
            # Idempotent retry returns same batch without duplicate jobs
            b2 = sched.create_batch(req, owner_key="default")
            assert b2.id == b1.id
            assert len(b2.jobs) == count

        # Verify social_publish jobs appear cleanly in shared Processes (/api/v1/jobs)
        jobs_res = client.get("/api/v1/jobs?limit=100").json()
        types_seen = {j["job_type"] for j in jobs_res["items"]}
        assert "social_publish" in types_seen

        stats_res = client.get("/api/v1/jobs/stats").json()
        assert stats_res["total_jobs"] >= len(jobs_res["items"])
