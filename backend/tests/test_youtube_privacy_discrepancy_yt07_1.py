"""YT-07.1 YouTube Privacy Safeguards, Retry/Recovery Preservation & Mismatch Reconciliation Tests."""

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
from app.social.publishing.coordinator import MultiPublishCoordinator
from app.social.publishing.schemas import MultiPublishSubmitRequest
from app.social.publishing.sync import PublishStatusSynchronizer
from app.social.publishing.youtube import YouTubePublishingConnector


def _setup_isolated_env(tmp_path: Path) -> Tuple[Settings, Path, MultiPublishCoordinator, Path]:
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
    enc_tok = cipher.encrypt("tok_test_1", account_id="soc_yt_1", platform="youtube")

    exp_file = storage.exports / "exp_yt_1.mp4"
    exp_file.write_bytes(b"0" * 1024)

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
            "VALUES ('exp_yt_1', 'p1', 'm1', 'Test Export', '9:16', 'completed', 'exp_yt_1.mp4', 'exports/exp_yt_1.mp4', '2026-01-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO social_accounts (id, owner_key, platform, account_name, account_id, access_token_enc, created_at, updated_at) "
            "VALUES ('soc_yt_1', 'default', 'youtube', 'Test Ch', 'UC_TEST_1', ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
            (enc_tok,),
        )

    SocialMetadataService(settings, storage.db_file).generate_metadata(
        MetadataGenerateRequest(project_id="p1", export_id="exp_yt_1", platforms=["youtube"])
    )
    coord = MultiPublishCoordinator(settings, storage.db_file)
    return settings, storage.db_file, coord, exp_file


def test_private_upload_and_rejects_missing_confirmation(tmp_path: Path) -> None:
    settings, db_path, coord, _ = _setup_isolated_env(tmp_path)
    calls: List[Tuple[str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, str(req.url)))
        if req.method == "POST" and "uploadType=resumable" in str(req.url):
            body = json.loads(req.content)
            assert body["status"]["privacyStatus"] == "private"
            return httpx.Response(200, headers={"Location": "https://upload.yt/sess_priv"})
        if req.method == "PUT" and str(req.url) == "https://upload.yt/sess_priv":
            return httpx.Response(201, json={"id": "yt_priv_1"})
        if req.method == "GET" and "youtube/v3/videos" in str(req.url):
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "yt_priv_1",
                            "processingDetails": {"processingStatus": "succeeded"},
                            "status": {"uploadStatus": "processed", "privacyStatus": "private"},
                        }
                    ]
                },
            )
        return httpx.Response(404)

    coord_http = MultiPublishCoordinator(
        settings,
        db_path,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    # Explicit user confirmation is required
    with pytest.raises(ValidationError):
        coord_http.submit_publish_request(
            MultiPublishSubmitRequest(
                project_id="p1",
                export_id="exp_yt_1",
                selected_account_ids=["soc_yt_1"],
                idempotency_key="idem_no_confirm",
                confirmed_by_user=False,
                privacy_settings={},
            ),
            run_async=False,
        )

    # Omitting privacy_settings must default to 'private', never 'public'
    req = coord_http.submit_publish_request(
        MultiPublishSubmitRequest(
            project_id="p1",
            export_id="exp_yt_1",
            selected_account_ids=["soc_yt_1"],
            idempotency_key="idem_priv_ok",
            confirmed_by_user=True,
            privacy_settings={},
        ),
        run_async=False,
    )
    assert req.jobs[0].privacy_status == "private"

    coord_http.execute_request_jobs(req.id)
    done = coord_http.repo.get_job(job_id=req.jobs[0].id, owner_key="default")
    assert done is not None
    assert done.status == "published"
    assert done.privacy_status == "private"
    assert done.visibility_status == "private"
    assert done.sync_error is None
    assert not any(m in ("PUT", "PATCH") and "googleapis.com/youtube/v3/videos" in u for m, u in calls)


def test_retry_and_recovery_preserve_private_privacy(tmp_path: Path) -> None:
    settings, db_path, _, _ = _setup_isolated_env(tmp_path)
    state = {"phase": "fail_init", "init_privacies": []}

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if req.method == "POST" and "uploadType=resumable" in url:
            body = json.loads(req.content)
            state["init_privacies"].append(body["status"]["privacyStatus"])
            if state["phase"] == "fail_init":
                return httpx.Response(503, text="temporary unavailable")
            return httpx.Response(200, headers={"Location": "https://upload.yt/sess_retry"})
        if req.method == "PUT" and url == "https://upload.yt/sess_retry":
            if req.headers.get("Content-Range") == "bytes */1024":
                return httpx.Response(200, json={"id": "yt_rec_1"})
            return httpx.Response(201, json={"id": "yt_rec_1"})
        if req.method == "GET" and "youtube/v3/videos" in url:
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "yt_rec_1",
                            "processingDetails": {"processingStatus": "succeeded"},
                            "status": {"uploadStatus": "processed", "privacyStatus": "private"},
                        }
                    ]
                },
            )
        return httpx.Response(404)

    coord = MultiPublishCoordinator(
        settings,
        db_path,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    req = coord.submit_publish_request(
        MultiPublishSubmitRequest(
            project_id="p1",
            export_id="exp_yt_1",
            selected_account_ids=["soc_yt_1"],
            idempotency_key="idem_retry_priv",
            confirmed_by_user=True,
            privacy_settings={"soc_yt_1": "private"},
        ),
        run_async=False,
    )
    coord.execute_request_jobs(req.id)
    failed_job = coord.repo.get_job(job_id=req.jobs[0].id, owner_key="default")
    assert failed_job is not None
    assert failed_job.status == "failed"
    assert failed_job.privacy_status == "private"

    # Retry preserves private
    state["phase"] = "succeed"
    retried = coord.retry_job(failed_job.id)
    assert retried.status == "published"
    assert retried.privacy_status == "private"
    assert retried.visibility_status == "private"
    assert state["init_privacies"] == ["private", "private"]

    # Reconcile recovery path preserves private and uses read-only videos.list
    coord.repo.update_job_progress(
        job_id=failed_job.id,
        status="outcome_unknown",
        current_stage="outcome_unknown",
        remote_session_id="https://upload.yt/sess_retry",
        remote_media_id=None,
    )
    recovered = coord.reconcile_job(failed_job.id)
    assert recovered.status == "published"
    assert recovered.privacy_status == "private"
    assert recovered.visibility_status == "private"


def test_sync_reports_privacy_mismatch_without_mutating_remote_video(tmp_path: Path) -> None:
    settings, db_path, _, _ = _setup_isolated_env(tmp_path)
    mutating_calls: List[Tuple[str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if req.method in ("PUT", "PATCH", "DELETE") and "googleapis.com/youtube/v3/videos" in url:
            mutating_calls.append((req.method, url))
            return httpx.Response(500, text="mutation forbidden")
        if req.method == "POST" and "uploadType=resumable" in url:
            return httpx.Response(200, headers={"Location": "https://upload.yt/sess_m1"})
        if req.method == "PUT" and url == "https://upload.yt/sess_m1":
            return httpx.Response(201, json={"id": "yt_mismatch_1"})
        if req.method == "GET" and "youtube/v3/videos" in url:
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "yt_mismatch_1",
                            "processingDetails": {"processingStatus": "succeeded"},
                            "status": {"uploadStatus": "processed", "privacyStatus": "public"},
                        }
                    ]
                },
            )
        return httpx.Response(404)

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    coord = MultiPublishCoordinator(settings, db_path, http_client=http_client)
    req = coord.submit_publish_request(
        MultiPublishSubmitRequest(
            project_id="p1",
            export_id="exp_yt_1",
            selected_account_ids=["soc_yt_1"],
            idempotency_key="idem_mismatch_1",
            confirmed_by_user=True,
            privacy_settings={"soc_yt_1": "private"},
        ),
        run_async=False,
    )
    coord.execute_request_jobs(req.id)

    job = coord.repo.get_job(job_id=req.jobs[0].id, owner_key="default")
    assert job is not None
    assert job.privacy_status == "private"
    assert job.visibility_status == "public"
    assert job.sync_error is not None
    assert "Privacy mismatch" in job.sync_error

    # Synchronizer also surfaces mismatch without issuing any remote mutation
    syncer = PublishStatusSynchronizer(settings, db_path, http_client=http_client)
    sync_res = syncer.sync_job(job.id)
    assert sync_res.synced is False
    assert sync_res.job.visibility_status == "public"
    assert sync_res.job.sync_error is not None
    assert "Privacy mismatch" in sync_res.job.sync_error
    assert "Privacy mismatch" in (sync_res.message or "")
    assert mutating_calls == []


def test_no_unapproved_youtube_privacy_update_method_exists() -> None:
    connector = YouTubePublishingConnector()
    assert not hasattr(connector, "update_privacy")
    assert not hasattr(connector, "update_video_status")
    assert not hasattr(connector, "patch_video")
