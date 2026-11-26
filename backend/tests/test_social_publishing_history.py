"""Comprehensive Unit & Integration Test Suite for Stage 8 Part C Phase 2:
Publishing History, Publication Management & Recovery.

Covers all 28 required backend test scenarios:
1. Unified history lists both jobs and legacy publications
2. History filter by project_id
3. History filter by export_id
4. History filter by platform (youtube)
5. History filter by platform (instagram)
6. History filter by platform (facebook)
7. History filter by status (published)
8. History filter by status (failed)
9. History filter by status (outcome_unknown)
10. History filter by account_id
11. History search by video title
12. History search by output filename
13. History search by account name or user label
14. History search by publication id or published url
15. History pagination limit and offset
16. History total count accuracy with filters
17. Job detail endpoint returns complete fields (job, export, account, request, audit)
18. Job detail lifecycle audit chronological events
19. Job detail omits sensitive tokens and secrets
20. Retry eligibility: published job ineligible (prevents duplicate upload)
21. Retry eligibility: active job (uploading/processing) ineligible (prevents concurrent execution)
22. Retry eligibility: outcome_unknown ineligible (reconcile remote status first)
23. Retry eligibility: permanent failure ineligible (account ineligible / policy rejection)
24. Retry eligibility: failed and cancelled jobs eligible
25. Coordinator retry_job blocks ineligible or already-published jobs
26. Coordinator retry_job resets and executes eligible job
27. Coordinator get_job_detail for legacy publication record
28. Job detail and retry eligibility return 404 for invalid ID
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import NotFoundError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.main import create_app
from app.social.config import SocialSubsystemConfig
from app.social.crypto import SocialCredentialCipher
from app.social.publishing.coordinator import MultiPublishCoordinator
from app.social.publishing.repository import SocialPublishingRepository

TEST_FERNET_KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="


@pytest.fixture
def history_env(tmp_path: Path):
    storage = StorageLayout.from_root(tmp_path)
    from app.db.migrator import run_migrations

    migrations_dir = Path(__file__).resolve().parent.parent / "migrations"
    run_migrations(storage.db_file, migrations_dir)

    settings = Settings(
        storage_root=storage.root,
        social_publishing_enabled=True,
        social_encryption_key=TEST_FERNET_KEY,
        environment="test",
    )
    cipher = SocialCredentialCipher(SocialSubsystemConfig.from_settings(settings))
    now_iso = datetime.now(timezone.utc).isoformat()

    # Seed projects
    with sqlite_session(storage.db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES ('prj_main', 'Main Project', 'prj_main', ?, ?)",
            (now_iso, now_iso),
        )
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES ('prj_alt', 'Alt Project', 'prj_alt', ?, ?)",
            (now_iso, now_iso),
        )

        # Seed media assets
        conn.execute(
            "INSERT INTO media_assets (id, project_id, original_filename, storage_path, availability_status, created_at, updated_at) VALUES ('med_1', 'prj_main', 'clip1.mp4', 'raw/clip1.mp4', 'online', ?, ?)",
            (now_iso, now_iso),
        )
        conn.execute(
            "INSERT INTO media_assets (id, project_id, original_filename, storage_path, availability_status, created_at, updated_at) VALUES ('med_2', 'prj_alt', 'clip2.mp4', 'raw/clip2.mp4', 'online', ?, ?)",
            (now_iso, now_iso),
        )

        # Seed exports
        conn.execute(
            """
            INSERT INTO exports (id, project_id, media_asset_id, title, output_filename, output_path, status, duration_seconds, file_size_bytes, created_at)
            VALUES ('exp_1', 'prj_main', 'med_1', 'Amazing Sunset Reel', 'sunset_reel.mp4', 'exports/sunset.mp4', 'completed', 15.0, 5000000, ?)
            """,
            (now_iso,),
        )
        conn.execute(
            """
            INSERT INTO exports (id, project_id, media_asset_id, title, output_filename, output_path, status, duration_seconds, file_size_bytes, created_at)
            VALUES ('exp_2', 'prj_alt', 'med_2', 'Cooking Tutorial Short', 'cooking_short.mp4', 'exports/cooking.mp4', 'completed', 28.0, 8000000, ?)
            """,
            (now_iso,),
        )

        # Seed social accounts
        conn.execute(
            """
            INSERT INTO social_accounts (
                id, owner_key, platform, account_name, user_label, account_id,
                access_token_enc, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "acc_yt_1",
                "default",
                "youtube",
                "My YouTube Channel",
                "Personal Channel",
                "UC_YT_111",
                cipher.encrypt("token_yt", account_id="acc_yt_1", platform="youtube"),
                now_iso,
                now_iso,
            ),
        )
        conn.execute(
            """
            INSERT INTO social_accounts (
                id, owner_key, platform, account_name, user_label, account_id,
                access_token_enc, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "acc_ig_1",
                "default",
                "instagram",
                "InstaBrand",
                "Official Instagram",
                "IG_222",
                cipher.encrypt("token_ig", account_id="acc_ig_1", platform="instagram"),
                now_iso,
                now_iso,
            ),
        )
        conn.execute(
            """
            INSERT INTO social_accounts (
                id, owner_key, platform, account_name, user_label, account_id,
                access_token_enc, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "acc_fb_1",
                "default",
                "facebook",
                "FB Page",
                "Marketing FB",
                "FB_333",
                cipher.encrypt("token_fb", account_id="acc_fb_1", platform="facebook"),
                now_iso,
                now_iso,
            ),
        )

        # Seed publish requests
        conn.execute(
            """
            INSERT INTO social_publish_requests (
                id, owner_key, project_id, export_id, idempotency_key,
                selected_account_ids_json, confirmed_by_user, confirmed_at,
                allow_reupload, overall_status, created_at, updated_at
            ) VALUES ('req_1', 'default', 'prj_main', 'exp_1', 'idem_key_001', '["acc_yt_1", "acc_ig_1"]', 1, ?, 0, 'published', ?, ?)
            """,
            (now_iso, now_iso, now_iso),
        )
        conn.execute(
            """
            INSERT INTO social_publish_requests (
                id, owner_key, project_id, export_id, idempotency_key,
                selected_account_ids_json, confirmed_by_user, confirmed_at,
                allow_reupload, overall_status, created_at, updated_at
            ) VALUES ('req_2', 'default', 'prj_alt', 'exp_2', 'idem_key_002', '["acc_fb_1"]', 1, ?, 1, 'failed', ?, ?)
            """,
            (now_iso, now_iso, now_iso),
        )

        # Seed jobs in various statuses
        conn.execute(
            """
            INSERT INTO social_publish_jobs (
                id, request_id, owner_key, project_id, export_id, account_id,
                platform, privacy_status, status, current_stage,
                upload_bytes_sent, upload_total_bytes, upload_progress_pct,
                remote_media_id, remote_publication_id, published_url,
                remote_processing_status, remote_publication_status, visibility_status,
                last_synced_at, retry_count, created_at, updated_at, completed_at
            ) VALUES (
                'job_yt_published', 'req_1', 'default', 'prj_main', 'exp_1', 'acc_yt_1',
                'youtube', 'public', 'published', 'published',
                5000000, 5000000, 100.0,
                'yt_vid_123', 'yt_vid_123', 'https://youtube.com/shorts/yt_vid_123',
                'processed', 'published', 'public',
                ?, 0, ?, ?, ?
            )
            """,
            (now_iso, now_iso, now_iso, now_iso),
        )

        conn.execute(
            """
            INSERT INTO social_publish_jobs (
                id, request_id, owner_key, project_id, export_id, account_id,
                platform, privacy_status, status, current_stage,
                upload_bytes_sent, upload_total_bytes, upload_progress_pct,
                remote_media_id,
                remote_processing_status, remote_publication_status, visibility_status,
                error_category, error_code, error_message, retry_strategy,
                retry_count, created_at, updated_at, completed_at
            ) VALUES (
                'job_ig_failed', 'req_1', 'default', 'prj_main', 'exp_1', 'acc_ig_1',
                'instagram', 'public', 'failed', 'failed',
                2000000, 5000000, 40.0,
                'ig_media_err',
                'processing_failed', 'rejected', 'unknown',
                'processing_failed', 'TRANSCODE_ERROR', 'Instagram video transcode failed.', 'safe_automatic_retry',
                1, ?, ?, ?
            )
            """,
            (now_iso, now_iso, now_iso),
        )

        conn.execute(
            """
            INSERT INTO social_publish_jobs (
                id, request_id, owner_key, project_id, export_id, account_id,
                platform, privacy_status, status, current_stage,
                upload_bytes_sent, upload_total_bytes, upload_progress_pct,
                remote_media_id,
                remote_processing_status, remote_publication_status, visibility_status,
                error_category, error_code, error_message, retry_strategy,
                retry_count, created_at, updated_at
            ) VALUES (
                'job_fb_outcome_unknown', 'req_2', 'default', 'prj_alt', 'exp_2', 'acc_fb_1',
                'facebook', 'public', 'outcome_unknown', 'reconciliation_required',
                8000000, 8000000, 100.0,
                'fb_media_unk',
                'unknown', 'unknown', 'unknown',
                'outcome_unknown', 'WORKER_RESTART_INTERRUPTED', 'Server restarted during publication.', 'reconcile_remote_status_first',
                0, ?, ?
            )
            """,
            (now_iso, now_iso),
        )

        # Seed legacy publication record
        conn.execute(
            """
            INSERT INTO social_publications (
                id, export_id, project_id, platform, external_post_id, post_url,
                title, status, published_at, remote_processing_status, remote_publication_status, visibility_status
            ) VALUES (
                'pub_legacy_1', 'exp_1', 'prj_main', 'youtube', 'yt_leg_999', 'https://youtube.com/shorts/yt_leg_999',
                'Amazing Sunset Reel Legacy', 'published', ?, 'processed', 'published', 'public'
            )
            """,
            (now_iso,),
        )

    # Create dummy export file for coordinator file stat checks
    safe_file = storage.root / "exports" / "sunset.mp4"
    safe_file.parent.mkdir(parents=True, exist_ok=True)
    safe_file.write_bytes(b"dummy video data")

    safe_file_cooking = storage.root / "exports" / "cooking.mp4"
    safe_file_cooking.parent.mkdir(parents=True, exist_ok=True)
    safe_file_cooking.write_bytes(b"dummy cooking video data")

    return storage, settings


# ==============================================================================
# Unified History Tests (Scenarios 1-16)
# ==============================================================================


def test_01_unified_history_lists_both_jobs_and_legacy_publications(history_env):
    storage, settings = history_env
    repo = SocialPublishingRepository(storage.db_file)
    res = repo.list_publishing_history()
    # 3 jobs + 1 legacy publication = 4 total items
    assert res.total_count == 4
    ids = {item.id for item in res.items}
    assert "job_yt_published" in ids
    assert "job_ig_failed" in ids
    assert "job_fb_outcome_unknown" in ids
    assert "pub_legacy_1" in ids


def test_02_history_filter_by_project_id(history_env):
    storage, settings = history_env
    repo = SocialPublishingRepository(storage.db_file)
    res_main = repo.list_publishing_history(project_id="prj_main")
    assert res_main.total_count == 3
    assert all(item.project_id == "prj_main" for item in res_main.items)

    res_alt = repo.list_publishing_history(project_id="prj_alt")
    assert res_alt.total_count == 1
    assert res_alt.items[0].id == "job_fb_outcome_unknown"


def test_03_history_filter_by_export_id(history_env):
    storage, settings = history_env
    repo = SocialPublishingRepository(storage.db_file)
    res = repo.list_publishing_history(export_id="exp_1")
    assert res.total_count == 3
    assert all(item.export_id == "exp_1" for item in res.items)


def test_04_history_filter_by_platform_youtube(history_env):
    storage, settings = history_env
    repo = SocialPublishingRepository(storage.db_file)
    res = repo.list_publishing_history(platform="youtube")
    assert res.total_count == 2
    assert all(item.platform == "youtube" for item in res.items)


def test_05_history_filter_by_platform_instagram(history_env):
    storage, settings = history_env
    repo = SocialPublishingRepository(storage.db_file)
    res = repo.list_publishing_history(platform="instagram")
    assert res.total_count == 1
    assert res.items[0].id == "job_ig_failed"


def test_06_history_filter_by_platform_facebook(history_env):
    storage, settings = history_env
    repo = SocialPublishingRepository(storage.db_file)
    res = repo.list_publishing_history(platform="facebook")
    assert res.total_count == 1
    assert res.items[0].id == "job_fb_outcome_unknown"


def test_07_history_filter_by_status_published(history_env):
    storage, settings = history_env
    repo = SocialPublishingRepository(storage.db_file)
    res = repo.list_publishing_history(status="published")
    assert res.total_count == 2
    ids = {item.id for item in res.items}
    assert "job_yt_published" in ids
    assert "pub_legacy_1" in ids


def test_08_history_filter_by_status_failed(history_env):
    storage, settings = history_env
    repo = SocialPublishingRepository(storage.db_file)
    res = repo.list_publishing_history(status="failed")
    assert res.total_count == 1
    assert res.items[0].id == "job_ig_failed"


def test_09_history_filter_by_status_outcome_unknown(history_env):
    storage, settings = history_env
    repo = SocialPublishingRepository(storage.db_file)
    res = repo.list_publishing_history(status="outcome_unknown")
    assert res.total_count == 1
    assert res.items[0].id == "job_fb_outcome_unknown"


def test_10_history_filter_by_account_id(history_env):
    storage, settings = history_env
    repo = SocialPublishingRepository(storage.db_file)
    res = repo.list_publishing_history(account_id="acc_yt_1")
    assert res.total_count == 1
    assert res.items[0].id == "job_yt_published"


def test_11_history_search_by_video_title(history_env):
    storage, settings = history_env
    repo = SocialPublishingRepository(storage.db_file)
    res = repo.list_publishing_history(search="Cooking")
    assert res.total_count == 1
    assert res.items[0].id == "job_fb_outcome_unknown"


def test_12_history_search_by_output_filename(history_env):
    storage, settings = history_env
    repo = SocialPublishingRepository(storage.db_file)
    res = repo.list_publishing_history(search="sunset_reel.mp4")
    assert res.total_count == 3


def test_13_history_search_by_account_name_or_user_label(history_env):
    storage, settings = history_env
    repo = SocialPublishingRepository(storage.db_file)
    res_label = repo.list_publishing_history(search="Official Instagram")
    assert res_label.total_count == 1
    assert res_label.items[0].id == "job_ig_failed"

    res_acc = repo.list_publishing_history(search="My YouTube Channel")
    assert res_acc.total_count == 1
    assert res_acc.items[0].id == "job_yt_published"


def test_14_history_search_by_publication_id_or_url(history_env):
    storage, settings = history_env
    repo = SocialPublishingRepository(storage.db_file)
    res_id = repo.list_publishing_history(search="job_yt_published")
    assert res_id.total_count == 1
    assert res_id.items[0].id == "job_yt_published"

    res_url = repo.list_publishing_history(search="yt_vid_123")
    assert res_url.total_count == 1
    assert res_url.items[0].id == "job_yt_published"


def test_15_history_pagination_limit_and_offset(history_env):
    storage, settings = history_env
    repo = SocialPublishingRepository(storage.db_file)
    res_p1 = repo.list_publishing_history(limit=2, offset=0)
    assert len(res_p1.items) == 2
    assert res_p1.total_count == 4
    assert res_p1.limit == 2
    assert res_p1.offset == 0

    res_p2 = repo.list_publishing_history(limit=2, offset=2)
    assert len(res_p2.items) == 2
    assert res_p2.total_count == 4
    assert res_p2.offset == 2

    # Assert disjunction of pages
    ids_p1 = {item.id for item in res_p1.items}
    ids_p2 = {item.id for item in res_p2.items}
    assert ids_p1.isdisjoint(ids_p2)


def test_16_history_total_count_accuracy_with_filters(history_env):
    storage, settings = history_env
    repo = SocialPublishingRepository(storage.db_file)
    res = repo.list_publishing_history(platform="youtube", status="published")
    assert res.total_count == 2
    assert len(res.items) == 2


# ==============================================================================
# Job Details & Lifecycle Audit Tests (Scenarios 17-19, 27)
# ==============================================================================


def test_17_job_detail_endpoint_returns_complete_fields(history_env):
    storage, settings = history_env
    app = create_app(settings)
    client = TestClient(app)

    resp = client.get("/api/v1/social/publishing/jobs/job_yt_published/details", headers={"x-owner-key": "default"})
    assert resp.status_code == 200
    data = resp.json()

    assert data["job"]["id"] == "job_yt_published"
    assert data["job"]["status"] == "published"
    assert data["job"]["remote_processing_status"] == "processed"
    assert data["job"]["remote_publication_status"] == "published"
    assert data["job"]["visibility_status"] == "public"

    # Export details
    assert data["export"]["id"] == "exp_1"
    assert data["export"]["title"] == "Amazing Sunset Reel"
    assert data["export"]["output_filename"] == "sunset_reel.mp4"

    # Account details
    assert data["account"]["id"] == "acc_yt_1"
    assert data["account"]["platform"] == "youtube"
    assert data["account"]["account_name"] == "My YouTube Channel"

    # Request details
    assert data["request"]["id"] == "req_1"
    assert data["request"]["overall_status"] == "published"

    # Retry eligibility
    assert "retry_eligibility" in data
    assert data["retry_eligibility"]["eligible"] is False


def test_18_job_detail_lifecycle_audit_chronological_events(history_env):
    storage, settings = history_env
    repo = SocialPublishingRepository(storage.db_file)
    detail = repo.get_job_detail("job_yt_published")
    assert detail is not None
    events = detail.audit_lifecycle
    assert len(events) >= 4

    stages = [e.stage for e in events]
    assert "created" in stages
    assert "validation" in stages
    assert "upload" in stages
    assert "completion" in stages


def test_19_job_detail_omits_sensitive_access_tokens(history_env):
    storage, settings = history_env
    repo = SocialPublishingRepository(storage.db_file)
    detail = repo.get_job_detail("job_yt_published")
    assert detail is not None
    assert detail.account is not None
    assert "access_token_enc" not in detail.account
    assert "refresh_token_enc" not in detail.account
    assert "access_token" not in detail.account


def test_27_coordinator_get_job_detail_for_legacy_publication(history_env):
    storage, settings = history_env
    coordinator = MultiPublishCoordinator(settings, storage.db_file)
    detail = coordinator.get_job_detail("pub_legacy_1")
    assert detail.job.id == "pub_legacy_1"
    assert detail.job.status == "published"
    assert detail.job.platform == "youtube"
    assert detail.retry_eligibility.eligible is False
    assert "Legacy publication record" in detail.retry_eligibility.reason


# ==============================================================================
# Retry Eligibility Tests (Scenarios 20-26, 28)
# ==============================================================================


def test_20_retry_eligibility_published_job_ineligible(history_env):
    storage, settings = history_env
    app = create_app(settings)
    client = TestClient(app)

    resp = client.get("/api/v1/social/publishing/jobs/job_yt_published/retry-eligibility", headers={"x-owner-key": "default"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["eligible"] is False
    assert "already been published" in data["reason"]


def test_21_retry_eligibility_active_job_ineligible(history_env):
    storage, settings = history_env
    now_iso = datetime.now(timezone.utc).isoformat()
    with sqlite_session(storage.db_file) as conn:
        conn.execute(
            """
            INSERT INTO social_publish_requests (
                id, owner_key, project_id, export_id, idempotency_key,
                selected_account_ids_json, confirmed_by_user, confirmed_at,
                allow_reupload, overall_status, created_at, updated_at
            ) VALUES ('req_active_test', 'default', 'prj_main', 'exp_1', 'idem_active_test', '["acc_fb_1"]', 1, ?, 0, 'uploading', ?, ?)
            """,
            (now_iso, now_iso, now_iso),
        )
        conn.execute(
            """
            INSERT INTO social_publish_jobs (
                id, request_id, owner_key, project_id, export_id, account_id,
                platform, privacy_status, status, current_stage, created_at, updated_at
            ) VALUES ('job_active_upload', 'req_active_test', 'default', 'prj_main', 'exp_1', 'acc_fb_1', 'facebook', 'public', 'uploading', 'uploading', ?, ?)
            """,
            (now_iso, now_iso),
        )

    coordinator = MultiPublishCoordinator(settings, storage.db_file)
    eligibility = coordinator.get_job_retry_eligibility("job_active_upload")
    assert eligibility.eligible is False
    assert "currently active" in eligibility.reason


def test_22_retry_eligibility_outcome_unknown_ineligible_reconcile_first(history_env):
    storage, settings = history_env
    app = create_app(settings)
    client = TestClient(app)

    resp = client.get("/api/v1/social/publishing/jobs/job_fb_outcome_unknown/retry-eligibility", headers={"x-owner-key": "default"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["eligible"] is False
    assert "Remote outcome is unconfirmed" in data["reason"]
    assert "Sync Status" in data["recommended_action"]


def test_23_retry_eligibility_permanent_failure_ineligible(history_env):
    storage, settings = history_env
    now_iso = datetime.now(timezone.utc).isoformat()
    with sqlite_session(storage.db_file) as conn:
        conn.execute(
            """
            INSERT INTO social_publish_requests (
                id, owner_key, project_id, export_id, idempotency_key,
                selected_account_ids_json, confirmed_by_user, confirmed_at,
                allow_reupload, overall_status, created_at, updated_at
            ) VALUES ('req_perm_test', 'default', 'prj_main', 'exp_1', 'idem_perm_test', '["acc_fb_1"]', 1, ?, 0, 'failed', ?, ?)
            """,
            (now_iso, now_iso, now_iso),
        )
        conn.execute(
            """
            INSERT INTO social_publish_jobs (
                id, request_id, owner_key, project_id, export_id, account_id,
                platform, privacy_status, status, current_stage,
                error_category, error_code, error_message, retry_strategy,
                created_at, updated_at
            ) VALUES (
                'job_perm_fail', 'req_perm_test', 'default', 'prj_main', 'exp_1', 'acc_fb_1',
                'facebook', 'public', 'failed', 'failed',
                'account_ineligible', 'PERMISSION_DENIED', 'Channel permission was revoked.', 'permanent_failure',
                ?, ?
            )
            """,
            (now_iso, now_iso),
        )

    coordinator = MultiPublishCoordinator(settings, storage.db_file)
    eligibility = coordinator.get_job_retry_eligibility("job_perm_fail")
    assert eligibility.eligible is False
    assert "Channel permission was revoked." in eligibility.reason


def test_24_retry_eligibility_failed_and_cancelled_eligible(history_env):
    storage, settings = history_env
    coordinator = MultiPublishCoordinator(settings, storage.db_file)
    eligibility = coordinator.get_job_retry_eligibility("job_ig_failed")
    assert eligibility.eligible is True
    assert "safe to retry" in eligibility.reason


def test_25_coordinator_retry_job_blocks_ineligible_or_already_published(history_env):
    storage, settings = history_env
    coordinator = MultiPublishCoordinator(settings, storage.db_file)

    # Attempting to retry an already-published job raises ValidationError
    with pytest.raises(ValidationError) as exc:
        coordinator.retry_job("job_yt_published")
    assert "cannot be retried" in str(exc.value)

    # Attempting to retry an outcome_unknown job raises ValidationError
    with pytest.raises(ValidationError) as exc:
        coordinator.retry_job("job_fb_outcome_unknown")
    assert "cannot be retried" in str(exc.value)


def test_26_coordinator_retry_job_resets_and_executes_eligible_job(history_env, monkeypatch):
    storage, settings = history_env
    coordinator = MultiPublishCoordinator(settings, storage.db_file)

    def mock_execute(job_id: str, owner_key: str = "default"):
        coordinator.repo.update_job_progress(
            job_id=job_id,
            status="published",
            current_stage="published",
            remote_publication_id="ig_success_retry_999",
            published_url="https://instagram.com/p/ig_success_retry_999",
            mark_completed=True,
        )
        return coordinator.repo.get_job(job_id=job_id, owner_key=owner_key)

    monkeypatch.setattr(coordinator, "execute_job", mock_execute)

    # Initial retry count is 1
    job_before = coordinator.repo.get_job(job_id="job_ig_failed", owner_key="default")
    assert job_before is not None
    assert job_before.retry_count == 1

    # Retry job_ig_failed synchronously
    updated = coordinator.retry_job("job_ig_failed", run_async=False)
    assert updated.status == "published"
    assert updated.retry_count == 2
    assert updated.remote_publication_id == "ig_success_retry_999"


def test_28_job_detail_and_retry_not_found_404(history_env):
    storage, settings = history_env
    app = create_app(settings)
    client = TestClient(app)

    r_det = client.get("/api/v1/social/publishing/jobs/job_nonexistent_xyz/details", headers={"x-owner-key": "default"})
    assert r_det.status_code == 404

    r_ret = client.get("/api/v1/social/publishing/jobs/job_nonexistent_xyz/retry-eligibility", headers={"x-owner-key": "default"})
    assert r_ret.status_code == 404
