"""Phase 3 Facebook Page Publishing Integration Tests.

Covers:
1. Facebook OAuth state/CSRF, cancellation, long-lived Page token discovery, encryption & token lifecycle.
2. FacebookPublishingConnector 3-phase Reels upload, capability/scope checks, Meta Graph error codes,
   outcome_unknown reconciliation, and accurate remote status visibility.
3. MultiPublishCoordinator cross-platform independence (YouTube + Facebook) and safe per-platform retry.
"""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import List, Tuple
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import AppError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.social.config import SocialSubsystemConfig
from app.social.crypto import SocialCredentialCipher
from app.social.metadata.schemas import MetadataGenerateRequest
from app.social.metadata.service import SocialMetadataService
from app.social.oauth import FACEBOOK_SCOPES, SocialOAuthManager
from app.social.publishing.base import PublishContext, classify_http_failure
from app.social.publishing.coordinator import MultiPublishCoordinator
from app.social.publishing.errors import PublishingPlatformError
from app.social.publishing.facebook import FacebookPublishingConnector
from app.social.publishing.schemas import MultiPublishSubmitRequest


def _setup_social_env(tmp_path: Path, *, with_meta_creds: bool = True) -> Tuple[Settings, Path]:
    storage = StorageLayout.from_root(tmp_path / "storage")
    storage.ensure_directories()
    run_migrations(storage.db_file, Path(__file__).resolve().parents[1] / "migrations")
    settings = Settings(
        environment="test",
        storage_root=storage.root,
        social_publishing_enabled=True,
        social_encryption_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        social_meta_app_id="meta_app_123" if with_meta_creds else "",
        social_meta_app_secret="meta_secret_xyz" if with_meta_creds else "",
        social_meta_redirect_uri="http://127.0.0.1:8000/api/v1/social/oauth/facebook/callback",
        social_youtube_client_id="yt_client_123",
        social_youtube_client_secret="yt_secret_xyz",
    )
    cfg = SocialSubsystemConfig.from_settings(settings)
    cipher = SocialCredentialCipher(cfg)
    enc_yt_tok = cipher.encrypt("yt_tok_1", account_id="soc_yt", platform="youtube")
    enc_yt_ref = cipher.encrypt("yt_ref_1", account_id="soc_yt", platform="youtube")
    enc_fb_tok = cipher.encrypt("fb_page_tok_1", account_id="soc_fb", platform="facebook")

    exp_file = storage.exports / "exp_p3.mp4"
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
            "VALUES ('exp_p3', 'p1', 'm1', 'Phase 3 Export', '9:16', 'completed', 'exp_p3.mp4', 'exports/exp_p3.mp4', '2026-01-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO social_accounts (id, owner_key, platform, account_name, account_id, account_type, access_token_enc, refresh_token_enc, created_at, updated_at) "
            "VALUES ('soc_yt', 'default', 'youtube', 'Test YT', 'UC_P3', 'channel', ?, ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
            (enc_yt_tok, enc_yt_ref),
        )
        conn.execute(
            "INSERT INTO social_accounts (id, owner_key, platform, account_name, account_id, account_type, access_token_enc, refresh_token_enc, scopes_json, created_at, updated_at) "
            "VALUES ('soc_fb', 'default', 'facebook', 'ZEZ Studio Page', '100200300', 'facebook_page', ?, NULL, ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
            (enc_fb_tok, json.dumps(FACEBOOK_SCOPES)),
        )

    SocialMetadataService(settings, storage.db_file).generate_metadata(
        MetadataGenerateRequest(project_id="p1", export_id="exp_p3", platforms=["youtube", "facebook"])
    )
    return settings, storage.db_file


def test_facebook_oauth_discovery_multi_page_and_token_lifecycle(tmp_path: Path) -> None:
    settings, db_path = _setup_social_env(tmp_path)
    oauth = SocialOAuthManager(SocialSubsystemConfig.from_settings(settings), db_path)

    # 1. Start OAuth generates valid Meta URL with Page scopes & state
    started = oauth.start_oauth("facebook")
    assert "facebook.com/v21.0/dialog/oauth" in started.authorization_url
    for scope in FACEBOOK_SCOPES:
        assert scope in started.authorization_url
    started_state = parse_qs(urlparse(started.authorization_url).query)["state"][0]

    # 2. Cancellation sets failed/cancelled state cleanly
    cancel_session = oauth.start_oauth("facebook")
    cancel_state = parse_qs(urlparse(cancel_session.authorization_url).query)["state"][0]
    cancelled = oauth.handle_callback("facebook", state=cancel_state, error="access_denied")
    assert cancelled.status == "cancelled"
    assert cancelled.error_code == "OAUTH_CANCELLED"

    # 3. Multi-Page discovery with long-lived token exchange & eligibility check
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v21.0/oauth/access_token":
            if request.url.params.get("grant_type") == "fb_exchange_token":
                return httpx.Response(200, json={"access_token": "ll_user_tok_999", "expires_in": 5184000})
            return httpx.Response(200, json={"access_token": "short_user_tok_111", "expires_in": 3600})
        if request.url.path == "/v21.0/me/accounts":
            assert request.url.params.get("access_token") == "ll_user_tok_999"
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "page_eligible_1",
                            "name": "Creator Studio",
                            "tasks": ["ANALYZE", "CREATE_CONTENT", "MANAGE"],
                            "access_token": "SECRET_PAGE_TOKEN_1",
                        },
                        {
                            "id": "page_readonly_2",
                            "name": "Analytics Only Page",
                            "tasks": ["ANALYZE"],
                            "access_token": "SECRET_PAGE_TOKEN_2",
                        },
                    ]
                },
            )
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        cb = oauth.handle_callback("facebook", state=started_state, code="auth_code_abc", http_client=client)

    assert cb.status == "awaiting_selection"
    assert len(cb.discovered_accounts) == 2
    eligible = [a for a in cb.discovered_accounts if a.eligible]
    ineligible = [a for a in cb.discovered_accounts if not a.eligible]
    assert len(eligible) == 1 and eligible[0].account_id == "page_eligible_1"
    assert len(ineligible) == 1 and "CREATE_CONTENT" in (ineligible[0].eligibility_reason or "")
    # Secret Page token is never leaked in discovered account response
    assert "SECRET_PAGE_TOKEN_1" not in cb.model_dump_json()

    # 4. Expired Facebook token triggers OAUTH_REAUTH_REQUIRED
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    with sqlite_session(db_path) as conn:
        conn.execute("UPDATE social_accounts SET token_expires_at = ? WHERE id = 'soc_fb'", (past,))
    with pytest.raises(AppError) as exc_info:
        oauth.validate_and_refresh_account("soc_fb")
    assert exc_info.value.code == "OAUTH_REAUTH_REQUIRED"

    # 5. Live token validation against /me catches revoked token
    with sqlite_session(db_path) as conn:
        conn.execute("UPDATE social_accounts SET token_expires_at = NULL WHERE id = 'soc_fb'")

    def revoked_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": "Session has expired", "code": 190}})

    with httpx.Client(transport=httpx.MockTransport(revoked_handler)) as client:
        with pytest.raises(AppError) as exc_revoked:
            oauth.validate_and_refresh_account("soc_fb", http_client=client, force=True)
    assert exc_revoked.value.code == "OAUTH_REAUTH_REQUIRED"


def test_facebook_connector_capabilities_and_meta_error_classification(tmp_path: Path) -> None:
    vid = tmp_path / "clip.mp4"
    vid.write_bytes(b"1" * 1024)
    conn_fb = FacebookPublishingConnector()

    # Personal profile rejected
    with pytest.raises(PublishingPlatformError) as exc_profile:
        conn_fb.validate_capabilities(
            PublishContext(
                job_id="j1",
                request_id="r1",
                owner_key="default",
                account_id="soc_1",
                account_external_id="999",
                account_type="profile",
                scopes=FACEBOOK_SCOPES,
                access_token="tok",
                video_file=vid,
                file_size_bytes=1024,
                metadata={"description": "Hello"},
                privacy_status="public",
            )
        )
    assert exc_profile.value.code == "FB_PAGE_REQUIRED"

    # Missing publishing scopes rejected
    with pytest.raises(PublishingPlatformError) as exc_scope:
        conn_fb.validate_capabilities(
            PublishContext(
                job_id="j1",
                request_id="r1",
                owner_key="default",
                account_id="soc_1",
                account_external_id="999",
                account_type="facebook_page",
                scopes=["pages_show_list"],
                access_token="tok",
                video_file=vid,
                file_size_bytes=1024,
                metadata={"description": "Hello"},
                privacy_status="public",
            )
        )
    assert exc_scope.value.code == "FB_MISSING_PUBLISH_SCOPE"
    assert exc_scope.value.category == "permission_denied"

    # Meta Graph error code mapping
    err_190 = classify_http_failure(
        platform="facebook",
        status_code=400,
        body_text=json.dumps({"error": {"message": "Invalid OAuth access token", "code": 190}}),
    )
    assert err_190.category == "authentication_required"
    assert err_190.retry_strategy == "refresh_token_and_retry"

    err_200 = classify_http_failure(
        platform="facebook",
        status_code=403,
        body_text=json.dumps({"error": {"message": "Permissions error", "code": 200}}),
    )
    assert err_200.category == "permission_denied"
    assert err_200.retry_strategy == "manual_intervention_required"

    err_613 = classify_http_failure(
        platform="facebook",
        status_code=429,
        body_text=json.dumps({"error": {"message": "Calls to this api have exceeded the rate limit.", "code": 613}}),
        headers={"Retry-After": "45"},
    )
    assert err_613.category == "rate_limited"
    assert err_613.retry_after_seconds == 45.0
    assert err_613.retry_strategy == "safe_automatic_retry"


def test_facebook_connector_3phase_upload_reconcile_and_status_sync(tmp_path: Path) -> None:
    vid = tmp_path / "reel.mp4"
    vid.write_bytes(b"A" * 2048)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v21.0/100200300/video_reels":
            body = request.content.decode()
            if "upload_phase=start" in body:
                return httpx.Response(200, json={"video_id": "fb_vid_42", "upload_url": "https://rupload.facebook.com/video-upload/v21.0/fb_vid_42"})
            if "upload_phase=finish" in body:
                return httpx.Response(200, json={"success": True, "post_id": "fb_post_42"})
        if request.url.host == "rupload.facebook.com":
            return httpx.Response(200, json={"success": True})
        if request.url.path == "/v21.0/fb_vid_42":
            return httpx.Response(
                200,
                json={
                    "status": {"video_status": "ready", "uploading_phase": "complete"},
                    "published": False,
                    "permalink_url": "/reel/fb_vid_42",
                },
            )
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        conn_fb = FacebookPublishingConnector(http_client=client)
        ctx = PublishContext(
            job_id="j_fb",
            request_id="r_fb",
            owner_key="default",
            account_id="soc_fb",
            account_external_id="100200300",
            account_type="facebook_page",
            scopes=FACEBOOK_SCOPES,
            access_token="fb_tok",
            video_file=vid,
            file_size_bytes=2048,
            metadata={"description": "My Facebook Reel", "hashtags": ["#test"]},
            privacy_status="private",
        )
        sess = conn_fb.init_upload(ctx)
        assert sess.startswith("fb_vid_42|")
        media_id = conn_fb.execute_upload(ctx, sess)
        assert media_id == "fb_vid_42"
        res = conn_fb.complete_publication(ctx, sess, media_id)
        assert res.status == "published"
        assert res.processing_state == "DRAFT"
        assert res.published_url == "https://www.facebook.com/reel/fb_vid_42"

        # Remote status reflects non-published DRAFT visibility accurately
        sync_res = conn_fb.get_remote_status(
            PublishContext(
                job_id="j_fb",
                request_id="r_fb",
                owner_key="default",
                account_id="soc_fb",
                account_external_id="100200300",
                account_type="facebook_page",
                scopes=FACEBOOK_SCOPES,
                access_token="fb_tok",
                video_file=vid,
                file_size_bytes=2048,
                metadata={"description": "My Facebook Reel"},
                privacy_status="private",
                remote_session_id=sess,
                remote_media_id="fb_vid_42",
            )
        )
        assert sync_res.remote_processing_status == "processed"
        assert sync_res.remote_publication_status == "not_published"
        assert sync_res.visibility_status == "private"


def test_cross_platform_youtube_and_facebook_independence_and_retry(tmp_path: Path) -> None:
    settings, db_path = _setup_social_env(tmp_path)
    calls: List[str] = []
    fb_should_fail = True

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url.host}{request.url.path}")
        # YouTube endpoints succeed
        if request.url.host == "www.googleapis.com" and request.url.path == "/upload/youtube/v3/videos":
            if request.method == "POST":
                return httpx.Response(200, headers={"Location": "https://www.googleapis.com/upload/youtube/v3/videos?upload_id=yt_sess_1"})
            return httpx.Response(200, json={"id": "yt_vid_99", "status": {"privacyStatus": "private"}})
        if request.url.host == "www.googleapis.com" and request.url.path == "/youtube/v3/videos":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "yt_vid_99",
                            "processingDetails": {"processingStatus": "succeeded"},
                            "status": {"uploadStatus": "processed", "privacyStatus": "private"},
                        }
                    ]
                },
            )

        # Facebook endpoints fail first with transient 503, succeed on retry
        if request.url.host == "graph.facebook.com" and request.url.path == "/v21.0/100200300/video_reels":
            if fb_should_fail:
                return httpx.Response(
                    503,
                    json={"error": {"message": "Meta temporarily unavailable", "code": 2}},
                )
            body = request.content.decode()
            if "upload_phase=start" in body:
                return httpx.Response(200, json={"video_id": "fb_vid_99", "upload_url": "https://rupload.facebook.com/video-upload/v21.0/fb_vid_99"})
            if "upload_phase=finish" in body:
                return httpx.Response(200, json={"success": True, "post_id": "fb_post_99"})
        if request.url.host == "rupload.facebook.com":
            return httpx.Response(200, json={"success": True})
        if request.url.host == "graph.facebook.com" and request.url.path == "/v21.0/fb_vid_99":
            return httpx.Response(200, json={"status": {"video_status": "ready"}, "published": True, "permalink_url": "/reel/fb_vid_99"})
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        coord = MultiPublishCoordinator(settings, db_path, http_client=client)
        submitted = coord.submit_publish_request(
            MultiPublishSubmitRequest(
                project_id="p1",
                export_id="exp_p3",
                selected_account_ids=["soc_yt", "soc_fb"],
                idempotency_key="idem_p3_cross_1",
                confirmed_by_user=True,
                privacy_settings={"soc_yt": "private", "soc_fb": "public"},
            ),
            run_async=False,
        )
        executed = coord.execute_request_jobs(submitted.id)
        assert executed.overall_status in ("partially_failed", "requires_user_action")
        jobs_by_plat = {j.platform: j for j in executed.jobs}
        assert jobs_by_plat["youtube"].status == "published"
        assert jobs_by_plat["facebook"].status == "failed"
        assert jobs_by_plat["facebook"].error_code == "FACEBOOK_SERVER_ERROR"

        # Retry Facebook job only; YouTube must NOT be re-invoked
        calls.clear()
        fb_should_fail = False
        retried_fb = coord.retry_job(jobs_by_plat["facebook"].id, run_async=False)
        assert retried_fb.status == "published"
        assert retried_fb.remote_media_id == "fb_vid_99"
        assert not any("googleapis.com" in c for c in calls)
        final_req = coord.repo.get_request(request_id=submitted.id, owner_key="default")
        assert final_req is not None
        assert final_req.overall_status == "published"


def test_missing_meta_config_does_not_break_youtube_publishing(tmp_path: Path) -> None:
    settings, db_path = _setup_social_env(tmp_path, with_meta_creds=False)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "www.googleapis.com" and request.url.path == "/upload/youtube/v3/videos":
            if request.method == "POST":
                return httpx.Response(200, headers={"Location": "https://www.googleapis.com/upload/youtube/v3/videos?upload_id=yt_only_1"})
            return httpx.Response(200, json={"id": "yt_only_vid", "status": {"privacyStatus": "private"}})
        if request.url.host == "www.googleapis.com" and request.url.path == "/youtube/v3/videos":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "yt_only_vid",
                            "processingDetails": {"processingStatus": "succeeded"},
                            "status": {"uploadStatus": "processed", "privacyStatus": "private"},
                        }
                    ]
                },
            )
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        coord = MultiPublishCoordinator(settings, db_path, http_client=client)
        submitted = coord.submit_publish_request(
            MultiPublishSubmitRequest(
                project_id="p1",
                export_id="exp_p3",
                selected_account_ids=["soc_yt"],
                idempotency_key="idem_p3_yt_only_1",
                confirmed_by_user=True,
                privacy_settings={"soc_yt": "private"},
            ),
            run_async=False,
        )
        executed = coord.execute_request_jobs(submitted.id)
        assert executed.overall_status == "published"
        assert executed.jobs[0].remote_media_id == "yt_only_vid"
