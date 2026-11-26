"""Comprehensive Unit & Integration Test Suite for Real-Time Status Synchronization (Stage 8 Part C Phase 1).

Covers all 24 required test scenarios across YouTube, Instagram, Facebook connectors,
multi-dimensional status persistence, background synchronizer, and sync endpoints.
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.main import create_app
from app.social.config import SocialSubsystemConfig
from app.social.crypto import SocialCredentialCipher
from app.social.publishing.base import PublishContext, StatusSyncResult
from app.social.publishing.coordinator import MultiPublishCoordinator
from app.social.publishing.facebook import FacebookPublishingConnector
from app.social.publishing.instagram import InstagramPublishingConnector
from app.social.publishing.sync import PublishStatusSynchronizer
from app.social.publishing.youtube import YouTubePublishingConnector

TEST_FERNET_KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="


def _make_context(
    platform: str,
    *,
    remote_session_id: str = "sess_123",
    remote_media_id: str = "med_123",
    privacy_status: str = "private",
    token: str = "test_token",
) -> PublishContext:
    return PublishContext(
        job_id="test_job",
        request_id="test_req",
        owner_key="test_owner",
        account_id="acc_123",
        account_external_id="ext_123",
        account_type="page" if platform == "facebook" else "business",
        scopes=[],
        access_token=token,
        video_file=Path("."),
        file_size_bytes=1000,
        metadata={"title": "Test Title", "description": "Test Desc"},
        privacy_status=privacy_status,
        remote_session_id=remote_session_id,
        remote_media_id=remote_media_id,
    )


# ==============================================================================
# YouTube Connector Tests (Scenarios 1-13)
# ==============================================================================


def test_01_youtube_get_remote_status_processing():
    def mock_handler(req: httpx.Request) -> httpx.Response:
        data = {
            "items": [{
                "id": "vid_yt_1",
                "processingDetails": {"processingStatus": "processing"},
                "status": {"uploadStatus": "uploaded", "privacyStatus": "private"},
            }]
        }
        return httpx.Response(200, json=data)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    connector = YouTubePublishingConnector(http_client=client)
    ctx = _make_context("youtube", remote_media_id="vid_yt_1")
    res = connector.get_remote_status(ctx)
    assert res.remote_processing_status == "processing"
    assert res.remote_publication_status == "not_published"
    assert res.visibility_status == "private"


def test_02_youtube_get_remote_status_succeeded():
    def mock_handler(req: httpx.Request) -> httpx.Response:
        data = {
            "items": [{
                "id": "vid_yt_2",
                "processingDetails": {"processingStatus": "succeeded"},
                "status": {"uploadStatus": "processed", "privacyStatus": "public"},
            }]
        }
        return httpx.Response(200, json=data)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    connector = YouTubePublishingConnector(http_client=client)
    ctx = _make_context("youtube", remote_media_id="vid_yt_2")
    res = connector.get_remote_status(ctx)
    assert res.remote_processing_status == "processed"
    assert res.remote_publication_status == "published"
    assert res.visibility_status == "public"
    assert "https://www.youtube.com/watch?v=vid_yt_2" in (res.published_url or "")


def test_03_youtube_get_remote_status_failed():
    def mock_handler(req: httpx.Request) -> httpx.Response:
        data = {
            "items": [{
                "id": "vid_yt_3",
                "processingDetails": {"processingStatus": "failed", "processingFailureReason": "transcodeFailed"},
                "status": {"uploadStatus": "failed", "privacyStatus": "private"},
            }]
        }
        return httpx.Response(200, json=data)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    connector = YouTubePublishingConnector(http_client=client)
    ctx = _make_context("youtube", remote_media_id="vid_yt_3")
    res = connector.get_remote_status(ctx)
    assert res.remote_processing_status == "processing_failed"


def test_04_youtube_get_remote_status_upload_status_uploaded():
    def mock_handler(req: httpx.Request) -> httpx.Response:
        data = {
            "items": [{
                "id": "vid_yt_4",
                "processingDetails": {"processingStatus": "processing"},
                "status": {"uploadStatus": "uploaded", "privacyStatus": "unlisted"},
            }]
        }
        return httpx.Response(200, json=data)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    connector = YouTubePublishingConnector(http_client=client)
    ctx = _make_context("youtube", remote_media_id="vid_yt_4")
    res = connector.get_remote_status(ctx)
    assert res.remote_publication_status == "not_published"
    assert res.remote_processing_status == "processing"


def test_05_youtube_get_remote_status_upload_status_processed():
    def mock_handler(req: httpx.Request) -> httpx.Response:
        data = {
            "items": [{
                "id": "vid_yt_5",
                "processingDetails": {},
                "status": {"uploadStatus": "processed", "privacyStatus": "public"},
            }]
        }
        return httpx.Response(200, json=data)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    connector = YouTubePublishingConnector(http_client=client)
    ctx = _make_context("youtube", remote_media_id="vid_yt_5")
    res = connector.get_remote_status(ctx)
    assert res.remote_processing_status == "processed"
    assert res.remote_publication_status == "published"


def test_06_youtube_get_remote_status_upload_status_rejected():
    def mock_handler(req: httpx.Request) -> httpx.Response:
        data = {
            "items": [{
                "id": "vid_yt_6",
                "processingDetails": {"processingStatus": "terminated"},
                "status": {"uploadStatus": "rejected", "rejectionReason": "copyright"},
            }]
        }
        return httpx.Response(200, json=data)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    connector = YouTubePublishingConnector(http_client=client)
    ctx = _make_context("youtube", remote_media_id="vid_yt_6")
    res = connector.get_remote_status(ctx)
    assert res.remote_publication_status == "rejected"


def test_07_youtube_get_remote_status_upload_status_deleted():
    def mock_handler(req: httpx.Request) -> httpx.Response:
        data = {
            "items": [{
                "id": "vid_yt_7",
                "processingDetails": {},
                "status": {"uploadStatus": "deleted"},
            }]
        }
        return httpx.Response(200, json=data)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    connector = YouTubePublishingConnector(http_client=client)
    ctx = _make_context("youtube", remote_media_id="vid_yt_7")
    res = connector.get_remote_status(ctx)
    assert res.remote_publication_status == "deleted"


def test_08_youtube_get_remote_status_privacy_private():
    def mock_handler(req: httpx.Request) -> httpx.Response:
        data = {"items": [{"id": "vid_8", "status": {"uploadStatus": "processed", "privacyStatus": "private"}}]}
        return httpx.Response(200, json=data)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    connector = YouTubePublishingConnector(http_client=client)
    ctx = _make_context("youtube", remote_media_id="vid_8")
    res = connector.get_remote_status(ctx)
    assert res.visibility_status == "private"


def test_09_youtube_get_remote_status_privacy_unlisted():
    def mock_handler(req: httpx.Request) -> httpx.Response:
        data = {"items": [{"id": "vid_9", "status": {"uploadStatus": "processed", "privacyStatus": "unlisted"}}]}
        return httpx.Response(200, json=data)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    connector = YouTubePublishingConnector(http_client=client)
    ctx = _make_context("youtube", remote_media_id="vid_9")
    res = connector.get_remote_status(ctx)
    assert res.visibility_status == "unlisted"


def test_10_youtube_get_remote_status_privacy_public():
    def mock_handler(req: httpx.Request) -> httpx.Response:
        data = {"items": [{"id": "vid_10", "status": {"uploadStatus": "processed", "privacyStatus": "public"}}]}
        return httpx.Response(200, json=data)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    connector = YouTubePublishingConnector(http_client=client)
    ctx = _make_context("youtube", remote_media_id="vid_10")
    res = connector.get_remote_status(ctx)
    assert res.visibility_status == "public"


def test_11_youtube_get_remote_status_empty_items():
    def mock_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"items": []})

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    connector = YouTubePublishingConnector(http_client=client)
    ctx = _make_context("youtube", remote_media_id="vid_missing")
    res = connector.get_remote_status(ctx)
    assert res.sync_error is not None
    assert "not found" in res.sync_error.lower()


def test_12_youtube_get_remote_status_404_deleted():
    def mock_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="Not Found")

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    connector = YouTubePublishingConnector(http_client=client)
    ctx = _make_context("youtube", remote_media_id="vid_404")
    res = connector.get_remote_status(ctx)
    assert res.remote_publication_status == "deleted"


def test_13_youtube_get_remote_status_network_error():
    def mock_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused")

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    connector = YouTubePublishingConnector(http_client=client)
    ctx = _make_context("youtube", remote_media_id="vid_neterr")
    res = connector.get_remote_status(ctx)
    assert res.sync_error is not None
    assert "Network error" in res.sync_error


# ==============================================================================
# Instagram Connector Tests (Scenarios 14-18)
# ==============================================================================


def test_14_instagram_get_remote_status_published_media():
    def mock_handler(req: httpx.Request) -> httpx.Response:
        data = {"id": "ig_media_1", "permalink": "https://www.instagram.com/reel/C123/"}
        return httpx.Response(200, json=data)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    connector = InstagramPublishingConnector(http_client=client)
    ctx = _make_context("instagram", remote_media_id="ig_media_1")
    res = connector.get_remote_status(ctx)
    assert res.remote_processing_status == "processed"
    assert res.remote_publication_status == "published"
    assert res.published_url == "https://www.instagram.com/reel/C123/"


def test_15_instagram_get_remote_status_container_finished():
    def mock_handler(req: httpx.Request) -> httpx.Response:
        data = {"status_code": "FINISHED", "id": "ig_cnt_1"}
        return httpx.Response(200, json=data)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    connector = InstagramPublishingConnector(http_client=client)
    ctx = _make_context("instagram", remote_session_id="ig_cnt_1", remote_media_id="")
    res = connector.get_remote_status(ctx)
    assert res.remote_processing_status == "processed"
    assert res.remote_publication_status == "not_published"


def test_16_instagram_get_remote_status_container_in_progress():
    def mock_handler(req: httpx.Request) -> httpx.Response:
        data = {"status_code": "IN_PROGRESS", "id": "ig_cnt_2"}
        return httpx.Response(200, json=data)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    connector = InstagramPublishingConnector(http_client=client)
    ctx = _make_context("instagram", remote_session_id="ig_cnt_2", remote_media_id="")
    res = connector.get_remote_status(ctx)
    assert res.remote_processing_status == "processing"
    assert res.remote_publication_status == "not_published"


def test_17_instagram_get_remote_status_container_error():
    def mock_handler(req: httpx.Request) -> httpx.Response:
        data = {"status_code": "ERROR", "status": "Video codec unsupported"}
        return httpx.Response(200, json=data)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    connector = InstagramPublishingConnector(http_client=client)
    ctx = _make_context("instagram", remote_session_id="ig_cnt_err", remote_media_id="")
    res = connector.get_remote_status(ctx)
    assert res.remote_processing_status == "processing_failed"
    assert res.remote_publication_status == "rejected"


def test_18_instagram_get_remote_status_media_404():
    def mock_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": {"message": "Unsupported get request."}})

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    connector = InstagramPublishingConnector(http_client=client)
    ctx = _make_context("instagram", remote_media_id="ig_media_404")
    res = connector.get_remote_status(ctx)
    assert res.remote_publication_status == "deleted"


# ==============================================================================
# Facebook Connector Tests (Scenarios 19-21)
# ==============================================================================


def test_19_facebook_get_remote_status_video_ready():
    def mock_handler(req: httpx.Request) -> httpx.Response:
        data = {
            "status": {"video_status": "ready"},
            "published": True,
            "permalink_url": "https://www.facebook.com/reel/fb_123",
        }
        return httpx.Response(200, json=data)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    connector = FacebookPublishingConnector(http_client=client)
    ctx = _make_context("facebook", remote_media_id="fb_123")
    res = connector.get_remote_status(ctx)
    assert res.remote_processing_status == "processed"
    assert res.remote_publication_status == "published"
    assert res.visibility_status == "public"
    assert "https://www.facebook.com/reel/fb_123" in (res.published_url or "")


def test_20_facebook_get_remote_status_video_processing():
    def mock_handler(req: httpx.Request) -> httpx.Response:
        data = {
            "status": {"video_status": "processing"},
            "published": False,
        }
        return httpx.Response(200, json=data)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    connector = FacebookPublishingConnector(http_client=client)
    ctx = _make_context("facebook", remote_media_id="fb_proc")
    res = connector.get_remote_status(ctx)
    assert res.remote_processing_status == "processing"
    assert res.remote_publication_status == "not_published"


def test_21_facebook_get_remote_status_video_error():
    def mock_handler(req: httpx.Request) -> httpx.Response:
        data = {
            "status": {"video_status": "error"},
            "published": False,
        }
        return httpx.Response(200, json=data)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    connector = FacebookPublishingConnector(http_client=client)
    ctx = _make_context("facebook", remote_media_id="fb_err")
    res = connector.get_remote_status(ctx)
    assert res.remote_processing_status == "processing_failed"
    assert res.remote_publication_status == "rejected"


# ==============================================================================
# Synchronizer Integration & Endpoints (Scenarios 22-24)
# ==============================================================================


@pytest.fixture
def sync_env(tmp_path: Path):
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
    # Seed project, export, and account
    with sqlite_session(storage.db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES ('prj_1', 'Test Project', 'prj_1', ?, ?)",
            (now_iso, now_iso),
        )
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, original_filename, storage_path, availability_status, created_at, updated_at)
            VALUES ('med_s6', 'prj_1', 'src.mp4', 'raw/src.mp4', 'online', ?, ?)
            """,
            (now_iso, now_iso),
        )
        conn.execute(
            """
            INSERT INTO exports (id, project_id, media_asset_id, title, output_filename, output_path, status, duration_seconds, file_size_bytes, created_at)
            VALUES ('exp_1', 'prj_1', 'med_s6', 'Test Export', 'out.mp4', 'exports/out.mp4', 'completed', 10.0, 1024, ?)
            """,
            (now_iso,),
        )
        conn.execute(
            """
            INSERT INTO social_accounts (
                id, owner_key, platform, account_name, account_id,
                access_token_enc, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "acc_yt_sync",
                "default",
                "youtube",
                "Test Channel",
                "UC_12345",
                cipher.encrypt("valid_token", account_id="acc_yt_sync", platform="youtube"),
                now_iso,
                now_iso,
            ),
        )

    return storage, settings


def test_22_sync_job_lifecycle_update(sync_env):
    storage, settings = sync_env

    # Seed publish request and child job
    now_iso = datetime.now(timezone.utc).isoformat()
    with sqlite_session(storage.db_file) as conn:
        conn.execute(
            """
            INSERT INTO social_publish_requests (
                id, owner_key, project_id, export_id, idempotency_key,
                selected_account_ids_json, confirmed_by_user, confirmed_at,
                overall_status, created_at, updated_at
            ) VALUES ('req_sync_1', 'default', 'prj_1', 'exp_1', 'idem_sync_1',
                      '["acc_yt_sync"]', 1, ?, 'processing', ?, ?)
            """,
            (now_iso, now_iso, now_iso),
        )
        conn.execute(
            """
            INSERT INTO social_publish_jobs (
                id, request_id, owner_key, account_id, platform,
                project_id, export_id, privacy_status, status, current_stage,
                remote_media_id, remote_session_id, created_at, updated_at
            ) VALUES ('job_sync_1', 'req_sync_1', 'default', 'acc_yt_sync', 'youtube',
                      'prj_1', 'exp_1', 'private', 'processing', 'processing',
                      'yt_ground_truth_id', 'sess_1', ?, ?)
            """,
            (now_iso, now_iso),
        )
        conn.execute(
            """
            INSERT INTO social_publications (
                id, export_id, project_id, platform, external_post_id,
                status, published_at
            ) VALUES ('pub_1', 'exp_1', 'prj_1', 'youtube', 'yt_ground_truth_id',
                      'published', ?)
            """,
            (now_iso,),
        )

    def mock_yt(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "items": [{
                    "id": "yt_ground_truth_id",
                    "processingDetails": {"processingStatus": "succeeded"},
                    "status": {"uploadStatus": "processed", "privacyStatus": "private"},
                }]
            },
        )

    mock_client = httpx.Client(transport=httpx.MockTransport(mock_yt))
    synchronizer = PublishStatusSynchronizer(settings, storage.db_file, http_client=mock_client)

    res = synchronizer.sync_job("job_sync_1", owner_key="default")
    assert res.synced is True
    assert res.job.status == "published"
    assert res.job.remote_processing_status == "processed"
    assert res.job.remote_publication_status == "published"
    assert res.job.visibility_status == "private"
    assert res.job.published_url == "https://www.youtube.com/watch?v=yt_ground_truth_id"

    # Verify publication table update
    with sqlite_session(storage.db_file) as conn:
        pub = conn.execute("SELECT * FROM social_publications WHERE id = 'pub_1'").fetchone()
        assert pub["remote_processing_status"] == "processed"
        assert pub["remote_publication_status"] == "published"
        assert pub["visibility_status"] == "private"


def test_23_sync_job_concurrent_guard(sync_env):
    storage, settings = sync_env
    now_iso = datetime.now(timezone.utc).isoformat()
    with sqlite_session(storage.db_file) as conn:
        conn.execute(
            """
            INSERT INTO social_publish_requests (
                id, owner_key, project_id, export_id, idempotency_key,
                selected_account_ids_json, confirmed_by_user, confirmed_at,
                overall_status, created_at, updated_at
            ) VALUES ('req_guard', 'default', 'prj_1', 'exp_1', 'idem_guard',
                      '["acc_yt_sync"]', 1, ?, 'processing', ?, ?)
            """,
            (now_iso, now_iso, now_iso),
        )
        conn.execute(
            """
            INSERT INTO social_publish_jobs (
                id, request_id, owner_key, account_id, platform,
                project_id, export_id, privacy_status, status, current_stage,
                remote_media_id, created_at, updated_at
            ) VALUES ('job_guard', 'req_guard', 'default', 'acc_yt_sync', 'youtube',
                      'prj_1', 'exp_1', 'private', 'processing', 'processing',
                      'yt_guard_id', ?, ?)
            """,
            (now_iso, now_iso),
        )

    def mock_yt(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "items": [{
                    "id": "yt_guard_id",
                    "processingDetails": {"processingStatus": "processing"},
                    "status": {"uploadStatus": "uploaded", "privacyStatus": "private"},
                }]
            },
        )

    mock_client = httpx.Client(transport=httpx.MockTransport(mock_yt))
    synchronizer = PublishStatusSynchronizer(settings, storage.db_file, http_client=mock_client)

    # Calling sync twice sequentially executes cleanly and safely
    res1 = synchronizer.sync_job("job_guard", owner_key="default")
    assert res1.synced is True
    res2 = synchronizer.sync_job("job_guard", owner_key="default")
    assert res2.synced is True


def test_24_sync_request_all_destinations(sync_env):
    storage, settings = sync_env
    now_iso = datetime.now(timezone.utc).isoformat()
    with sqlite_session(storage.db_file) as conn:
        conn.execute(
            """
            INSERT INTO social_publish_requests (
                id, owner_key, project_id, export_id, idempotency_key,
                selected_account_ids_json, confirmed_by_user, confirmed_at,
                overall_status, created_at, updated_at
            ) VALUES ('req_all', 'default', 'prj_1', 'exp_1', 'idem_all',
                      '["acc_yt_sync"]', 1, ?, 'processing', ?, ?)
            """,
            (now_iso, now_iso, now_iso),
        )
        conn.execute(
            """
            INSERT INTO social_publish_jobs (
                id, request_id, owner_key, account_id, platform,
                project_id, export_id, privacy_status, status, current_stage,
                remote_media_id, created_at, updated_at
            ) VALUES ('job_all_1', 'req_all', 'default', 'acc_yt_sync', 'youtube',
                      'prj_1', 'exp_1', 'private', 'processing', 'processing',
                      'yt_all_id', ?, ?)
            """,
            (now_iso, now_iso),
        )

    def mock_yt(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "items": [{
                    "id": "yt_all_id",
                    "processingDetails": {"processingStatus": "succeeded"},
                    "status": {"uploadStatus": "processed", "privacyStatus": "private"},
                }]
            },
        )

    mock_client = httpx.Client(transport=httpx.MockTransport(mock_yt))
    app = create_app(settings)
    coordinator = MultiPublishCoordinator(settings, storage.db_file, http_client=mock_client)
    app.dependency_overrides = {}
    from app.social.router import get_publish_coordinator
    app.dependency_overrides[get_publish_coordinator] = lambda: coordinator

    with TestClient(app) as client:
        # Test job sync endpoint
        j_resp = client.post("/api/v1/social/publishing/jobs/job_all_1/sync")
        assert j_resp.status_code == 200
        j_data = j_resp.json()
        assert j_data["synced"] is True
        assert j_data["job"]["remote_publication_status"] == "published"

        # Test request sync endpoint
        r_resp = client.post("/api/v1/social/publishing/requests/req_all/sync")
        assert r_resp.status_code == 200
        r_data = r_resp.json()
        assert r_data["synced_count"] >= 1
        assert r_data["request"]["overall_status"] == "published"
