"""Phase 2 YouTube Production Completion: Native publishAt Scheduling, Quota/Rate-Limit Backoff, Recovery & Reconciliation Tests."""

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
from app.social.publishing.coordinator import MultiPublishCoordinator, compute_backoff_delay_seconds
from app.social.publishing.schemas import MultiPublishSubmitRequest
from app.social.publishing.sync import PublishStatusSynchronizer
from app.social.publishing.youtube import (
    validate_and_normalize_publish_at,
    validate_schedule_transition,
)


def _setup_yt_env(tmp_path: Path) -> Tuple[Settings, Path]:
    storage = StorageLayout.from_root(tmp_path / "storage")
    storage.ensure_directories()
    run_migrations(storage.db_file, Path(__file__).resolve().parents[1] / "migrations")
    settings = Settings(
        environment="test",
        storage_root=storage.root,
        social_publishing_enabled=True,
        social_encryption_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
    )
    cfg = SocialSubsystemConfig.from_settings(settings)
    cipher = SocialCredentialCipher(cfg)
    enc_tok = cipher.encrypt("tok_p2_1", account_id="soc_p2", platform="youtube")
    enc_ref = cipher.encrypt("ref_p2_1", account_id="soc_p2", platform="youtube")

    exp_file = storage.exports / "exp_p2.mp4"
    exp_file.write_bytes(b"0" * 2048)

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
            "VALUES ('exp_p2', 'p1', 'm1', 'Phase 2 Export', '9:16', 'completed', 'exp_p2.mp4', 'exports/exp_p2.mp4', '2026-01-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO social_accounts (id, owner_key, platform, account_name, account_id, access_token_enc, refresh_token_enc, created_at, updated_at) "
            "VALUES ('soc_p2', 'default', 'youtube', 'Test Ch', 'UC_P2', ?, ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
            (enc_tok, enc_ref),
        )

    SocialMetadataService(settings, storage.db_file).generate_metadata(
        MetadataGenerateRequest(project_id="p1", export_id="exp_p2", platforms=["youtube"])
    )
    return settings, storage.db_file


def test_publish_at_timezone_validation_and_dst_conversion() -> None:
    fixed_now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    # EDT (-04:00) converts accurately to UTC
    assert validate_and_normalize_publish_at("2026-06-02T10:30:00-04:00", now_utc=fixed_now) == "2026-06-02T14:30:00Z"
    # EST (-05:00) converts accurately to UTC
    assert validate_and_normalize_publish_at("2026-12-05T10:30:00-05:00", now_utc=fixed_now) == "2026-12-05T15:30:00Z"

    # Naive, past, current, and malformed timestamps rejected
    for bad in ("2026-06-02T10:30:00", "2026-06-01T11:59:59Z", "2026-06-01T12:00:00Z", "not-a-date"):
        with pytest.raises(ValidationError):
            validate_and_normalize_publish_at(bad, now_utc=fixed_now)

    # Existing uploaded/published videos cannot be scheduled via videos.insert
    with pytest.raises(ValidationError, match="already-uploaded"):
        validate_schedule_transition(existing_status="published", existing_remote_id="WTW2UvXeyC0", publish_at="2026-06-02T14:30:00Z")


def test_scheduled_youtube_upload_payload_and_non_published_state(tmp_path: Path) -> None:
    settings, db_path = _setup_yt_env(tmp_path)
    future_local = (datetime.now(timezone.utc) + timedelta(days=2)).astimezone(timezone(timedelta(hours=5, minutes=30)))
    future_iso = future_local.isoformat()
    expected_utc = future_local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    captured_status_objs: List[dict] = []

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if req.method == "POST" and "uploadType=resumable" in url:
            body = json.loads(req.content)
            captured_status_objs.append(body["status"])
            return httpx.Response(200, headers={"Location": "https://upload.yt/sess_sched"})
        if req.method == "PUT" and url == "https://upload.yt/sess_sched":
            return httpx.Response(201, json={"id": "yt_sched_1"})
        if req.method == "GET" and "youtube/v3/videos" in url:
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "yt_sched_1",
                            "processingDetails": {"processingStatus": "succeeded"},
                            "status": {
                                "uploadStatus": "processed",
                                "privacyStatus": "private",
                                "publishAt": expected_utc,
                            },
                        }
                    ]
                },
            )
        return httpx.Response(404)

    coord = MultiPublishCoordinator(settings, db_path, http_client=httpx.Client(transport=httpx.MockTransport(handler)))

    # Scheduling with non-private privacy must be rejected
    with pytest.raises(ValidationError, match="private"):
        coord.submit_publish_request(
            MultiPublishSubmitRequest(
                project_id="p1",
                export_id="exp_p2",
                selected_account_ids=["soc_p2"],
                idempotency_key="idem_sched_public_err",
                confirmed_by_user=True,
                privacy_settings={"soc_p2": "public"},
                publish_at=future_iso,
            ),
            run_async=False,
        )

    req = coord.submit_publish_request(
        MultiPublishSubmitRequest(
            project_id="p1",
            export_id="exp_p2",
            selected_account_ids=["soc_p2"],
            idempotency_key="idem_sched_ok",
            confirmed_by_user=True,
            privacy_settings={"soc_p2": "private"},
            publish_at=future_iso,
        ),
        run_async=False,
    )
    coord.execute_request_jobs(req.id)
    done = coord.repo.get_job(job_id=req.jobs[0].id, owner_key="default")
    assert done is not None
    assert captured_status_objs[0]["privacyStatus"] == "private"
    assert captured_status_objs[0]["publishAt"] == expected_utc
    assert done.status == "scheduled"
    assert done.remote_publication_status == "scheduled"
    assert done.publish_at == expected_utc


def test_quota_exhaustion_does_not_retry_while_rate_limit_uses_backoff(tmp_path: Path) -> None:
    assert compute_backoff_delay_seconds(0, retry_after_seconds=4.0) == 4.0
    d1 = compute_backoff_delay_seconds(1, base_seconds=1.0, max_seconds=30.0)
    assert 2.0 <= d1 <= 3.0

    settings, db_path = _setup_yt_env(tmp_path)
    attempts = {"rate": 0, "quota": 0}

    # 1. Rate-limit (429 with Retry-After) recovers via bounded retry without creating duplicates
    def rate_handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if req.method == "POST" and "uploadType=resumable" in url:
            attempts["rate"] += 1
            if attempts["rate"] == 1:
                return httpx.Response(
                    429,
                    headers={"Retry-After": "0.01"},
                    json={"error": {"message": "userRateLimitExceeded"}},
                )
            return httpx.Response(200, headers={"Location": "https://upload.yt/sess_rl"})
        if req.method == "PUT" and url == "https://upload.yt/sess_rl":
            return httpx.Response(201, json={"id": "yt_rl_1"})
        if req.method == "GET" and "youtube/v3/videos" in url:
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "yt_rl_1",
                            "processingDetails": {"processingStatus": "succeeded"},
                            "status": {"uploadStatus": "processed", "privacyStatus": "private"},
                        }
                    ]
                },
            )
        return httpx.Response(404)

    coord_rl = MultiPublishCoordinator(settings, db_path, http_client=httpx.Client(transport=httpx.MockTransport(rate_handler)))
    req_rl = coord_rl.submit_publish_request(
        MultiPublishSubmitRequest(
            project_id="p1",
            export_id="exp_p2",
            selected_account_ids=["soc_p2"],
            idempotency_key="idem_rl_1",
            confirmed_by_user=True,
            privacy_settings={"soc_p2": "private"},
        ),
        run_async=False,
    )
    coord_rl.execute_request_jobs(req_rl.id)
    done_rl = coord_rl.repo.get_job(job_id=req_rl.jobs[0].id, owner_key="default")
    assert done_rl is not None and done_rl.status == "published"
    assert attempts["rate"] == 2

    # 2. Daily quotaExceeded stops immediately without retry loops and flags quota_reset_required
    def quota_handler(req: httpx.Request) -> httpx.Response:
        attempts["quota"] += 1
        return httpx.Response(
            403,
            json={"error": {"message": "The request cannot be completed because you have exceeded your quota.", "errors": [{"reason": "quotaExceeded"}]}},
        )

    coord_q = MultiPublishCoordinator(settings, db_path, http_client=httpx.Client(transport=httpx.MockTransport(quota_handler)))
    req_q = coord_q.submit_publish_request(
        MultiPublishSubmitRequest(
            project_id="p1",
            export_id="exp_p2",
            selected_account_ids=["soc_p2"],
            idempotency_key="idem_quota_1",
            confirmed_by_user=True,
            privacy_settings={"soc_p2": "private"},
            allow_reupload=True,
        ),
        run_async=False,
    )
    coord_q.execute_request_jobs(req_q.id)
    failed_q = coord_q.repo.get_job(job_id=req_q.jobs[0].id, owner_key="default")
    assert failed_q is not None
    assert attempts["quota"] == 1
    assert failed_q.status == "requires_user_action"
    assert failed_q.error_category == "quota_exceeded"
    assert failed_q.quota_reset_required is True
    assert failed_q.next_retry_at is not None


def test_privacy_reconciliation_preserves_both_states_without_mutation(tmp_path: Path) -> None:
    settings, db_path = _setup_yt_env(tmp_path)
    mutated: List[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if req.method in ("PUT", "PATCH", "DELETE") and "googleapis.com/youtube/v3/videos" in url:
            mutated.append(req.method)
            return httpx.Response(500)
        if req.method == "POST":
            return httpx.Response(200, headers={"Location": "https://upload.yt/sess_rec"})
        if req.method == "PUT":
            return httpx.Response(201, json={"id": "yt_rec_p2"})
        if req.method == "GET" and "youtube/v3/videos" in url:
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "yt_rec_p2",
                            "processingDetails": {"processingStatus": "succeeded"},
                            "status": {"uploadStatus": "processed", "privacyStatus": "public"},
                        }
                    ]
                },
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    coord = MultiPublishCoordinator(settings, db_path, http_client=client)
    req = coord.submit_publish_request(
        MultiPublishSubmitRequest(
            project_id="p1",
            export_id="exp_p2",
            selected_account_ids=["soc_p2"],
            idempotency_key="idem_rec_p2",
            confirmed_by_user=True,
            privacy_settings={"soc_p2": "private"},
        ),
        run_async=False,
    )
    coord.execute_request_jobs(req.id)

    syncer = PublishStatusSynchronizer(settings, db_path, http_client=client)
    sync_res = syncer.sync_job(req.jobs[0].id)
    assert sync_res.synced is False
    assert sync_res.job.privacy_status == "private"
    assert sync_res.job.visibility_status == "public"
    assert sync_res.job.requires_reconciliation is True
    assert sync_res.job.observed_remote_privacy == "public"
    assert mutated == []
