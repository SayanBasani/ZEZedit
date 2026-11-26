"""Stage 6 tests: Multi-Destination Social Publishing Execution, Idempotency, Connectors & Security."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import AppError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.main import create_app
from app.social.config import SocialSubsystemConfig
from app.social.crypto import SocialCredentialCipher
from app.social.publishing.base import PublishContext
from app.social.publishing.coordinator import MultiPublishCoordinator
from app.social.publishing.errors import PublishingPlatformError
from app.social.publishing.facebook import FacebookPublishingConnector
from app.social.publishing.instagram import InstagramPublishingConnector
from app.social.publishing.schemas import MultiPublishSubmitRequest
from app.social.publishing.storage import ScopedMediaDeliveryManager, resolve_safe_export_file
from app.social.publishing.youtube import YouTubePublishingConnector

TEST_FERNET_KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="


def _make_app(
    storage: StorageLayout,
    *,
    social_enabled: bool = True,
    public_base_url: str = "http://127.0.0.1:8000",
):
    settings = Settings(
        storage_root=storage.root,
        social_publishing_enabled=social_enabled,
        social_encryption_key=TEST_FERNET_KEY,
        social_public_base_url=public_base_url,
        social_google_client_id="goog_cid",
        social_google_client_secret="goog_csec",
        environment="test",
    )
    return create_app(settings), settings


def _seed_publish_ready_state(
    storage: StorageLayout,
    *,
    owner_key: str = "alice",
    yt_expired: bool = False,
):
    app, settings = _make_app(storage)
    with TestClient(app) as client:
        pid = client.post("/api/v1/projects", json={"name": "Stage 6 Publish Project"}).json()["id"]

    # Create a real dummy MP4 inside storage_root/exports
    exports_dir = storage.root / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)
    video_path = exports_dir / "stage6_clip.mp4"
    video_path.write_bytes(b"FAKE_MP4_DATA_" * 1000)

    exp_id = "exp_s6_1"
    cfg = SocialSubsystemConfig.from_settings(settings)
    cipher = SocialCredentialCipher(cfg)
    now_iso = datetime.now(timezone.utc).isoformat()
    exp_time = (
        (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
        if yt_expired
        else (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    )

    with sqlite_session(storage.db_file) as conn:
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, original_filename, storage_path, availability_status, created_at, updated_at)
            VALUES ('med_s6', ?, 'src.mp4', 'raw/src.mp4', 'online', ?, ?)
            """,
            (pid, now_iso, now_iso),
        )
        conn.execute(
            """
            INSERT INTO exports (
                id, project_id, media_asset_id, title, export_preset, target_aspect_ratio,
                target_width, target_height, video_codec, audio_codec, pixel_fmt, fps, crf,
                audio_bitrate, caption_config_json, audio_config_json, output_path, output_filename,
                file_size_bytes, duration_seconds, status, validation_status, validation_details_json, created_at
            ) VALUES (
                ?, ?, 'med_s6', 'Coffee Pour-Over Short', 'shorts_9_16', '9:16',
                1080, 1920, 'libx264', 'aac', 'yuv420p', 30.0, 23,
                '128k', '{}', '{}', 'exports/stage6_clip.mp4', 'stage6_clip.mp4', ?, 15.0,
                'completed', 'valid', '{}', ?
            )
            """,
            (exp_id, pid, video_path.stat().st_size, now_iso),
        )

        # Insert YouTube and Facebook accounts for owner_key
        yt_enc = cipher.encrypt("yt_access_tok", account_id="acc_yt_1", platform="youtube")
        yt_ref = cipher.encrypt("yt_refresh_tok", account_id="acc_yt_1", platform="youtube")
        fb_enc = cipher.encrypt("fb_page_tok", account_id="acc_fb_1", platform="facebook")
        conn.execute(
            """
            INSERT INTO social_accounts (
                id, owner_key, platform, account_name, account_id, account_type,
                scopes_json, access_token_enc, refresh_token_enc, token_expires_at,
                created_at, updated_at
            ) VALUES (
                'acc_yt_1', ?, 'youtube', 'Zez Coffee Channel', 'UC_12345', 'youtube_channel',
                '["https://www.googleapis.com/auth/youtube.upload"]', ?, ?, ?, ?, ?
            )
            """,
            (owner_key, yt_enc, yt_ref, exp_time, now_iso, now_iso),
        )
        conn.execute(
            """
            INSERT INTO social_accounts (
                id, owner_key, platform, account_name, account_id, account_type,
                scopes_json, access_token_enc, refresh_token_enc, token_expires_at,
                created_at, updated_at
            ) VALUES (
                'acc_fb_1', ?, 'facebook', 'Zez Coffee Page', 'PAGE_987', 'page',
                '["pages_manage_posts"]', ?, NULL, ?, ?, ?
            )
            """,
            (owner_key, fb_enc, (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(), now_iso, now_iso),
        )

    # Generate clean Stage 4 metadata & Stage 5 review for youtube and facebook
    with TestClient(app) as client:
        gen = client.post(
            "/api/v1/social/metadata/generate",
            headers={"X-ZezEdit-Owner": owner_key},
            json={"project_id": pid, "export_id": exp_id, "platforms": ["youtube", "facebook"]},
        )
        assert gen.status_code == 200
        # Acknowledge any limited-evidence warning if present
        for plat in ("youtube", "facebook"):
            client.post(
                f"/api/v1/social/metadata/{exp_id}/{plat}/acknowledge",
                headers={"X-ZezEdit-Owner": owner_key},
                json={"project_id": pid, "acknowledged": True},
            )

    return settings, pid, exp_id, video_path


def test_youtube_connector_resumable_upload_poll_and_timeout(tmp_path: Path):
    vid = tmp_path / "yt.mp4"
    vid.write_bytes(b"A" * (600 * 1024))  # 600 KB -> 2 chunks at 300 KB
    poll_calls = {"n": 0}

    def _handler(req: httpx.Request) -> httpx.Response:
        if "uploadType=resumable" in str(req.url):
            return httpx.Response(200, headers={"Location": "https://upload.youtube.test/session/abc"})
        if str(req.url) == "https://upload.youtube.test/session/abc":
            cr = req.headers.get("Content-Range", "")
            if cr.startswith("bytes 0-"):
                return httpx.Response(308)
            return httpx.Response(200, json={"id": "yt_vid_999"})
        if "googleapis.com/youtube/v3/videos" in str(req.url):
            poll_calls["n"] += 1
            proc_status = "processing" if poll_calls["n"] == 1 else "succeeded"
            return httpx.Response(
                200,
                json={"items": [{"status": {"uploadStatus": "uploaded"}, "processingDetails": {"processingStatus": proc_status}}]},
            )
        return httpx.Response(404)

    conn = YouTubePublishingConnector(http_client=httpx.Client(transport=httpx.MockTransport(_handler)))
    ctx = PublishContext(
        job_id="j1",
        request_id="r1",
        owner_key="alice",
        account_id="acc_yt_1",
        account_external_id="UC_123",
        account_type="youtube_channel",
        scopes=["https://www.googleapis.com/auth/youtube.upload"],
        access_token="tok",
        video_file=vid,
        file_size_bytes=vid.stat().st_size,
        metadata={"title": "Test Short", "description": "Desc", "hashtags": ["#coffee"]},
        privacy_status="unlisted",
        chunk_size_bytes=300 * 1024,
        poll_interval_seconds=0.0,
    )
    conn.validate_capabilities(ctx)
    conn.validate_metadata(ctx)
    sid = conn.init_upload(ctx)
    mid = conn.execute_upload(ctx, sid)
    res = conn.complete_publication(ctx, sid, mid)
    assert res.status == "published"
    assert res.published_url == "https://www.youtube.com/watch?v=yt_vid_999"
    assert poll_calls["n"] == 2

    # Final chunk timeout -> outcome_unknown (never blindly retries!)
    def _timeout_final(req: httpx.Request) -> httpx.Response:
        if "uploadType=resumable" in str(req.url):
            return httpx.Response(200, headers={"Location": "https://upload.youtube.test/session/xyz"})
        raise httpx.ReadTimeout("timeout on final chunk")

    conn_to = YouTubePublishingConnector(http_client=httpx.Client(transport=httpx.MockTransport(_timeout_final)))
    ctx_small = PublishContext(**{**ctx.__dict__, "chunk_size_bytes": 1024 * 1024})
    sid2 = conn_to.init_upload(ctx_small)
    with pytest.raises(PublishingPlatformError) as exc_info:
        conn_to.execute_upload(ctx_small, sid2)
    assert exc_info.value.category == "outcome_unknown"
    assert exc_info.value.retry_strategy == "reconcile_remote_status_first"


def test_instagram_and_facebook_connectors_and_error_mapping(tmp_path: Path):
    vid = tmp_path / "reel.mp4"
    vid.write_bytes(b"REEL_BYTES" * 100)

    # Instagram connector happy path
    ig_polls = {"n": 0}

    def _ig_handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if url.endswith("/ig_123/media"):
            return httpx.Response(200, json={"id": "cont_555"})
        if "cont_555" in url:
            ig_polls["n"] += 1
            return httpx.Response(200, json={"status_code": "IN_PROGRESS" if ig_polls["n"] == 1 else "FINISHED"})
        if url.endswith("/ig_123/media_publish"):
            return httpx.Response(200, json={"id": "ig_media_777"})
        if "ig_media_777" in url:
            return httpx.Response(200, json={"id": "ig_media_777", "permalink": "https://www.instagram.com/reel/ABC/"})
        return httpx.Response(404)

    ig_conn = InstagramPublishingConnector(http_client=httpx.Client(transport=httpx.MockTransport(_ig_handler)))
    ig_ctx = PublishContext(
        job_id="j_ig",
        request_id="r_ig",
        owner_key="alice",
        account_id="acc_ig",
        account_external_id="ig_123",
        account_type="business",
        scopes=["instagram_content_publish"],
        access_token="ig_tok",
        video_file=vid,
        file_size_bytes=vid.stat().st_size,
        metadata={"caption": "Pour-over coffee", "hashtags": ["#coffee"]},
        privacy_status="public",
        media_url="https://cdn.zezedit.test/api/v1/social/media-delivery/tok123",
    )
    ig_conn.validate_capabilities(ig_ctx)
    ig_sid = ig_conn.init_upload(ig_ctx)
    ig_mid = ig_conn.execute_upload(ig_ctx, ig_sid)
    ig_res = ig_conn.complete_publication(ig_ctx, ig_sid, ig_mid)
    assert ig_res.status == "published"
    assert ig_res.published_url == "https://www.instagram.com/reel/ABC/"

    # Personal IG account rejected
    ig_personal = PublishContext(**{**ig_ctx.__dict__, "account_type": "personal"})
    with pytest.raises(PublishingPlatformError) as exc_ig:
        ig_conn.validate_capabilities(ig_personal)
    assert exc_ig.value.code == "IG_PERSONAL_ACCOUNT_UNSUPPORTED"

    # Facebook connector 3-phase flow + OAuth scheme check on rupload
    saw_oauth_header = {"ok": False}

    def _fb_handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if "/video_reels" in url and "start" in req.content.decode():
            return httpx.Response(200, json={"video_id": "fb_vid_1", "upload_url": "https://rupload.facebook.com/video-upload/v21.0/fb_vid_1"})
        if "rupload.facebook.com" in url:
            saw_oauth_header["ok"] = req.headers.get("Authorization") == "OAuth fb_tok"
            return httpx.Response(200, json={"success": True})
        if "/video_reels" in url and "finish" in req.content.decode():
            return httpx.Response(200, json={"success": True, "post_id": "fb_post_1"})
        if "fb_vid_1" in url:
            return httpx.Response(200, json={"permalink_url": "/reel/fb_vid_1"})
        return httpx.Response(404)

    fb_conn = FacebookPublishingConnector(http_client=httpx.Client(transport=httpx.MockTransport(_fb_handler)))
    fb_ctx = PublishContext(
        job_id="j_fb",
        request_id="r_fb",
        owner_key="alice",
        account_id="acc_fb",
        account_external_id="page_1",
        account_type="page",
        scopes=["pages_manage_posts"],
        access_token="fb_tok",
        video_file=vid,
        file_size_bytes=vid.stat().st_size,
        metadata={"description": "FB coffee reel", "hashtags": ["#coffee"]},
        privacy_status="public",
    )
    fb_sid = fb_conn.init_upload(fb_ctx)
    fb_mid = fb_conn.execute_upload(fb_ctx, fb_sid)
    fb_res = fb_conn.complete_publication(fb_ctx, fb_sid, fb_mid)
    assert saw_oauth_header["ok"] is True
    assert fb_res.published_url == "https://www.facebook.com/reel/fb_vid_1"


def test_multi_destination_partial_success_idempotency_retry_reconcile_and_recovery(isolated_storage: StorageLayout):
    settings, pid, exp_id, _ = _seed_publish_ready_state(isolated_storage, owner_key="alice", yt_expired=True)

    fb_should_fail = {"flag": True}
    yt_upload_count = {"n": 0}

    def _mock_transport(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        # Token refresh for expired YouTube token
        if "oauth2.googleapis.com/token" in url:
            return httpx.Response(200, json={"access_token": "yt_fresh_tok", "expires_in": 3600})
        if "uploadType=resumable" in url:
            return httpx.Response(200, headers={"Location": "https://upload.youtube.test/s1"})
        if url == "https://upload.youtube.test/s1":
            yt_upload_count["n"] += 1
            return httpx.Response(200, json={"id": "yt_ok_1"})
        if "googleapis.com/youtube/v3/videos" in url:
            return httpx.Response(200, json={"items": [{"status": {"uploadStatus": "processed"}, "processingDetails": {"processingStatus": "succeeded"}}]})
        if "/video_reels" in url and "start" in req.content.decode():
            if fb_should_fail["flag"]:
                return httpx.Response(429, text="rate limited")
            return httpx.Response(200, json={"video_id": "fb_ok_1", "upload_url": "https://rupload.facebook.com/v21.0/fb_ok_1"})
        if "rupload.facebook.com" in url:
            return httpx.Response(200, json={"success": True})
        if "/video_reels" in url and "finish" in req.content.decode():
            return httpx.Response(200, json={"success": True, "post_id": "fb_post_99"})
        if "fb_ok_1" in url:
            return httpx.Response(200, json={"permalink_url": "https://www.facebook.com/reel/fb_ok_1"})
        return httpx.Response(404)

    http_client = httpx.Client(transport=httpx.MockTransport(_mock_transport))
    coord = MultiPublishCoordinator(settings, isolated_storage.db_file, http_client=http_client)

    submit_req = MultiPublishSubmitRequest(
        project_id=pid,
        export_id=exp_id,
        selected_account_ids=["acc_yt_1", "acc_fb_1"],
        idempotency_key="idem_key_123456",
        confirmed_by_user=True,
        privacy_settings={"acc_yt_1": "unlisted"},
        acknowledged_warnings=True,
    )
    parent1 = coord.submit_publish_request(submit_req, owner_key="alice", run_async=False)
    # Duplicate submission with same idempotency_key returns exact same request
    parent_dup = coord.submit_publish_request(submit_req, owner_key="alice", run_async=False)
    assert parent_dup.id == parent1.id
    assert len(parent1.jobs) == 2

    # Execute jobs synchronously
    after_exec = coord.execute_request_jobs(parent1.id, owner_key="alice")
    yt_job = next(j for j in after_exec.jobs if j.platform == "youtube")
    fb_job = next(j for j in after_exec.jobs if j.platform == "facebook")
    assert yt_job.status == "published"
    assert yt_job.published_url == "https://www.youtube.com/watch?v=yt_ok_1"
    assert yt_upload_count["n"] == 1
    assert fb_job.status == "failed"
    assert fb_job.error_category == "rate_limited"
    assert after_exec.overall_status == "requires_user_action"

    # Concurrent claim on already-published job fails safely
    assert coord.repo.claim_job(job_id=yt_job.id, worker_token="wrk_dup") is False

    # Retry ONLY the failed Facebook job -> succeeds without repeating YouTube!
    fb_should_fail["flag"] = False
    retried_fb = coord.retry_job(fb_job.id, owner_key="alice", run_async=False)
    assert retried_fb.status == "published"
    assert yt_upload_count["n"] == 1  # YouTube was NOT repeated!

    final_parent = coord.repo.get_request(request_id=parent1.id, owner_key="alice")
    assert final_parent is not None and final_parent.overall_status == "published"


def test_security_path_traversal_media_tokens_isolation_and_feature_flag(isolated_storage: StorageLayout):
    settings, pid, exp_id, _ = _seed_publish_ready_state(isolated_storage, owner_key="alice")

    # 1. Path traversal rejected
    with pytest.raises(ValidationError):
        resolve_safe_export_file(storage_root=isolated_storage.root, output_path="../../etc/passwd")

    # 2. Scoped media delivery requires HTTPS public base URL
    cfg_local = SocialSubsystemConfig.from_settings(settings)
    mgr_local = ScopedMediaDeliveryManager(settings, cfg_local, isolated_storage.db_file)
    with pytest.raises(AppError) as exc_local:
        mgr_local.issue_media_url(owner_key="alice", export_id=exp_id, job_id="j_missing")
    assert exc_local.value.code == "MISSING_PUBLIC_HTTPS_MEDIA_DELIVERY"

    # 3. With HTTPS base URL, signed token works until revoked/expired
    app_https, settings_https = _make_app(
        isolated_storage, social_enabled=True, public_base_url="https://media.zezedit.example"
    )
    mgr_https = ScopedMediaDeliveryManager(
        settings_https, SocialSubsystemConfig.from_settings(settings_https), isolated_storage.db_file
    )
    # Create dummy parent/job for FK
    coord = MultiPublishCoordinator(settings_https, isolated_storage.db_file)
    parent = coord.submit_publish_request(
        MultiPublishSubmitRequest(
            project_id=pid,
            export_id=exp_id,
            selected_account_ids=["acc_yt_1"],
            idempotency_key="idem_sec_123456",
            confirmed_by_user=True,
            acknowledged_warnings=True,
        ),
        owner_key="alice",
        run_async=False,
    )
    job_id = parent.jobs[0].id
    _, url = mgr_https.issue_media_url(owner_key="alice", export_id=exp_id, job_id=job_id)
    raw_token = url.rsplit("/", 1)[-1]

    with TestClient(app_https) as client:
        # Valid fetch streams video
        dl = client.get(f"/api/v1/social/media-delivery/{raw_token}")
        assert dl.status_code == 200
        assert dl.content.startswith(b"FAKE_MP4_DATA_")

        # Revoke -> 403
        mgr_https.revoke_for_job(job_id)
        dl_revoked = client.get(f"/api/v1/social/media-delivery/{raw_token}")
        assert dl_revoked.status_code == 403

        # Cross-user isolation: Bob cannot see Alice's publish request
        bob_res = client.get(
            f"/api/v1/social/publishing/requests/{parent.id}",
            headers={"X-ZezEdit-Owner": "bob"},
        )
        assert bob_res.status_code == 404

        # Safe cancel on queued job
        cancel_res = client.post(
            f"/api/v1/social/publishing/jobs/{job_id}/cancel",
            headers={"X-ZezEdit-Owner": "alice"},
        )
        assert cancel_res.status_code == 200
        assert cancel_res.json()["status"] == "cancelled"

    # 4. Feature flag disabled -> 404
    app_off, _ = _make_app(isolated_storage, social_enabled=False)
    with TestClient(app_off) as client_off:
        assert client_off.get(f"/api/v1/social/publishing/requests/{parent.id}").status_code == 404
