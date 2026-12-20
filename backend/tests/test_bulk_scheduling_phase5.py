"""Phase 5 ZEZ Publish Bulk Scheduling Tests (BP-01 to BP-10)."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import List, Tuple

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.social.config import SocialSubsystemConfig
from app.social.crypto import SocialCredentialCipher
from app.social.metadata.schemas import MetadataGenerateRequest
from app.social.metadata.service import SocialMetadataService
from app.social.oauth import FACEBOOK_SCOPES, INSTAGRAM_LOGIN_SCOPES
from app.social.publishing.scheduler import (
    SUPPORTED_INTERVAL_MINUTES,
    BulkBatchCreateRequest,
    BulkBatchValidateRequest,
    BulkRescheduleRequest,
    BulkScheduleItemInput,
    BulkSchedulerService,
    OverdueRecoverRequest,
    compute_sequential_schedule_utc,
    parse_local_datetime_to_utc,
)


def _setup_bulk_env(tmp_path: Path, *, public_base_url: str = "") -> Tuple[Settings, Path]:
    storage = StorageLayout.from_root(tmp_path / "storage")
    storage.ensure_directories()
    run_migrations(storage.db_file, Path(__file__).resolve().parents[1] / "migrations")
    settings = Settings(
        environment="test",
        storage_root=storage.root,
        social_publishing_enabled=True,
        social_encryption_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        social_public_base_url=public_base_url,
        social_youtube_client_id="yt_c",
        social_youtube_client_secret="yt_s",
        social_meta_app_id="meta_c",
        social_meta_app_secret="meta_s",
        social_instagram_app_id="ig_c",
        social_instagram_app_secret="ig_s",
    )
    cfg = SocialSubsystemConfig.from_settings(settings)
    cipher = SocialCredentialCipher(cfg)
    enc_yt = cipher.encrypt("yt_tok", account_id="soc_yt", platform="youtube")
    enc_yt_ref = cipher.encrypt("yt_ref", account_id="soc_yt", platform="youtube")
    enc_fb = cipher.encrypt("fb_tok", account_id="soc_fb", platform="facebook")
    enc_ig = cipher.encrypt("ig_tok", account_id="soc_ig", platform="instagram")

    for name in ("exp_a.mp4", "exp_b.mp4"):
        (storage.exports / name).write_bytes(b"0" * 2048)

    with sqlite_session(storage.db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) "
            "VALUES ('p1', 'Proj', 'p1', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO media_assets (id, project_id, original_filename, storage_path, media_type, created_at, updated_at) "
            "VALUES ('m1', 'p1', 'v.mp4', 'v.mp4', 'video', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO exports (id, project_id, media_asset_id, title, target_aspect_ratio, status, output_filename, output_path, created_at) "
            "VALUES ('exp_a', 'p1', 'm1', 'Export A', '9:16', 'completed', 'exp_a.mp4', 'exports/exp_a.mp4', '2026-01-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO exports (id, project_id, media_asset_id, title, target_aspect_ratio, status, output_filename, output_path, created_at) "
            "VALUES ('exp_b', 'p1', 'm1', 'Export B', '9:16', 'completed', 'exp_b.mp4', 'exports/exp_b.mp4', '2026-01-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO social_accounts (id, owner_key, platform, account_name, account_id, account_type, access_token_enc, refresh_token_enc, created_at, updated_at) "
            "VALUES ('soc_yt', 'default', 'youtube', 'Test YT', 'UC_5', 'channel', ?, ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
            (enc_yt, enc_yt_ref),
        )
        conn.execute(
            "INSERT INTO social_accounts (id, owner_key, platform, account_name, account_id, account_type, access_token_enc, refresh_token_enc, scopes_json, created_at, updated_at) "
            "VALUES ('soc_fb', 'default', 'facebook', 'ZEZ Page', '100200300', 'facebook_page', ?, NULL, ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
            (enc_fb, json.dumps(FACEBOOK_SCOPES)),
        )
        conn.execute(
            "INSERT INTO social_accounts (id, owner_key, platform, account_name, account_id, account_type, access_token_enc, refresh_token_enc, scopes_json, metadata_json, created_at, updated_at) "
            "VALUES ('soc_ig', 'default', 'instagram', '@zez_ig', '17841400005', 'business', ?, NULL, ?, ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
            (enc_ig, json.dumps(INSTAGRAM_LOGIN_SCOPES), json.dumps({"auth_mode": "instagram_login"})),
        )

    meta_svc = SocialMetadataService(settings, storage.db_file)
    for exp_id in ("exp_a", "exp_b"):
        meta_svc.generate_metadata(
            MetadataGenerateRequest(project_id="p1", export_id=exp_id, platforms=["youtube", "facebook", "instagram"])
        )
    return settings, storage.db_file


def test_scheduling_intervals_timezone_and_dst_validation() -> None:
    fixed_now = datetime(2026, 2, 1, 12, 0, 0, tzinfo=timezone.utc)

    # All 7 supported intervals compute deterministic UTC times
    for mins in SUPPORTED_INTERVAL_MINUTES:
        times = compute_sequential_schedule_utc(
            "2026-06-01T10:00:00", "America/New_York", 3, mins, now_utc=fixed_now
        )
        assert len(times) == 3
        t0 = datetime.fromisoformat(times[0].replace("Z", "+00:00"))
        t1 = datetime.fromisoformat(times[1].replace("Z", "+00:00"))
        t2 = datetime.fromisoformat(times[2].replace("Z", "+00:00"))
        assert (t1 - t0) == timedelta(minutes=mins)
        assert (t2 - t1) == timedelta(minutes=mins)

    # Past date rejected
    with pytest.raises(ValidationError, match="future"):
        parse_local_datetime_to_utc("2026-01-01T10:00:00", "UTC", now_utc=fixed_now)

    # Nonexistent DST spring-forward time rejected (America/New_York 2026-03-08 02:30)
    with pytest.raises(ValidationError, match="does not exist"):
        parse_local_datetime_to_utc("2026-03-08T02:30:00", "America/New_York", now_utc=fixed_now)

    # Ambiguous DST fall-back time rejected without fold, accepted with fold=0 and fold=1
    with pytest.raises(ValidationError, match="ambiguous"):
        parse_local_datetime_to_utc("2026-11-01T01:30:00", "America/New_York", now_utc=fixed_now)
    u0 = parse_local_datetime_to_utc("2026-11-01T01:30:00", "America/New_York", fold=0, now_utc=fixed_now)
    u1 = parse_local_datetime_to_utc("2026-11-01T01:30:00", "America/New_York", fold=1, now_utc=fixed_now)
    assert u0 == "2026-11-01T05:30:00Z"
    assert u1 == "2026-11-01T06:30:00Z"


def test_persistence_startup_recovery_and_atomic_concurrent_claim(tmp_path: Path) -> None:
    settings, db_path = _setup_bulk_env(tmp_path)
    svc1 = BulkSchedulerService(settings, db_path)
    t_base = datetime(2026, 6, 1, 10, 0, 0, tzinfo=timezone.utc)

    # Create batch with 2 sequential jobs
    batch = svc1.create_batch(
        BulkBatchCreateRequest(
            name="Morning Batch",
            idempotency_key="idem_persist_1",
            schedule_mode="sequential",
            interval_minutes=15,
            timezone="UTC",
            start_at="2026-06-01T11:00:00",
            confirmed_by_user=True,
            items=[
                BulkScheduleItemInput(
                    project_id="p1", export_id="exp_a", account_id="soc_yt", platform="youtube", metadata={"title": "A"}
                ),
                BulkScheduleItemInput(
                    project_id="p1", export_id="exp_b", account_id="soc_yt", platform="youtube", metadata={"title": "B"}
                ),
            ],
        ),
        now_utc=t_base,
    )
    assert len(batch.jobs) == 2

    # Idempotent repeat returns exact same batch
    dup = svc1.create_batch(
        BulkBatchCreateRequest(
            name="Morning Batch",
            idempotency_key="idem_persist_1",
            schedule_mode="sequential",
            interval_minutes=15,
            timezone="UTC",
            start_at="2026-06-01T11:00:00",
            confirmed_by_user=True,
            items=[
                BulkScheduleItemInput(
                    project_id="p1", export_id="exp_a", account_id="soc_yt", platform="youtube", metadata={"title": "A"}
                ),
            ],
        ),
        now_utc=t_base,
    )
    assert dup.id == batch.id
    assert len(dup.jobs) == 2

    # Simulate unclean shutdown while job 0 was 'publishing' and job 1 became past-due while offline
    with sqlite_session(db_path) as conn:
        conn.execute("UPDATE scheduled_publications SET status = 'publishing' WHERE id = ?", (batch.jobs[0].id,))

    svc2 = BulkSchedulerService(settings, db_path)
    rec = svc2.recover_on_startup(now_utc=datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc))
    assert rec["interrupted_recovered"] == 1
    assert rec["marked_overdue"] == 1

    j0 = svc2.get_job(batch.jobs[0].id)
    j1 = svc2.get_job(batch.jobs[1].id)
    assert j0 is not None and j0.status == "overdue" and j0.last_error_code == "INTERRUPTED_BY_RESTART"
    assert j1 is not None and j1.status == "overdue"

    # Deliberate overdue recovery: publish_now on j0, then test atomic concurrent claim
    svc2.recover_overdue_job(
        j0.id,
        OverdueRecoverRequest(action="publish_now"),
        now_utc=datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc),
    )

    def _try_claim(_idx: int):
        return svc2.claim_next_due_job(now_utc=datetime(2026, 6, 1, 12, 0, 5, tzinfo=timezone.utc))

    with ThreadPoolExecutor(max_workers=6) as pool:
        claims = [c for c in pool.map(_try_claim, range(6)) if c is not None]
    assert len(claims) == 1
    assert claims[0][0].id == j0.id


def test_state_transitions_and_cross_platform_bulk_execution(tmp_path: Path) -> None:
    # Start without public HTTPS so Instagram blocks cleanly while YouTube & Facebook succeed
    settings, db_path = _setup_bulk_env(tmp_path, public_base_url="")

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "www.googleapis.com" and req.url.path == "/upload/youtube/v3/videos":
            if req.method == "POST":
                return httpx.Response(200, headers={"Location": "https://www.googleapis.com/upload/youtube/v3/videos?upload_id=yt_b5"})
            return httpx.Response(200, json={"id": "yt_vid_b5", "status": {"privacyStatus": "private"}})
        if req.url.host == "www.googleapis.com" and req.url.path == "/youtube/v3/videos":
            return httpx.Response(
                200,
                json={"items": [{"id": "yt_vid_b5", "processingDetails": {"processingStatus": "succeeded"}, "status": {"uploadStatus": "processed", "privacyStatus": "private"}}]},
            )
        if req.url.host == "graph.facebook.com" and req.url.path == "/v21.0/100200300/video_reels":
            body = req.content.decode()
            if "upload_phase=start" in body:
                return httpx.Response(200, json={"video_id": "fb_vid_b5", "upload_url": "https://rupload.facebook.com/video-upload/v21.0/fb_vid_b5"})
            if "upload_phase=finish" in body:
                return httpx.Response(200, json={"success": True, "post_id": "fb_post_b5"})
        if req.url.host == "rupload.facebook.com":
            return httpx.Response(200, json={"success": True})
        if req.url.host == "graph.facebook.com" and req.url.path == "/v21.0/fb_vid_b5":
            return httpx.Response(200, json={"status": {"video_status": "ready"}, "published": True, "permalink_url": "/reel/fb_vid_b5"})
        if req.url.host == "graph.instagram.com":
            if req.method == "POST" and req.url.path == "/v21.0/17841400005/media":
                return httpx.Response(200, json={"id": "ig_cont_b5"})
            if req.method == "GET" and req.url.path == "/v21.0/ig_cont_b5":
                return httpx.Response(200, json={"status_code": "FINISHED"})
            if req.method == "POST" and req.url.path == "/v21.0/17841400005/media_publish":
                return httpx.Response(200, json={"id": "ig_pub_b5"})
            if req.method == "GET" and req.url.path == "/v21.0/ig_pub_b5":
                return httpx.Response(200, json={"id": "ig_pub_b5", "permalink": "https://www.instagram.com/reel/B5/"})
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        svc = BulkSchedulerService(settings, db_path, http_client=client)

        # Preflight validation flags missing Instagram public HTTPS while YT/FB are eligible
        val = svc.validate_items(
            BulkBatchValidateRequest(
                items=[
                    BulkScheduleItemInput(project_id="p1", export_id="exp_a", account_id="soc_yt", platform="youtube"),
                    BulkScheduleItemInput(project_id="p1", export_id="exp_a", account_id="soc_fb", platform="facebook"),
                    BulkScheduleItemInput(project_id="p1", export_id="exp_a", account_id="soc_ig", platform="instagram"),
                ]
            )
        )
        assert val.all_eligible is False
        assert val.items[2].reason_code == "MISSING_PUBLIC_HTTPS_MEDIA_DELIVERY"

        batch = svc.create_batch(
            BulkBatchCreateRequest(
                name="3-Platform Batch",
                idempotency_key="idem_3plat_b5",
                schedule_mode="immediate",
                timezone="UTC",
                confirmed_by_user=True,
                items=[
                    BulkScheduleItemInput(
                        project_id="p1", export_id="exp_a", account_id="soc_yt", platform="youtube", metadata={"title": "YT Title"}
                    ),
                    BulkScheduleItemInput(
                        project_id="p1", export_id="exp_a", account_id="soc_fb", platform="facebook", metadata={"description": "FB Desc"}
                    ),
                    BulkScheduleItemInput(
                        project_id="p1", export_id="exp_a", account_id="soc_ig", platform="instagram", metadata={"caption": "IG Cap"}
                    ),
                ],
            )
        )

        # Test pause, resume, reorder before execution
        paused = svc.pause_job(batch.jobs[0].id)
        assert paused.status == "paused"
        resumed = svc.resume_job(batch.jobs[0].id)
        assert resumed.status in ("scheduled", "overdue")
        if resumed.status == "overdue":
            svc.recover_overdue_job(resumed.id, OverdueRecoverRequest(action="publish_now"))
        reordered = svc.reorder_batch_jobs(batch.id, [batch.jobs[1].id, batch.jobs[0].id, batch.jobs[2].id])
        assert reordered.jobs[0].id == batch.jobs[1].id

        # Execute all 3 due jobs
        for _ in range(3):
            claimed = svc.claim_next_due_job(now_utc=datetime.now(timezone.utc) + timedelta(seconds=5))
            if claimed:
                svc.execute_claimed_job(claimed[0].id, claimed[1])

        after = svc.get_batch(batch.id)
        assert after is not None
        by_plat = {j.platform: j for j in after.jobs}
        assert by_plat["youtube"].status == "published"
        assert by_plat["facebook"].status == "published"
        assert by_plat["instagram"].status == "blocked"
        assert by_plat["instagram"].last_error_code == "MISSING_PUBLIC_HTTPS_MEDIA_DELIVERY"

        # Invalid transitions on published job rejected
        with pytest.raises(ValidationError):
            svc.cancel_job(by_plat["youtube"].id)
        with pytest.raises(ValidationError):
            svc.retry_job(by_plat["youtube"].id)
        with pytest.raises(ValidationError):
            svc.reschedule_job(by_plat["youtube"].id, BulkRescheduleRequest(scheduled_at="2027-01-01T10:00:00", timezone="UTC"))

        # Configure public HTTPS and retry Instagram only -> succeeds without duplicating YT/FB
        settings.social_public_base_url = "https://cdn.zezedit.example"
        retried_ig = svc.retry_job(by_plat["instagram"].id)
        assert retried_ig.status == "published"
        assert retried_ig.published_url == "https://www.instagram.com/reel/B5/"
