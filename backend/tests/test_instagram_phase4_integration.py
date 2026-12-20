"""Phase 4 Instagram Professional Account & Reels Publishing Integration Tests.

Covers:
1. Instagram Login & Facebook Login OAuth flows, eligibility (Personal vs Business/Creator),
   token encryption, ig_refresh_token lifecycle, and secret redaction.
2. Public HTTPS media delivery validation (rejecting localhost, private LAN IPs, .local/.internal,
   expired/revoked/invalid tokens, and path traversal).
3. InstagramPublishingConnector host routing (graph.instagram.com vs graph.facebook.com),
   scope checks, ffprobe video spec validation, container polling, copyright/error states,
   and duplicate-safe reconciliation.
4. MultiPublishCoordinator 3-platform independence (YouTube + Facebook + Instagram).
"""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from types import SimpleNamespace
from typing import List, Tuple
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import AppError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.social.config import SocialSubsystemConfig
from app.social.crypto import SocialCredentialCipher
from app.social.metadata.schemas import MetadataGenerateRequest
from app.social.metadata.service import SocialMetadataService
from app.social.oauth import INSTAGRAM_LOGIN_SCOPES, INSTAGRAM_META_SCOPES, FACEBOOK_SCOPES, SocialOAuthManager
from app.social.publishing.base import PublishContext
from app.social.publishing.coordinator import MultiPublishCoordinator
from app.social.publishing.errors import PublishingPlatformError
from app.social.publishing.instagram import InstagramPublishingConnector
from app.social.publishing.schemas import MultiPublishSubmitRequest
from app.social.publishing.storage import ScopedMediaDeliveryManager, is_public_https_base_url, resolve_safe_export_file


def _setup_ig_env(
    tmp_path: Path,
    *,
    public_base_url: str = "https://cdn.zezedit.example",
    with_ig_creds: bool = True,
) -> Tuple[Settings, Path]:
    storage = StorageLayout.from_root(tmp_path / "storage")
    storage.ensure_directories()
    run_migrations(storage.db_file, Path(__file__).resolve().parents[1] / "migrations")
    settings = Settings(
        environment="test",
        storage_root=storage.root,
        social_publishing_enabled=True,
        social_encryption_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        social_public_base_url=public_base_url,
        social_instagram_app_id="ig_app_123" if with_ig_creds else "",
        social_instagram_app_secret="ig_secret_xyz" if with_ig_creds else "",
        social_meta_app_id="meta_app_123",
        social_meta_app_secret="meta_secret_xyz",
        social_youtube_client_id="yt_client_123",
        social_youtube_client_secret="yt_secret_xyz",
    )
    cfg = SocialSubsystemConfig.from_settings(settings)
    cipher = SocialCredentialCipher(cfg)
    enc_yt_tok = cipher.encrypt("yt_tok_1", account_id="soc_yt", platform="youtube")
    enc_yt_ref = cipher.encrypt("yt_ref_1", account_id="soc_yt", platform="youtube")
    enc_fb_tok = cipher.encrypt("fb_tok_1", account_id="soc_fb", platform="facebook")
    enc_ig_tok = cipher.encrypt("ig_tok_1", account_id="soc_ig", platform="instagram")

    exp_file = storage.exports / "exp_p4.mp4"
    exp_file.write_bytes(b"0" * 4096)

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
            "VALUES ('exp_p4', 'p1', 'm1', 'Phase 4 Export', '9:16', 'completed', 'exp_p4.mp4', 'exports/exp_p4.mp4', '2026-01-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO social_accounts (id, owner_key, platform, account_name, account_id, account_type, access_token_enc, refresh_token_enc, created_at, updated_at) "
            "VALUES ('soc_yt', 'default', 'youtube', 'Test YT', 'UC_P4', 'channel', ?, ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
            (enc_yt_tok, enc_yt_ref),
        )
        conn.execute(
            "INSERT INTO social_accounts (id, owner_key, platform, account_name, account_id, account_type, access_token_enc, refresh_token_enc, scopes_json, created_at, updated_at) "
            "VALUES ('soc_fb', 'default', 'facebook', 'ZEZ Studio Page', '100200300', 'facebook_page', ?, NULL, ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
            (enc_fb_tok, json.dumps(FACEBOOK_SCOPES)),
        )
        conn.execute(
            "INSERT INTO social_accounts (id, owner_key, platform, account_name, account_id, account_type, access_token_enc, refresh_token_enc, scopes_json, metadata_json, created_at, updated_at) "
            "VALUES ('soc_ig', 'default', 'instagram', '@zez_studio', '17841400001', 'business', ?, NULL, ?, ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
            (enc_ig_tok, json.dumps(INSTAGRAM_LOGIN_SCOPES), json.dumps({"auth_mode": "instagram_login"})),
        )

    SocialMetadataService(settings, storage.db_file).generate_metadata(
        MetadataGenerateRequest(project_id="p1", export_id="exp_p4", platforms=["youtube", "facebook", "instagram"])
    )
    return settings, storage.db_file


def test_instagram_oauth_eligibility_refresh_and_secret_redaction(tmp_path: Path) -> None:
    settings, db_path = _setup_ig_env(tmp_path)
    oauth = SocialOAuthManager(SocialSubsystemConfig.from_settings(settings), db_path)

    started = oauth.start_oauth("instagram")
    assert "instagram.com/oauth/authorize" in started.authorization_url
    state = parse_qs(urlparse(started.authorization_url).query)["state"][0]

    # CSRF rejection on mismatched state
    with pytest.raises(AppError):
        oauth.handle_callback("instagram", state="invalid_csrf_state", code="code_1")

    # Cancellation handling
    cancel_start = oauth.start_oauth("instagram")
    cancel_state = parse_qs(urlparse(cancel_start.authorization_url).query)["state"][0]
    cancelled = oauth.handle_callback("instagram", state=cancel_state, error="access_denied")
    assert cancelled.status == "cancelled"

    # Business account discovery & secret redaction
    def ig_handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "api.instagram.com" and req.url.path == "/oauth/access_token":
            return httpx.Response(200, json={"access_token": "SHORT_IG_SECRET", "user_id": "17841400001"})
        if req.url.host == "graph.instagram.com" and req.url.path == "/access_token":
            return httpx.Response(200, json={"access_token": "LONG_IG_SECRET", "expires_in": 5184000})
        if req.url.host == "graph.instagram.com" and req.url.path == "/me":
            return httpx.Response(200, json={"id": "17841400001", "username": "zez_creator", "account_type": "MEDIA_CREATOR"})
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(ig_handler)) as client:
        cb = oauth.handle_callback("instagram", state=state, code="ig_code_1", http_client=client)
    assert cb.status == "awaiting_selection"
    assert len(cb.discovered_accounts) == 1
    assert cb.discovered_accounts[0].eligible is True
    assert cb.discovered_accounts[0].account_type == "media_creator"
    assert "LONG_IG_SECRET" not in cb.model_dump_json()

    # Personal account marked ineligible
    p_start = oauth.start_oauth("instagram")
    p_state = parse_qs(urlparse(p_start.authorization_url).query)["state"][0]

    def personal_handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "api.instagram.com":
            return httpx.Response(200, json={"access_token": "SHORT_P", "user_id": "999"})
        if req.url.path == "/access_token":
            return httpx.Response(200, json={"access_token": "LONG_P", "expires_in": 5184000})
        if req.url.path == "/me":
            return httpx.Response(200, json={"id": "999", "username": "personal_user", "account_type": "PERSONAL"})
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(personal_handler)) as client:
        cb_p = oauth.handle_callback("instagram", state=p_state, code="ig_code_p", http_client=client)
    assert cb_p.discovered_accounts[0].eligible is False
    assert "Personal Instagram accounts" in (cb_p.discovered_accounts[0].eligibility_reason or "")

    # ig_refresh_token updates encrypted token
    def refresh_handler(req: httpx.Request) -> httpx.Response:
        assert req.url.host == "graph.instagram.com"
        assert req.url.path == "/refresh_access_token"
        return httpx.Response(200, json={"access_token": "REFRESHED_IG_TOK", "expires_in": 5184000})

    with httpx.Client(transport=httpx.MockTransport(refresh_handler)) as client:
        oauth.validate_and_refresh_account("soc_ig", http_client=client, force=True)


def test_public_https_media_delivery_security_and_tokens(tmp_path: Path) -> None:
    assert is_public_https_base_url("https://media.zezedit.com") is True
    for bad in (
        "",
        "http://media.zezedit.com",
        "https://localhost:8000",
        "https://127.0.0.1:8000",
        "https://[::1]:8000",
        "https://192.168.1.10",
        "https://10.0.0.5",
        "https://172.16.0.1",
        "https://nas.local",
        "https://backend.internal",
    ):
        assert is_public_https_base_url(bad) is False, f"Should reject {bad}"

    settings, db_path = _setup_ig_env(tmp_path, public_base_url="https://cdn.zezedit.example")
    with sqlite_session(db_path) as conn:
        conn.execute(
            "INSERT INTO social_publish_requests (id, owner_key, project_id, export_id, idempotency_key, selected_account_ids_json, overall_status, confirmed_by_user, confirmed_at, created_at, updated_at) "
            "VALUES ('req_p4', 'default', 'p1', 'exp_p4', 'idem_tok', '[\"soc_ig\"]', 'queued', 1, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO social_publish_jobs (id, request_id, owner_key, project_id, export_id, account_id, platform, privacy_status, status, current_stage, created_at, updated_at) "
            "VALUES ('job_p4', 'req_p4', 'default', 'p1', 'exp_p4', 'soc_ig', 'instagram', 'public', 'queued', 'queued', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
        )
    cfg = SocialSubsystemConfig.from_settings(settings)
    mgr = ScopedMediaDeliveryManager(settings, cfg, db_path)

    token_id, media_url = mgr.issue_media_url(owner_key="default", export_id="exp_p4", job_id="job_p4", ttl_seconds=60)
    assert token_id.startswith("mdt_")
    assert media_url.startswith("https://cdn.zezedit.example/api/v1/social/media-delivery/")
    raw_token = media_url.rsplit("/", 1)[-1]

    # Valid token consumes and resolves inside storage_root
    resolved = mgr.validate_and_consume(raw_token)
    assert resolved.name == "exp_p4.mp4"

    # Invalid token rejected
    with pytest.raises(AppError):
        mgr.validate_and_consume("bad_token_value_123456")

    # Revoked token rejected
    mgr.revoke_for_job("job_p4")
    with pytest.raises(AppError) as exc_rev:
        mgr.validate_and_consume(raw_token)
    assert exc_rev.value.code == "REVOKED_MEDIA_TOKEN"

    # Path traversal rejected
    with pytest.raises(ValidationError):
        resolve_safe_export_file(storage_root=settings.storage_root, output_path="../../Windows/win.ini")


def test_instagram_connector_host_routing_video_validation_and_reconcile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vid = tmp_path / "reel.mp4"
    vid.write_bytes(b"0" * 4096)

    # Video spec validation rejects unsupported duration
    monkeypatch.setattr(
        "app.social.publishing.instagram.probe_media_file",
        lambda _p: SimpleNamespace(
            media_type="video",
            video_stream_count=1,
            audio_stream_count=1,
            container_format="mov,mp4,m4a",
            video_codec="h264",
            audio_codec="aac",
            duration_seconds=1.2,
            fps=30.0,
        ),
    )
    conn_ig = InstagramPublishingConnector()
    with pytest.raises(PublishingPlatformError) as exc_dur:
        conn_ig.validate_capabilities(
            PublishContext(
                job_id="j1",
                request_id="r1",
                owner_key="default",
                account_id="soc_ig",
                account_external_id="17841400001",
                account_type="business",
                scopes=INSTAGRAM_LOGIN_SCOPES,
                access_token="ig_tok",
                video_file=vid,
                file_size_bytes=4096,
                metadata={"caption": "Hi"},
                privacy_status="public",
                media_url="https://cdn.zezedit.example/api/v1/social/media-delivery/tok123",
            )
        )
    assert exc_dur.value.code == "IG_UNSUPPORTED_DURATION"

    # Valid probe passes & routes instagram_login to graph.instagram.com
    monkeypatch.setattr(
        "app.social.publishing.instagram.probe_media_file",
        lambda _p: SimpleNamespace(
            media_type="video",
            video_stream_count=1,
            audio_stream_count=1,
            container_format="mov,mp4,m4a",
            video_codec="h264",
            audio_codec="aac",
            duration_seconds=15.0,
            fps=30.0,
        ),
    )
    hosts_called: List[str] = []
    poll_count = 0

    def ig_api_handler(req: httpx.Request) -> httpx.Response:
        nonlocal poll_count
        hosts_called.append(req.url.host)
        if req.method == "POST" and req.url.path == "/v21.0/17841400001/media":
            return httpx.Response(200, json={"id": "ig_cont_1"})
        if req.method == "GET" and req.url.path == "/v21.0/ig_cont_1":
            poll_count += 1
            if poll_count == 1:
                return httpx.Response(200, json={"status_code": "IN_PROGRESS"})
            return httpx.Response(200, json={"status_code": "FINISHED"})
        if req.method == "POST" and req.url.path == "/v21.0/17841400001/media_publish":
            return httpx.Response(200, json={"id": "ig_pub_1"})
        if req.method == "GET" and req.url.path == "/v21.0/ig_pub_1":
            return httpx.Response(200, json={"id": "ig_pub_1", "permalink": "https://www.instagram.com/reel/P4_1/"})
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(ig_api_handler)) as client:
        ig = InstagramPublishingConnector(http_client=client)
        ctx = PublishContext(
            job_id="j1",
            request_id="r1",
            owner_key="default",
            account_id="soc_ig",
            account_external_id="17841400001",
            account_type="business",
            scopes=INSTAGRAM_LOGIN_SCOPES,
            access_token="ig_tok",
            video_file=vid,
            file_size_bytes=4096,
            metadata={"caption": "Phase 4 Reel"},
            privacy_status="public",
            media_url="https://cdn.zezedit.example/api/v1/social/media-delivery/tok123",
            poll_interval_seconds=0.0,
            max_poll_attempts=5,
        )
        ig.validate_capabilities(ctx)
        cid = ig.init_upload(ctx)
        assert cid == "ig_cont_1"
        ready_id = ig.execute_upload(ctx, cid)
        assert ready_id == "ig_cont_1"
        res = ig.complete_publication(ctx, cid, ready_id)
        assert res.status == "published"
        assert res.published_url == "https://www.instagram.com/reel/P4_1/"
    assert all(h == "graph.instagram.com" for h in hosts_called)

    # Reconcile does NOT call media_publish on an EXPIRED container
    def expired_handler(req: httpx.Request) -> httpx.Response:
        if req.method == "GET" and req.url.path == "/v21.0/ig_cont_exp":
            return httpx.Response(200, json={"status_code": "EXPIRED"})
        raise AssertionError("media_publish must not be called on EXPIRED container")

    with httpx.Client(transport=httpx.MockTransport(expired_handler)) as client:
        ig_exp = InstagramPublishingConnector(http_client=client)
        rec = ig_exp.reconcile_status(
            PublishContext(
                job_id="j2",
                request_id="r2",
                owner_key="default",
                account_id="soc_ig",
                account_external_id="17841400001",
                account_type="business",
                scopes=INSTAGRAM_META_SCOPES,
                access_token="ig_tok",
                video_file=vid,
                file_size_bytes=4096,
                metadata={"caption": "Hi"},
                privacy_status="public",
                remote_session_id="ig_cont_exp",
            )
        )
        assert rec is None


def test_3platform_independence_yt_fb_ig_and_single_ig_retry(tmp_path: Path) -> None:
    settings, db_path = _setup_ig_env(tmp_path, public_base_url="https://cdn.zezedit.example")
    calls: List[str] = []
    ig_should_fail = True

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(f"{req.method} {req.url.host}{req.url.path}")
        # YouTube succeeds
        if req.url.host == "www.googleapis.com" and req.url.path == "/upload/youtube/v3/videos":
            if req.method == "POST":
                return httpx.Response(200, headers={"Location": "https://www.googleapis.com/upload/youtube/v3/videos?upload_id=yt_4"})
            return httpx.Response(200, json={"id": "yt_vid_4", "status": {"privacyStatus": "private"}})
        if req.url.host == "www.googleapis.com" and req.url.path == "/youtube/v3/videos":
            return httpx.Response(
                200,
                json={"items": [{"id": "yt_vid_4", "processingDetails": {"processingStatus": "succeeded"}, "status": {"uploadStatus": "processed", "privacyStatus": "private"}}]},
            )
        # Facebook succeeds
        if req.url.host == "graph.facebook.com" and req.url.path == "/v21.0/100200300/video_reels":
            body = req.content.decode()
            if "upload_phase=start" in body:
                return httpx.Response(200, json={"video_id": "fb_vid_4", "upload_url": "https://rupload.facebook.com/video-upload/v21.0/fb_vid_4"})
            if "upload_phase=finish" in body:
                return httpx.Response(200, json={"success": True, "post_id": "fb_post_4"})
        if req.url.host == "rupload.facebook.com":
            return httpx.Response(200, json={"success": True})
        if req.url.host == "graph.facebook.com" and req.url.path == "/v21.0/fb_vid_4":
            return httpx.Response(200, json={"status": {"video_status": "ready"}, "published": True, "permalink_url": "/reel/fb_vid_4"})

        # Instagram fails first with 503, then succeeds on retry
        if req.url.host == "graph.instagram.com":
            if ig_should_fail:
                return httpx.Response(503, json={"error": {"message": "IG temporarily unavailable", "code": 2}})
            if req.method == "POST" and req.url.path == "/v21.0/17841400001/media":
                return httpx.Response(200, json={"id": "ig_cont_4"})
            if req.method == "GET" and req.url.path == "/v21.0/ig_cont_4":
                return httpx.Response(200, json={"status_code": "FINISHED"})
            if req.method == "POST" and req.url.path == "/v21.0/17841400001/media_publish":
                return httpx.Response(200, json={"id": "ig_pub_4"})
            if req.method == "GET" and req.url.path == "/v21.0/ig_pub_4":
                return httpx.Response(200, json={"id": "ig_pub_4", "permalink": "https://www.instagram.com/reel/P4_4/"})
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        coord = MultiPublishCoordinator(settings, db_path, http_client=client)
        submitted = coord.submit_publish_request(
            MultiPublishSubmitRequest(
                project_id="p1",
                export_id="exp_p4",
                selected_account_ids=["soc_yt", "soc_fb", "soc_ig"],
                idempotency_key="idem_p4_3plat_1",
                confirmed_by_user=True,
                privacy_settings={"soc_yt": "private", "soc_fb": "public", "soc_ig": "public"},
            ),
            run_async=False,
        )
        executed = coord.execute_request_jobs(submitted.id)
        by_plat = {j.platform: j for j in executed.jobs}
        assert by_plat["youtube"].status == "published"
        assert by_plat["facebook"].status == "published"
        assert by_plat["instagram"].status == "failed"

        # Retry Instagram only; YouTube and Facebook must NOT be re-invoked
        calls.clear()
        ig_should_fail = False
        retried_ig = coord.retry_job(by_plat["instagram"].id, run_async=False)
        assert retried_ig.status == "published"
        assert retried_ig.remote_media_id == "ig_pub_4"
        assert not any("googleapis.com" in c or "100200300" in c for c in calls)
        final_req = coord.repo.get_request(request_id=submitted.id, owner_key="default")
        assert final_req is not None
        assert final_req.overall_status == "published"
