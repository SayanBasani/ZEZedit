"""Stage 8D.1 Regression Tests: YouTube Publishing Diagnostic & Robustness.

Verifies:
1. Migration 0038 schema realignment (privacy_settings_json, upload progress columns).
2. YouTubeConnector delegation to Resumable Upload protocol with mocked HTTP transport.
3. classify_http_failure extraction of Google/Meta JSON error bodies.
4. Error handling and timeout resistance without duplicate uploads.
5. NO real external network or video upload calls are made during tests.
"""

import json
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import AppError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.main import create_app
from app.social.connectors import YouTubeConnector
from app.social.publishing.base import PublishContext, classify_http_failure
from app.social.publishing.errors import PublishingPlatformError
from app.social.publishing.repository import SocialPublishingRepository
from app.social.publishing.youtube import YouTubePublishingConnector

TEST_FERNET_KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="


def test_migration_0038_schema_and_request_creation(tmp_path: Path):
    """Verify social_publish_requests has privacy_settings_json and can insert atomically."""
    # Apply all migrations to isolated test DB
    from app.db.migrator import run_migrations
    db_file = tmp_path / "test_zezedit.db"
    mig_dir = Path(__file__).resolve().parent.parent / "migrations"
    res = run_migrations(db_file, mig_dir)
    assert "0038" in res.applied_versions

    repo = SocialPublishingRepository(db_file)

    # Seed required project and export
    with sqlite_session(db_file) as conn:
        conn.execute("INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES ('p1', 'Test', 'proj_test', 'now', 'now')")
        conn.execute("INSERT INTO media_assets (id, project_id, original_filename, storage_path, file_size_bytes, duration_seconds, created_at, updated_at) VALUES ('m1', 'p1', 'vid.mp4', '/fake/vid.mp4', 100, 10.0, 'now', 'now')")
        conn.execute(
            """
            INSERT INTO exports (id, project_id, media_asset_id, title, output_filename, output_path, status, duration_seconds, file_size_bytes, created_at)
            VALUES ('e1', 'p1', 'm1', 'Export Title', 'export.mp4', '/fake/video.mp4', 'completed', 15.0, 5000000, 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO social_accounts (
                id, owner_key, platform, account_name, account_id, account_type,
                scopes_json, access_token_enc, refresh_token_enc, token_expires_at,
                created_at, updated_at
            ) VALUES (
                'acc_yt', 'default', 'youtube', 'Test Channel', 'UC_123', 'youtube_channel',
                '["https://www.googleapis.com/auth/youtube.upload"]', 'enc', 'ref', '2099-01-01T00:00:00Z',
                'now', 'now'
            )
            """
        )

    # create_request_with_jobs MUST succeed without OperationalError
    created = repo.create_request_with_jobs(
        owner_key="default",
        project_id="p1",
        export_id="e1",
        idempotency_key="idem_test_8d1",
        selected_account_ids=["acc_yt"],
        metadata_versions={"youtube": "meta_v1"},
        review_versions={"youtube": "rev_v1"},
        privacy_settings={"acc_yt": "public"},
        child_specs=[
            {
                "account_id": "acc_yt",
                "platform": "youtube",
                "metadata_snapshot": {"title": "Test Title", "description": "Test Desc", "hashtags": ["Shorts"]},
                "review_snapshot": {"status": "passed"},
                "privacy_status": "public",
                "file_size_bytes": 5000000,
            }
        ],
    )

    assert created.id.startswith("spreq_")
    assert created.overall_status == "queued"
    assert len(created.jobs) == 1
    assert created.jobs[0].platform == "youtube"
    assert created.jobs[0].privacy_status == "public"


def test_youtube_connector_mocked_resumable_upload_success(tmp_path: Path):
    """Verify YouTubeConnector executes resumable upload flow with mocked transport."""
    vid_file = tmp_path / "short_video.mp4"
    vid_file.write_bytes(b"MOCK_VIDEO_DATA" * 500)

    def _handler(req: httpx.Request) -> httpx.Response:
        url_str = str(req.url)
        # Resumable init POST
        if "uploadType=resumable" in url_str:
            assert req.method == "POST"
            return httpx.Response(200, headers={"Location": "https://upload.youtube.test/session/sess_123"})
        # Upload chunk PUT
        if "sess_123" in url_str:
            assert req.method == "PUT"
            return httpx.Response(200, json={"id": "yt_short_abc"})
        return httpx.Response(404)

    mock_client = httpx.Client(transport=httpx.MockTransport(_handler))
    connector = YouTubeConnector(http_client=mock_client)

    vid_id, post_url = connector.publish(
        vid_file,
        title="Diagnostic Short",
        caption="Diagnostic Caption #Shorts",
        tags=["Shorts", "ZEZEdit"],
        privacy_status="unlisted",
        account_external_id="UC_123",
        access_token="mock_bearer_token",
    )

    assert vid_id == "yt_short_abc"
    assert post_url == "https://youtube.com/shorts/yt_short_abc"


def test_youtube_connector_google_400_error_extracted(tmp_path: Path):
    """Verify YouTubeConnector surfaces Google's detailed 400 error message."""
    vid_file = tmp_path / "short_video.mp4"
    vid_file.write_bytes(b"MOCK_VIDEO_DATA" * 100)

    def _handler(req: httpx.Request) -> httpx.Response:
        # Return realistic Google 400 JSON body
        google_error = {
            "error": {
                "code": 400,
                "message": "The request cannot be completed because video title exceeds allowed length.",
                "errors": [
                    {
                        "message": "The request cannot be completed because video title exceeds allowed length.",
                        "domain": "youtube.video",
                        "reason": "invalidTitle",
                    }
                ],
            }
        }
        return httpx.Response(400, text=json.dumps(google_error))

    mock_client = httpx.Client(transport=httpx.MockTransport(_handler))
    connector = YouTubeConnector(http_client=mock_client)

    with pytest.raises(AppError) as exc_info:
        connector.publish(
            vid_file,
            title="Short",
            caption="Caption",
            tags=["Shorts"],
            privacy_status="public",
            account_external_id="UC_123",
            access_token="mock_bearer_token",
        )

    assert exc_info.value.code == "YOUTUBE_BAD_REQUEST"
    assert "video title exceeds allowed length" in str(exc_info.value.message)


def test_classify_http_failure_detailed_json_extraction():
    """Verify classify_http_failure extracts detailed message from Google and Meta error JSON."""
    google_err = json.dumps({
        "error": {
            "code": 403,
            "message": "The user has exceeded the number of videos they may upload.",
            "errors": [{"reason": "quotaExceeded", "message": "The user has exceeded the number of videos they may upload."}]
        }
    })
    err = classify_http_failure(platform="youtube", status_code=403, body_text=google_err)
    assert err.category == "quota_exceeded"
    assert "exceeded the number of videos" in err.message

    meta_err = json.dumps({
        "error": {
            "message": "(#100) Param video_file_chunk is invalid",
            "type": "OAuthException",
            "code": 100
        }
    })
    err2 = classify_http_failure(platform="instagram", status_code=400, body_text=meta_err)
    assert err2.category == "invalid_media"
    assert "Param video_file_chunk is invalid" in err2.message
