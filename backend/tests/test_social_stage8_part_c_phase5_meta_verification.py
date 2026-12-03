"""Stage 8 Part C, Phase 5: Instagram & Facebook Live Publishing Verification Tests.

Read-only Meta preflight diagnostics, media compatibility validation (Meta Reels 2026 specs),
and mocked end-to-end publishing verification without live network side-effects.
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.main import create_app
from app.social.config import SocialSubsystemConfig
from app.social.configuration import SocialPlatformConfigRepository
from app.social.crypto import SocialCredentialCipher
from app.social.preflight import (
    check_media_compatibility,
    run_facebook_preflight,
    run_instagram_preflight,
    run_platform_preflight,
)
from app.social.publishing.base import PublishContext
from app.social.publishing.errors import PublishingPlatformError
from app.social.publishing.facebook import FacebookPublishingConnector
from app.social.publishing.instagram import InstagramPublishingConnector

TEST_FERNET_KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="


def _make_app(
    storage: StorageLayout,
    *,
    social_enabled: bool = True,
    public_base_url: str = "https://publisher.example.com",
    meta_app_id: str = "meta_app_123",
    meta_app_secret: str = "meta_sec_456",
):
    storage.ensure_directories()
    migrations_dir = Path(__file__).resolve().parent.parent / "migrations"
    run_migrations(storage.db_file, migrations_dir)

    settings = Settings(
        storage_root=storage.root,
        social_publishing_enabled=social_enabled,
        social_encryption_key=TEST_FERNET_KEY,
        social_public_base_url=public_base_url,
        social_meta_app_id=meta_app_id,
        social_meta_app_secret=meta_app_secret,
        social_google_client_id="goog_cid",
        social_google_client_secret="goog_csec",
        environment="test",
    )
    return create_app(settings), settings


def _create_dummy_export(
    storage: StorageLayout,
    *,
    export_id: str = "exp_test_001",
    duration: float = 30.0,
    width: int = 1080,
    height: int = 1920,
    filename: str = "reel_test.mp4",
) -> Path:
    exports_dir = storage.root / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)
    video_file = exports_dir / filename
    video_file.write_bytes(b"\x00\x00\x00\x18ftypmp42" + (b"video_dummy_bytes" * 50))

    with sqlite_session(storage.db_file) as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO projects (id, name, storage_subdir, created_at, updated_at)
            VALUES ('proj_001', 'Test Meta Project', 'projects/proj_001', datetime('now'), datetime('now'))
            """
        )
        conn.execute(
            """
            INSERT OR REPLACE INTO media_assets (id, project_id, original_filename, storage_path, created_at, updated_at)
            VALUES ('ma_test_001', 'proj_001', 'source.mp4', 'media/source.mp4', datetime('now'), datetime('now'))
            """
        )
        conn.execute(
            """
            INSERT OR REPLACE INTO exports (
                id, project_id, media_asset_id, title, output_path, output_filename,
                status, duration_seconds, target_width, target_height, created_at
            ) VALUES (?, 'proj_001', 'ma_test_001', 'Test Reel', ?, ?, 'completed', ?, ?, ?, datetime('now'))
            """,
            (export_id, f"exports/{filename}", filename, duration, width, height),
        )
    return video_file


def _seed_connected_account(
    storage: StorageLayout,
    *,
    platform: str,
    account_id: str,
    account_name: str,
    account_type: str,
    owner_key: str = "default",
    access_token: str = "valid_test_token_123",
    expired: bool = False,
):
    cfg = SocialSubsystemConfig(
        enabled=True,
        raw_encryption_key=TEST_FERNET_KEY,
    )
    cipher = SocialCredentialCipher(cfg)
    now_utc = datetime.now(timezone.utc)
    expires_at = (now_utc - timedelta(hours=2) if expired else now_utc + timedelta(days=60)).isoformat()
    acc_pk = f"sa_{platform}_{account_id}"

    token_enc = cipher.encrypt(
        access_token,
        account_id=acc_pk,
        platform=platform,
    )

    with sqlite_session(storage.db_file) as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO social_accounts (
                id, owner_key, platform, account_name, account_id, account_type,
                access_token_enc, refresh_token_enc, token_expires_at,
                scopes_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, '["instagram_basic","instagram_content_publish","pages_show_list","pages_read_engagement"]', datetime('now'), datetime('now'))
            """,
            (acc_pk, owner_key, platform, account_name, account_id, account_type, token_enc, expires_at),
        )


# =============================================================================
# 1. READ-ONLY PREFLIGHT DIAGNOSTICS: INSTAGRAM
# =============================================================================

def test_instagram_preflight_blocked_when_feature_disabled(tmp_path: Path):
    storage = StorageLayout.from_root(tmp_path)
    storage.ensure_directories()
    app, settings = _make_app(storage, social_enabled=False)

    diag = run_instagram_preflight(settings=settings, db_path=storage.db_file)
    assert diag.status == "blocked"
    assert not diag.feature_flag_enabled
    assert any("ZEZEDIT_SOCIAL_PUBLISHING_ENABLED is false" in r for r in diag.blocking_reasons)


def test_instagram_preflight_not_configured_when_meta_credentials_missing(tmp_path: Path):
    storage = StorageLayout.from_root(tmp_path)
    storage.ensure_directories()
    app, settings = _make_app(storage, meta_app_id="", meta_app_secret="")

    diag = run_instagram_preflight(settings=settings, db_path=storage.db_file)
    assert diag.status == "not_configured"
    assert not diag.app_credentials_present
    assert any("Meta application credentials" in r for r in diag.blocking_reasons)
    assert any("Configuration Center" in g for g in diag.actionable_guidance)


def test_instagram_preflight_action_required_when_no_accounts(tmp_path: Path):
    storage = StorageLayout.from_root(tmp_path)
    storage.ensure_directories()
    app, settings = _make_app(storage)

    diag = run_instagram_preflight(settings=settings, db_path=storage.db_file)
    assert diag.status == "action_required"
    assert diag.app_credentials_present
    assert diag.connected_accounts_count == 0
    assert any("No Instagram account is currently connected" in r for r in diag.blocking_reasons)


def test_instagram_preflight_action_required_when_personal_account(tmp_path: Path):
    storage = StorageLayout.from_root(tmp_path)
    storage.ensure_directories()
    app, settings = _make_app(storage)
    _seed_connected_account(storage, platform="instagram", account_id="ig_pers_123", account_name="personal_user", account_type="personal")

    diag = run_instagram_preflight(settings=settings, db_path=storage.db_file)
    assert diag.status == "action_required"
    assert diag.connected_accounts_count == 1
    assert diag.eligible_accounts_count == 0
    assert diag.ineligible_accounts_count == 1
    assert any("Personal account" in g for g in diag.actionable_guidance)


def test_instagram_preflight_action_required_when_public_url_not_https(tmp_path: Path):
    storage = StorageLayout.from_root(tmp_path)
    storage.ensure_directories()
    app, settings = _make_app(storage, public_base_url="http://127.0.0.1:8000")
    _seed_connected_account(storage, platform="instagram", account_id="ig_biz_123", account_name="my_brand", account_type="business")

    diag = run_instagram_preflight(settings=settings, db_path=storage.db_file)
    assert diag.status == "action_required"
    assert diag.eligible_accounts_count == 1
    assert not diag.public_delivery_url_ready
    assert any("Public HTTPS media delivery URL is not configured" in r for r in diag.blocking_reasons)
    assert any("Manual Upload Fallback" in g for g in diag.actionable_guidance)


def test_instagram_preflight_ready_when_professional_account_and_https_url(tmp_path: Path):
    storage = StorageLayout.from_root(tmp_path)
    storage.ensure_directories()
    app, settings = _make_app(storage, public_base_url="https://zezedit.tunnel.example.com")
    _seed_connected_account(storage, platform="instagram", account_id="ig_creator_999", account_name="creator_studio", account_type="creator")

    diag = run_instagram_preflight(settings=settings, db_path=storage.db_file)
    assert diag.status == "ready"
    assert diag.app_credentials_present
    assert diag.public_delivery_url_ready
    assert diag.eligible_accounts_count == 1
    assert len(diag.blocking_reasons) == 0
    assert any("ready for user-approved publish operations" in g for g in diag.actionable_guidance)


# =============================================================================
# 2. READ-ONLY PREFLIGHT DIAGNOSTICS: FACEBOOK
# =============================================================================

def test_facebook_preflight_not_configured_when_no_credentials(tmp_path: Path):
    storage = StorageLayout.from_root(tmp_path)
    storage.ensure_directories()
    app, settings = _make_app(storage, meta_app_id="", meta_app_secret="")

    diag = run_facebook_preflight(settings=settings, db_path=storage.db_file)
    assert diag.status == "not_configured"
    assert not diag.app_credentials_present
    assert any("Meta application credentials" in r for r in diag.blocking_reasons)


def test_facebook_preflight_action_required_when_personal_profile(tmp_path: Path):
    storage = StorageLayout.from_root(tmp_path)
    storage.ensure_directories()
    app, settings = _make_app(storage)
    _seed_connected_account(storage, platform="facebook", account_id="fb_user_111", account_name="John Doe", account_type="user")

    diag = run_facebook_preflight(settings=settings, db_path=storage.db_file)
    assert diag.status == "action_required"
    assert diag.connected_accounts_count == 1
    assert diag.eligible_accounts_count == 0
    assert any("Facebook Reels API only supports Facebook Pages" in g for g in diag.actionable_guidance)


def test_facebook_preflight_ready_when_page_connected(tmp_path: Path):
    storage = StorageLayout.from_root(tmp_path)
    storage.ensure_directories()
    app, settings = _make_app(storage)
    _seed_connected_account(storage, platform="facebook", account_id="fb_page_777", account_name="Brand Page", account_type="page")

    diag = run_facebook_preflight(settings=settings, db_path=storage.db_file)
    assert diag.status == "ready"
    assert diag.app_credentials_present
    assert diag.eligible_accounts_count == 1
    assert diag.public_delivery_url_ready  # Facebook direct chunked upload does not require public HTTPS inbound
    assert len(diag.blocking_reasons) == 0
    assert any("ready for user-approved publish operations" in g for g in diag.actionable_guidance)


# =============================================================================
# 3. MEDIA COMPATIBILITY VALIDATION (META REELS 2026 SPECS)
# =============================================================================

def test_media_compatibility_duration_bounds(tmp_path: Path):
    storage = StorageLayout.from_root(tmp_path)
    storage.ensure_directories()
    migrations_dir = Path(__file__).resolve().parent.parent / "migrations"
    run_migrations(storage.db_file, migrations_dir)

    # Video under 3s (too short for Reels)
    _create_dummy_export(storage, export_id="exp_short", duration=2.1)
    res_short_ig = check_media_compatibility("exp_short", "instagram", storage.db_file, storage.root)
    assert res_short_ig is not None
    assert not res_short_ig.compatible
    assert any("below the 3.0s minimum" in i for i in res_short_ig.issues)

    # Video over 90s (exceeds Instagram Reels API max)
    _create_dummy_export(storage, export_id="exp_long", duration=95.0, filename="long_reel.mp4")
    res_long_ig = check_media_compatibility("exp_long", "instagram", storage.db_file, storage.root)
    assert res_long_ig is not None
    assert not res_long_ig.compatible
    assert any("exceeds the 90.0s maximum" in i for i in res_long_ig.issues)

    # Video 75s (valid for IG, warning for FB standard 60s)
    _create_dummy_export(storage, export_id="exp_mid", duration=75.0, filename="mid_reel.mp4")
    res_mid_fb = check_media_compatibility("exp_mid", "facebook", storage.db_file, storage.root)
    assert res_mid_fb is not None
    assert res_mid_fb.compatible  # compatible, but warning
    assert any("exceeds the standard 60.0s" in w for w in res_mid_fb.warnings)


def test_media_compatibility_aspect_ratio_and_format(tmp_path: Path):
    storage = StorageLayout.from_root(tmp_path)
    storage.ensure_directories()
    migrations_dir = Path(__file__).resolve().parent.parent / "migrations"
    run_migrations(storage.db_file, migrations_dir)

    # Landscape video 16:9 (1920x1080)
    _create_dummy_export(storage, export_id="exp_landscape", duration=30.0, width=1920, height=1080, filename="landscape.mp4")
    res_land = check_media_compatibility("exp_landscape", "instagram", storage.db_file, storage.root)
    assert res_land is not None
    assert any("landscape/square" in w for w in res_land.warnings)

    # Unsupported container (.avi)
    _create_dummy_export(storage, export_id="exp_avi", duration=30.0, width=1080, height=1920, filename="video.avi")
    res_avi = check_media_compatibility("exp_avi", "instagram", storage.db_file, storage.root)
    assert res_avi is not None
    assert not res_avi.compatible
    assert any("Container format '.avi' is unsupported" in i for i in res_avi.issues)


# =============================================================================
# 4. MOCKED END-TO-END WORKFLOW VERIFICATION: INSTAGRAM
# =============================================================================

def test_mocked_instagram_workflow_success(tmp_path: Path):
    video_file = tmp_path / "mock_reel.mp4"
    video_file.write_bytes(b"mock_mp4_bytes")

    ctx = PublishContext(
        job_id="job_ig_1",
        request_id="req_ig_1",
        owner_key="default",
        account_id="sa_ig_1",
        account_external_id="ig_pro_12345",
        account_type="business",
        scopes=["instagram_content_publish"],
        access_token="mock_ig_token",
        video_file=video_file,
        file_size_bytes=video_file.stat().st_size,
        metadata={"caption": "Test AI Generated Caption", "hashtags": ["#Shorts", "#viral"]},
        privacy_status="public",
        media_url="https://delivery.example.com/api/v1/social/media-delivery/token_abc",
        poll_interval_seconds=0.0,
        max_poll_attempts=3,
    )

    connector = InstagramPublishingConnector()
    connector.validate_capabilities(ctx)
    connector.validate_metadata(ctx)

    # Mock Meta Graph API responses
    def mock_post(url, **kwargs):
        data = kwargs.get("data", {})
        if "/media_publish" in url:
            return httpx.Response(200, json={"id": "published_ig_media_999"})
        if "/media" in url:
            assert data.get("media_type") == "REELS"
            assert data.get("video_url") == ctx.media_url
            assert "Test AI Generated Caption" in data.get("caption", "")
            return httpx.Response(200, json={"id": "container_12345"})
        return httpx.Response(404)

    def mock_get(url, **kwargs):
        if "container_12345" in url:
            return httpx.Response(200, json={"id": "container_12345", "status_code": "FINISHED"})
        if "published_ig_media_999" in url:
            return httpx.Response(200, json={"id": "published_ig_media_999", "permalink": "https://www.instagram.com/reel/Cxxxxxx/"})
        return httpx.Response(404)

    mock_client = MagicMock()
    mock_client.post.side_effect = mock_post
    mock_client.get.side_effect = mock_get
    connector.http_client = mock_client

    # 1. Init upload (creates container)
    container_id = connector.init_upload(ctx)
    assert container_id == "container_12345"

    # 2. Execute upload (polls container until FINISHED)
    ready_id = connector.execute_upload(ctx, container_id)
    assert ready_id == "container_12345"

    # 3. Complete publication (publishes container & gets permalink)
    result = connector.complete_publication(ctx, container_id, ready_id)
    assert result.status == "published"
    assert result.remote_publication_id == "published_ig_media_999"
    assert result.published_url == "https://www.instagram.com/reel/Cxxxxxx/"


def test_mocked_instagram_workflow_timeout_mapped_to_outcome_unknown(tmp_path: Path):
    video_file = tmp_path / "mock_reel.mp4"
    video_file.write_bytes(b"mock_mp4_bytes")

    ctx = PublishContext(
        job_id="job_ig_2",
        request_id="req_ig_2",
        owner_key="default",
        account_id="sa_ig_2",
        account_external_id="ig_pro_12345",
        account_type="creator",
        scopes=["instagram_content_publish"],
        access_token="mock_ig_token",
        video_file=video_file,
        file_size_bytes=video_file.stat().st_size,
        metadata={"caption": "Timeout Test"},
        privacy_status="public",
        media_url="https://delivery.example.com/media/1",
        poll_interval_seconds=0.0,
        max_poll_attempts=2,
    )

    connector = InstagramPublishingConnector()

    mock_client = MagicMock()
    # Container remains IN_PROGRESS throughout polling
    mock_client.get.return_value = httpx.Response(200, json={"status_code": "IN_PROGRESS"})
    connector.http_client = mock_client

    with pytest.raises(PublishingPlatformError) as exc_info:
        connector.execute_upload(ctx, "container_slow_1")

    err = exc_info.value
    assert err.category == "outcome_unknown"
    assert err.code == "IG_CONTAINER_POLL_TIMEOUT"
    assert err.retry_strategy == "reconcile_remote_status_first"


# =============================================================================
# 5. MOCKED END-TO-END WORKFLOW VERIFICATION: FACEBOOK
# =============================================================================

def test_mocked_facebook_workflow_success(tmp_path: Path):
    video_file = tmp_path / "mock_fb_reel.mp4"
    video_file.write_bytes(b"facebook_reel_binary_payload_content")

    ctx = PublishContext(
        job_id="job_fb_1",
        request_id="req_fb_1",
        owner_key="default",
        account_id="sa_fb_1",
        account_external_id="fb_page_9999",
        account_type="page",
        scopes=["pages_manage_posts", "publish_video"],
        access_token="mock_fb_page_token",
        video_file=video_file,
        file_size_bytes=video_file.stat().st_size,
        metadata={"description": "Facebook Page Reel Description", "hashtags": ["#Reels"]},
        privacy_status="public",
    )

    connector = FacebookPublishingConnector()
    connector.validate_capabilities(ctx)
    connector.validate_metadata(ctx)

    def mock_post(url, **kwargs):
        if "rupload.facebook.com" in url:
            # Phase 2: chunked binary upload
            headers = kwargs.get("headers", {})
            assert "OAuth mock_fb_page_token" in headers.get("Authorization", "")
            return httpx.Response(200, json={"success": True})

        data = kwargs.get("data", {})
        phase = data.get("upload_phase")
        if phase == "start":
            return httpx.Response(200, json={"video_id": "fb_vid_101", "upload_url": "https://rupload.facebook.com/fb_vid_101"})
        if phase == "finish":
            assert data.get("video_state") == "PUBLISHED"
            assert "Facebook Page Reel Description" in data.get("description", "")
            return httpx.Response(200, json={"success": True, "post_id": "fb_post_202"})
        return httpx.Response(404)

    def mock_get(url, **kwargs):
        if "fb_vid_101" in url:
            return httpx.Response(200, json={"id": "fb_vid_101", "permalink_url": "https://www.facebook.com/reel/101/"})
        return httpx.Response(404)

    mock_client = MagicMock()
    mock_client.post.side_effect = mock_post
    mock_client.get.side_effect = mock_get
    connector.http_client = mock_client

    # 1. Phase 1: Start upload session
    session_id = connector.init_upload(ctx)
    assert session_id == "fb_vid_101|https://rupload.facebook.com/fb_vid_101"

    # 2. Phase 2: Stream binary chunks
    video_id = connector.execute_upload(ctx, session_id)
    assert video_id == "fb_vid_101"

    # 3. Phase 3: Finish upload & fetch permalink
    result = connector.complete_publication(ctx, session_id, video_id)
    assert result.status == "published"
    assert result.remote_publication_id == "fb_post_202"
    assert result.published_url == "https://www.facebook.com/reel/101/"


def test_mocked_facebook_finish_timeout_mapped_to_outcome_unknown(tmp_path: Path):
    video_file = tmp_path / "mock_fb_reel.mp4"
    video_file.write_bytes(b"content")

    ctx = PublishContext(
        job_id="job_fb_2",
        request_id="req_fb_2",
        owner_key="default",
        account_id="sa_fb_2",
        account_external_id="fb_page_9999",
        account_type="page",
        scopes=["publish_video"],
        access_token="mock_fb_page_token",
        video_file=video_file,
        file_size_bytes=video_file.stat().st_size,
        metadata={"description": "Timeout check"},
        privacy_status="public",
    )

    connector = FacebookPublishingConnector()
    mock_client = MagicMock()
    mock_client.post.side_effect = httpx.TimeoutException("Finish network timeout")
    connector.http_client = mock_client

    with pytest.raises(PublishingPlatformError) as exc_info:
        connector.complete_publication(ctx, "vid1|url1", "vid1")

    err = exc_info.value
    assert err.category == "outcome_unknown"
    assert err.code == "FB_FINISH_TIMEOUT"
    assert err.retry_strategy == "reconcile_remote_status_first"


# =============================================================================
# 6. READ-ONLY PREFLIGHT DOES NOT MUTATE STATE OR PUBLISH
# =============================================================================

def test_preflight_is_strictly_read_only(tmp_path: Path):
    """Prove that running preflight diagnostics produces ZERO mutations in jobs or external calls."""
    storage = StorageLayout.from_root(tmp_path)
    storage.ensure_directories()
    app, settings = _make_app(storage)
    _create_dummy_export(storage, export_id="exp_ro_1")
    _seed_connected_account(storage, platform="instagram", account_id="ig_pro_ro", account_name="ro_ig", account_type="business")
    _seed_connected_account(storage, platform="facebook", account_id="fb_page_ro", account_name="ro_fb", account_type="page")

    # Run all preflight diagnostics
    ig_diag = run_instagram_preflight(settings=settings, db_path=storage.db_file, export_id="exp_ro_1")
    fb_diag = run_facebook_preflight(settings=settings, db_path=storage.db_file, export_id="exp_ro_1")

    assert ig_diag.platform == "instagram"
    assert fb_diag.platform == "facebook"

    # Verify database has ZERO publish requests, ZERO jobs, ZERO delivery tokens, ZERO publications
    with sqlite_session(storage.db_file) as conn:
        req_count = conn.execute("SELECT count(*) FROM social_publish_requests").fetchone()[0]
        job_count = conn.execute("SELECT count(*) FROM social_publish_jobs").fetchone()[0]
        tok_count = conn.execute("SELECT count(*) FROM social_media_delivery_tokens").fetchone()[0]
        pub_count = conn.execute("SELECT count(*) FROM social_publications").fetchone()[0]

    assert req_count == 0
    assert job_count == 0
    assert tok_count == 0
    assert pub_count == 0


# =============================================================================
# 7. FASTAPI PREFLIGHT ENDPOINTS INTEGRATION
# =============================================================================

def test_preflight_api_endpoints(tmp_path: Path):
    storage = StorageLayout.from_root(tmp_path)
    storage.ensure_directories()
    app, settings = _make_app(storage, public_base_url="https://app.zezedit.com")
    _create_dummy_export(storage, export_id="exp_api_1", duration=45.0)
    _seed_connected_account(storage, platform="instagram", account_id="ig_api_1", account_name="API IG Account", account_type="creator")
    _seed_connected_account(storage, platform="facebook", account_id="fb_api_1", account_name="API FB Page", account_type="page")

    client = TestClient(app)

    # 1. GET /api/v1/social/config/preflight/instagram
    res_ig = client.get("/api/v1/social/config/preflight/instagram?export_id=exp_api_1")
    assert res_ig.status_code == 200
    data_ig = res_ig.json()
    assert data_ig["platform"] == "instagram"
    assert data_ig["status"] == "ready"
    assert data_ig["public_delivery_url_ready"] is True
    assert data_ig["media_compatibility"]["compatible"] is True

    # 2. GET /api/v1/social/config/preflight/facebook
    res_fb = client.get("/api/v1/social/config/preflight/facebook?export_id=exp_api_1")
    assert res_fb.status_code == 200
    data_fb = res_fb.json()
    assert data_fb["platform"] == "facebook"
    assert data_fb["status"] == "ready"
    assert data_fb["media_compatibility"]["compatible"] is True

    # 3. GET /api/v1/social/config/preflight/youtube endpoint
    res_yt = client.get("/api/v1/social/config/preflight/youtube")
    assert res_yt.status_code == 200
    assert "google_client_id_present" in res_yt.json()
    assert res_yt.json()["feature_flag_enabled"] is True

    # 4. Unified dispatcher test for all platforms
    yt_disp = run_platform_preflight("youtube", settings=settings, db_path=storage.db_file, export_id="exp_api_1")
    assert yt_disp.platform == "youtube"
    assert yt_disp.app_credentials_present is True
    assert yt_disp.media_compatibility.compatible is True
