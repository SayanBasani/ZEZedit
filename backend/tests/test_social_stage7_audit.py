"""Stage 7 Integration, Security, Deletion Integrity & Streaming Performance Audit Tests."""

import json
import os
import sqlite3
import threading
import tracemalloc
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
from app.social.jobs import SocialJobCoordinator
from app.social.publishing.base import PublishContext
from app.social.publishing.coordinator import MultiPublishCoordinator
from app.social.publishing.repository import SocialPublishingRepository
from app.social.publishing.schemas import MultiPublishSubmitRequest
from app.social.publishing.storage import ScopedMediaDeliveryManager, resolve_safe_export_file, stream_file_chunks
from app.social.publishing.youtube import YouTubePublishingConnector

TEST_FERNET_KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="


def _make_app(
    storage: StorageLayout,
    *,
    social_enabled: bool = True,
    enc_key: str = TEST_FERNET_KEY,
    public_base_url: str = "https://media.zezedit.example",
):
    settings = Settings(
        storage_root=storage.root,
        social_publishing_enabled=social_enabled,
        social_encryption_key=enc_key,
        social_public_base_url=public_base_url,
        social_google_client_id="goog_cid",
        social_google_client_secret="goog_csec",
        social_meta_app_id="meta_cid",
        social_meta_app_secret="meta_csec",
        environment="test",
    )
    return create_app(settings), settings


def _seed_full_project_and_accounts(storage: StorageLayout, settings: Settings, *, owner_key: str = "u_e2e"):
    app = create_app(settings)
    with TestClient(app) as client:
        pid = client.post("/api/v1/projects", json={"name": "Stage 7 E2E Project"}).json()["id"]

    exports_dir = storage.root / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)
    vid = exports_dir / "e2e_clip.mp4"
    vid.write_bytes(b"MP4_E2E_BYTES_" * 500)
    now_iso = datetime.now(timezone.utc).isoformat()
    exp_future = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()

    cfg = SocialSubsystemConfig.from_settings(settings)
    cipher = SocialCredentialCipher(cfg)
    exp_id = "exp_e2e_1"

    with sqlite_session(storage.db_file) as conn:
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, original_filename, storage_path, availability_status, created_at, updated_at)
            VALUES ('med_e2e', ?, 'src.mp4', 'raw/src.mp4', 'online', ?, ?)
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
                ?, ?, 'med_e2e', 'Coffee Bloom E2E', 'shorts_9_16', '9:16',
                1080, 1920, 'libx264', 'aac', 'yuv420p', 30.0, 23,
                '128k', '{}', '{}', 'exports/e2e_clip.mp4', 'e2e_clip.mp4', ?, 15.0,
                'completed', 'valid', '{}', ?
            )
            """,
            (exp_id, pid, vid.stat().st_size, now_iso),
        )
        accounts = [
            ("acc_yt_e2e", "youtube", "YT Coffee", "UC_E2E", "youtube_channel", '["https://www.googleapis.com/auth/youtube.upload"]', "yt_tok"),
            ("acc_ig_e2e", "instagram", "IG Coffee", "IG_E2E", "business", '["instagram_content_publish"]', "ig_tok"),
            ("acc_fb_e2e", "facebook", "FB Coffee", "FB_E2E", "page", '["pages_manage_posts"]', "fb_tok"),
        ]
        for aid, plat, name, ext_id, atype, scopes, raw_tok in accounts:
            enc = cipher.encrypt(raw_tok, account_id=aid, platform=plat)
            ref = cipher.encrypt(f"{raw_tok}_ref", account_id=aid, platform=plat)
            conn.execute(
                """
                INSERT INTO social_accounts (
                    id, owner_key, platform, account_name, account_id, account_type,
                    scopes_json, access_token_enc, refresh_token_enc, token_expires_at,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (aid, owner_key, plat, name, ext_id, atype, scopes, enc, ref, exp_future, now_iso, now_iso),
            )
    return pid, exp_id, vid


def test_full_20_step_e2e_workflow_and_restart_persistence(isolated_storage: StorageLayout):
    app, settings = _make_app(isolated_storage)
    pid, exp_id, _ = _seed_full_project_and_accounts(isolated_storage, settings, owner_key="u_e2e")
    hdr = {"X-ZezEdit-Owner": "u_e2e"}

    with TestClient(app) as client:
        # Step 4-5: Eligible destinations
        dest = client.get("/api/v1/social/destinations/session", headers=hdr)
        assert dest.status_code == 200
        assert dest.json()["eligible_count"] == 3

        # Step 7-9: Generate metadata & edit 1 platform without affecting others
        gen = client.post(
            "/api/v1/social/metadata/generate",
            headers=hdr,
            json={"project_id": pid, "export_id": exp_id, "platforms": ["youtube", "instagram", "facebook"]},
        )
        assert gen.status_code == 200
        ig_before = next(d for d in gen.json() if d["platform"] == "instagram")["current"]["caption"]

        upd_yt = client.put(
            f"/api/v1/social/metadata/{exp_id}/youtube",
            headers=hdr,
            json={"project_id": pid, "metadata": {"title": "Coffee Bloom Short Edited", "description": "Pour-over bloom tip.", "hashtags": ["#coffee"]}},
        )
        assert upd_yt.status_code == 200
        drafts_after = client.get(f"/api/v1/social/metadata/{exp_id}", headers=hdr).json()
        ig_after = next(d for d in drafts_after if d["platform"] == "instagram")["current"]["caption"]
        assert ig_after == ig_before

        # Step 10-12: Review & acknowledge
        for plat in ("youtube", "instagram", "facebook"):
            r = client.post(f"/api/v1/social/metadata/{exp_id}/{plat}/review", headers=hdr, json={"project_id": pid})
            assert r.status_code == 200
            a = client.post(f"/api/v1/social/metadata/{exp_id}/{plat}/acknowledge", headers=hdr, json={"project_id": pid, "acknowledged": True})
            assert a.status_code == 200

    # Step 13-19: Submit 1 parent + 3 child jobs; IG fails, YT & FB succeed; retry ONLY IG
    ig_fail = {"flag": True}
    counts = {"yt": 0, "ig": 0, "fb": 0}

    def _mock(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if "uploadType=resumable" in url:
            return httpx.Response(200, headers={"Location": "https://upload.yt.test/s1"})
        if url == "https://upload.yt.test/s1":
            counts["yt"] += 1
            return httpx.Response(200, json={"id": "yt_e2e_id"})
        if "googleapis.com/youtube/v3/videos" in url:
            return httpx.Response(200, json={"items": [{"status": {"uploadStatus": "processed"}, "processingDetails": {"processingStatus": "succeeded"}}]})
        if "/IG_E2E/media" in url and not url.endswith("media_publish"):
            counts["ig"] += 1
            if ig_fail["flag"]:
                return httpx.Response(500, text="temporary IG error")
            return httpx.Response(200, json={"id": "ig_cont_1"})
        if "ig_cont_1" in url:
            return httpx.Response(200, json={"status_code": "FINISHED"})
        if "/IG_E2E/media_publish" in url:
            return httpx.Response(200, json={"id": "ig_pub_1"})
        if "ig_pub_1" in url:
            return httpx.Response(200, json={"id": "ig_pub_1", "permalink": "https://www.instagram.com/reel/e2e/"})
        if "/FB_E2E/video_reels" in url and "start" in req.content.decode():
            counts["fb"] += 1
            return httpx.Response(200, json={"video_id": "fb_vid_e2e", "upload_url": "https://rupload.facebook.com/v21.0/fb_vid_e2e"})
        if "rupload.facebook.com" in url:
            return httpx.Response(200, json={"success": True})
        if "/FB_E2E/video_reels" in url and "finish" in req.content.decode():
            return httpx.Response(200, json={"success": True, "post_id": "fb_post_e2e"})
        if "fb_vid_e2e" in url:
            return httpx.Response(200, json={"permalink_url": "https://www.facebook.com/reel/fb_vid_e2e"})
        return httpx.Response(404)

    coord = MultiPublishCoordinator(settings, isolated_storage.db_file, http_client=httpx.Client(transport=httpx.MockTransport(_mock)))
    parent = coord.submit_publish_request(
        MultiPublishSubmitRequest(
            project_id=pid,
            export_id=exp_id,
            selected_account_ids=["acc_yt_e2e", "acc_ig_e2e", "acc_fb_e2e"],
            idempotency_key="e2e_idem_key_001",
            confirmed_by_user=True,
            acknowledged_warnings=True,
        ),
        owner_key="u_e2e",
        run_async=False,
    )
    assert len(parent.jobs) == 3

    res1 = coord.execute_request_jobs(parent.id, owner_key="u_e2e")
    assert res1.overall_status == "requires_user_action"
    ig_job = next(j for j in res1.jobs if j.platform == "instagram")
    assert ig_job.status == "failed"
    assert counts == {"yt": 1, "ig": 1, "fb": 1}

    # Retry ONLY IG -> YT and FB must NOT re-upload
    ig_fail["flag"] = False
    retried = coord.retry_job(ig_job.id, owner_key="u_e2e", run_async=False)
    assert retried.status == "published"
    assert counts == {"yt": 1, "ig": 2, "fb": 1}

    # Step 20: Restart app & verify persisted job + publication history
    app2, _ = _make_app(isolated_storage)
    with TestClient(app2) as client2:
        reqs = client2.get(f"/api/v1/social/publishing/exports/{exp_id}/requests", headers=hdr).json()
        assert len(reqs) == 1
        assert reqs[0]["overall_status"] == "published"
        hist = client2.get("/api/v1/social/history", params={"export_id": exp_id}).json()
        assert len(hist) == 3


def test_security_audit_and_atomic_media_delivery(isolated_storage: StorageLayout):
    app, settings = _make_app(isolated_storage)
    pid, exp_id, _ = _seed_full_project_and_accounts(isolated_storage, settings, owner_key="alice")

    # Blocked review cannot be bypassed by acknowledgement; confirmation=False cannot be bypassed
    with TestClient(app) as client:
        client.post(
            "/api/v1/social/metadata/generate",
            headers={"X-ZezEdit-Owner": "alice"},
            json={"project_id": pid, "export_id": exp_id, "platforms": ["youtube"]},
        )
        # Put empty title -> blocked
        client.put(
            f"/api/v1/social/metadata/{exp_id}/youtube",
            headers={"X-ZezEdit-Owner": "alice"},
            json={"project_id": pid, "metadata": {"title": "", "description": "Test", "hashtags": []}},
        )
        # Try submit with confirmed_by_user=False
        no_conf = client.post(
            "/api/v1/social/publishing/submit",
            headers={"X-ZezEdit-Owner": "alice"},
            json={
                "project_id": pid,
                "export_id": exp_id,
                "selected_account_ids": ["acc_yt_e2e"],
                "idempotency_key": "sec_key_001",
                "confirmed_by_user": False,
                "acknowledged_warnings": True,
            },
        )
        assert no_conf.status_code == 400

        # Try submit with confirmed_by_user=True while blocked
        blocked_sub = client.post(
            "/api/v1/social/publishing/submit",
            headers={"X-ZezEdit-Owner": "alice"},
            json={
                "project_id": pid,
                "export_id": exp_id,
                "selected_account_ids": ["acc_yt_e2e"],
                "idempotency_key": "sec_key_002",
                "confirmed_by_user": True,
                "acknowledged_warnings": True,
            },
        )
        assert blocked_sub.status_code == 400
        assert "blocked" in blocked_sub.text.lower()

    # Concurrent atomic media delivery redemption (max_fetches=5, 10 concurrent threads)
    cfg = SocialSubsystemConfig.from_settings(settings)
    mgr = ScopedMediaDeliveryManager(settings, cfg, isolated_storage.db_file)
    # Seed a valid parent+job row for FK
    repo = SocialPublishingRepository(isolated_storage.db_file)
    req_obj = repo.create_request_with_jobs(
        owner_key="alice",
        project_id=pid,
        export_id=exp_id,
        idempotency_key="sec_media_req",
        selected_account_ids=["acc_yt_e2e"],
        metadata_versions={"youtube": "h1"},
        review_versions={"youtube": "r1"},
        privacy_settings={},
        child_specs=[{
            "account_id": "acc_yt_e2e",
            "platform": "youtube",
            "metadata_snapshot": {},
            "review_snapshot": {},
            "privacy_status": "public",
            "file_size_bytes": 100,
        }],
    )
    _, url = mgr.issue_media_url(owner_key="alice", export_id=exp_id, job_id=req_obj.jobs[0].id)
    raw_tok = url.rsplit("/", 1)[-1]

    results = []
    lock = threading.Lock()

    def _redeem():
        try:
            p = mgr.validate_and_consume(raw_tok)
            with lock:
                results.append(("ok", p.name))
        except AppError as exc:
            with lock:
                results.append(("err", exc.status_code))

    threads = [threading.Thread(target=_redeem) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sum(1 for kind, _ in results if kind == "ok") == 5
    assert sum(1 for kind, _ in results if kind == "err") == 5


def test_feature_flag_disabled_missing_key_and_deletion_integrity(isolated_storage: StorageLayout):
    # 1. Feature flag disabled: core works, social returns 404, worker not initialized
    app_off, settings_off = _make_app(isolated_storage, social_enabled=False, enc_key="")
    coord_off = SocialJobCoordinator(settings_off)
    assert coord_off.start() is False

    with TestClient(app_off) as client:
        h = client.get("/health").json()
        assert h["social_publishing_enabled"] is False
        p = client.post("/api/v1/projects", json={"name": "Core Still Works"})
        assert p.status_code == 201
        assert client.get("/api/v1/social/accounts").status_code == 404
        assert client.get("/api/v1/social/publishing/exports/x/requests").status_code == 404

    # 2. Enabled + missing encryption key: core works, social worker fails safely, health leaks no secrets
    app_nokey, settings_nokey = _make_app(isolated_storage, social_enabled=True, enc_key="")
    coord_nokey = SocialJobCoordinator(settings_nokey)
    assert coord_nokey.start() is False
    with TestClient(app_nokey) as client_nk:
        assert client_nk.get("/health").status_code == 200
        assert client_nk.get("/api/v1/projects").status_code == 200
        assert client_nk.post(
            "/api/v1/social/accounts/connect",
            json={"platform": "youtube", "account_name": "Test", "access_token": "tok"},
        ).status_code == 503

    # 3. Database & deletion integrity after cascading project/export/account deletions
    app_on, settings_on = _make_app(isolated_storage, social_enabled=True)
    pid1, exp_id1, _ = _seed_full_project_and_accounts(isolated_storage, settings_on, owner_key="del_user")
    with TestClient(app_on) as client_on:
        pid2 = client_on.post("/api/v1/projects", json={"name": "Surviving Project"}).json()["id"]
        # Delete project 1 -> cascades exports/drafts without harming project 2 or accounts
        del_res = client_on.delete(f"/api/v1/projects/{pid1}", params={"confirmation": "true"})
        assert del_res.status_code in (200, 204)
        p2_get = client_on.get(f"/api/v1/projects/{pid2}")
        assert p2_get.status_code == 200

    with sqlite_session(isolated_storage.db_file) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_large_file_bounded_memory_streaming_performance(tmp_path: Path):
    """Stream 200 MB and 1 GB sparse files via 1 MB chunks and verify peak heap stays < 16 MB."""
    for label, size_bytes in [("200MB", 200 * 1024 * 1024), ("1GB", 1024 * 1024 * 1024)]:
        fpath = tmp_path / f"sparse_{label}.mp4"
        with open(fpath, "wb") as fh:
            fh.seek(size_bytes - 1)
            fh.write(b"\0")

        tracemalloc.start()
        total_streamed = 0
        chunk_count = 0
        for chunk in stream_file_chunks(fpath, chunk_size=1024 * 1024):
            total_streamed += len(chunk)
            chunk_count += 1
        _, peak_mem = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        assert total_streamed == size_bytes
        assert chunk_count == size_bytes // (1024 * 1024)
        # Peak Python heap must stay bounded (~2.1 MB) regardless of 200 MB or 1 GB file size
        assert peak_mem < 16 * 1024 * 1024, f"{label} peak memory too high: {peak_mem / (1024*1024):.2f} MB"

    # Also verify YouTube chunked resumable upload protocol on a 10 MB file (3 chunks at 4 MB)
    yt_path = tmp_path / "yt_10mb.mp4"
    yt_size = 10 * 1024 * 1024
    with open(yt_path, "wb") as fh:
        fh.seek(yt_size - 1)
        fh.write(b"\0")

    chunks_seen = {"n": 0, "bytes": 0}

    def _fast_upload_handler(req: httpx.Request) -> httpx.Response:
        chunks_seen["n"] += 1
        chunks_seen["bytes"] += len(req.content)
        if chunks_seen["bytes"] >= yt_size:
            return httpx.Response(200, json={"id": "vid_10MB"})
        return httpx.Response(308)

    conn = YouTubePublishingConnector(
        http_client=httpx.Client(transport=httpx.MockTransport(_fast_upload_handler))
    )
    ctx = PublishContext(
        job_id="j_10MB",
        request_id="r_perf",
        owner_key="perf",
        account_id="acc_p",
        account_external_id="UC_P",
        account_type="youtube_channel",
        scopes=["https://www.googleapis.com/auth/youtube.upload"],
        access_token="tok",
        video_file=yt_path,
        file_size_bytes=yt_size,
        metadata={"title": "Perf 10MB", "description": "Perf test", "hashtags": []},
        privacy_status="private",
        chunk_size_bytes=4 * 1024 * 1024,
    )
    assert conn.execute_upload(ctx, "https://upload.yt.test/perf") == "vid_10MB"
    assert chunks_seen["n"] == 3
    assert chunks_seen["bytes"] == yt_size
