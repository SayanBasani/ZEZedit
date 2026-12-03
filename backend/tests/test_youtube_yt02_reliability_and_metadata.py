"""YT-02 Regression & Reliability Tests for YouTube Upload, Privacy, Token Recovery, and Multilingual Metadata."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import AppError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.social.config import SocialSubsystemConfig
from app.social.crypto import SocialCredentialCipher
from app.social.metadata.generator import MetadataGenerator
from app.social.metadata.schemas import ClipEvidenceBundle
from app.social.metadata.validators import (
    compute_youtube_tags_serialized_length,
    validate_platform_metadata,
)
from app.social.oauth import SocialOAuthManager
from app.social.publishing.base import PublishContext
from app.social.publishing.errors import PublishingPlatformError
from app.social.publishing.youtube import YouTubePublishingConnector


def _make_settings(tmp_path: Path) -> Settings:
    storage = StorageLayout.from_root(tmp_path / "storage")
    storage.ensure_directories()
    migrations_dir = Path(__file__).resolve().parents[1] / "migrations"
    run_migrations(storage.db_file, migrations_dir)
    return Settings(
        environment="test",
        storage_root=storage.root,
        social_publishing_enabled=True,
        social_encryption_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        social_google_client_id="test_cid",
        social_google_client_secret="test_csec",
    )


def _ctx(tmp_path: Path, **overrides) -> PublishContext:
    vid = tmp_path / "clip.mp4"
    if not vid.exists():
        vid.write_bytes(b"0" * (600 * 1024))  # 600 KiB
    defaults = dict(
        job_id="spjob_yt02",
        request_id="spreq_yt02",
        owner_key="default",
        account_id="soc_yt02",
        account_external_id="UC_YT02",
        account_type="youtube_channel",
        scopes=["https://www.googleapis.com/auth/youtube.upload"],
        access_token="tok_valid",
        video_file=vid,
        file_size_bytes=vid.stat().st_size,
        metadata={"title": "Test Video", "description": "Test desc", "tags": ["Shorts"]},
        privacy_status="private",
        chunk_size_bytes=256 * 1024,
        poll_interval_seconds=0.0,
        max_poll_attempts=3,
    )
    defaults.update(overrides)
    return PublishContext(**defaults)


def test_resumable_upload_probes_range_and_resumes_from_confirmed_byte(tmp_path: Path) -> None:
    """When resuming an existing remote_session_id, execute_upload probes bytes */total and resumes at Range+1."""
    vid = tmp_path / "resume.mp4"
    vid.write_bytes(b"A" * (512 * 1024))  # 512 KiB
    sent_ranges = []

    def handler(req: httpx.Request) -> httpx.Response:
        cr = req.headers.get("Content-Range", "")
        sent_ranges.append((req.method, cr, len(req.content)))
        if cr == f"bytes */{512 * 1024}":
            return httpx.Response(308, headers={"Range": f"bytes=0-{256 * 1024 - 1}"})
        if cr == f"bytes {256 * 1024}-{512 * 1024 - 1}/{512 * 1024}":
            return httpx.Response(201, json={"id": "yt_resumed_123"})
        return httpx.Response(400, text="Unexpected range")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    conn = YouTubePublishingConnector(http_client=client)
    ctx = _ctx(tmp_path, video_file=vid, file_size_bytes=vid.stat().st_size, remote_session_id="https://upload.yt/sess_1")

    progress_events = []
    vid_id = conn.execute_upload(ctx, "https://upload.yt/sess_1", progress_cb=lambda s, t, p, st: progress_events.append((s, st)))

    assert vid_id == "yt_resumed_123"
    assert sent_ranges[0] == ("PUT", f"bytes */{512 * 1024}", 0)
    assert sent_ranges[1] == ("PUT", f"bytes {256 * 1024}-{512 * 1024 - 1}/{512 * 1024}", 256 * 1024)
    assert progress_events[0][0] == 256 * 1024
    assert progress_events[-1] == (512 * 1024, "uploading")


def test_lost_final_response_recovers_video_id_via_reconcile_without_reupload(tmp_path: Path) -> None:
    """If final chunk timed out after YouTube committed the video, reconcile_status recovers video_id from session probe."""
    vid = tmp_path / "final_lost.mp4"
    vid.write_bytes(b"B" * (300 * 1024))

    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "PUT":
            assert req.headers.get("Content-Range") == f"bytes */{300 * 1024}"
            return httpx.Response(201, json={"id": "yt_recovered_999"})
        if req.method == "GET":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "processingDetails": {"processingStatus": "succeeded"},
                            "status": {"uploadStatus": "processed", "privacyStatus": "private"},
                        }
                    ]
                },
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    conn = YouTubePublishingConnector(http_client=client)
    ctx = _ctx(
        tmp_path,
        video_file=vid,
        file_size_bytes=vid.stat().st_size,
        remote_session_id="https://upload.yt/sess_lost",
        remote_media_id=None,
    )

    res = conn.reconcile_status(ctx)
    assert res is not None
    assert res.status == "published"
    assert res.remote_media_id == "yt_recovered_999"
    assert res.actual_privacy_status == "private"
    assert res.privacy_mismatch is False


def test_expired_session_and_cancellation_raise_explicit_errors(tmp_path: Path) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(410, text="Upload session expired")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    conn = YouTubePublishingConnector(http_client=client)
    ctx_exp = _ctx(tmp_path, remote_session_id="https://upload.yt/expired")
    with pytest.raises(PublishingPlatformError) as ei:
        conn.execute_upload(ctx_exp, "https://upload.yt/expired")
    assert ei.value.code == "YT_UPLOAD_SESSION_EXPIRED"

    ctx_cancel = _ctx(tmp_path, cancel_check=lambda: True)
    with pytest.raises(PublishingPlatformError) as ei_c:
        conn.execute_upload(ctx_cancel, "https://upload.yt/fresh")
    assert ei_c.value.code == "YT_UPLOAD_CANCELLED"


def test_privacy_mismatch_detection_in_complete_publication(tmp_path: Path) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "processingDetails": {"processingStatus": "succeeded"},
                        "status": {"uploadStatus": "processed", "privacyStatus": "private"},
                    }
                ]
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    conn = YouTubePublishingConnector(http_client=client)
    ctx = _ctx(tmp_path, privacy_status="public")
    res = conn.complete_publication(ctx, "sess", "yt_vid_mismatch")
    assert res.status == "published"
    assert res.actual_privacy_status == "private"
    assert res.privacy_mismatch is True


def test_token_refresh_handles_force_revoked_and_temp_errors_without_disconnect(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    cfg = SocialSubsystemConfig.from_settings(settings)
    cipher = SocialCredentialCipher(cfg)
    oauth = SocialOAuthManager(cfg, settings.storage_root / "db" / "zezedit.db")

    db_file = settings.storage_root / "db" / "zezedit.db"
    now = datetime.now(timezone.utc)
    future = (now + timedelta(hours=1)).isoformat()
    enc_acc = cipher.encrypt("old_tok", account_id="soc_t1", platform="youtube")
    enc_ref = cipher.encrypt("ref_tok", account_id="soc_t1", platform="youtube")

    with sqlite_session(db_file) as conn:
        conn.execute(
            """
            INSERT INTO social_accounts (id, owner_key, platform, account_name, account_id, access_token_enc, refresh_token_enc, token_expires_at, created_at, updated_at)
            VALUES ('soc_t1', 'default', 'youtube', 'TestCh', 'UC_1', ?, ?, ?, ?, ?)
            """,
            (enc_acc, enc_ref, future, now.isoformat(), now.isoformat()),
        )

    # 1. Force refresh succeeds even before token_expires_at
    client_ok = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"access_token": "new_tok", "expires_in": 3600}))
    )
    oauth.validate_and_refresh_account("soc_t1", http_client=client_ok, force=True)
    with sqlite_session(db_file) as conn:
        row = conn.execute("SELECT access_token_enc FROM social_accounts WHERE id='soc_t1'").fetchone()
    assert cipher.decrypt(row["access_token_enc"], account_id="soc_t1", platform="youtube") == "new_tok"

    # 2. Revoked refresh token -> OAUTH_REAUTH_REQUIRED, account NOT deleted
    client_revoked = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(400, json={"error": "invalid_grant"}))
    )
    with pytest.raises(AppError) as ei_rev:
        oauth.validate_and_refresh_account("soc_t1", http_client=client_revoked, force=True)
    assert ei_rev.value.code == "OAUTH_REAUTH_REQUIRED"
    with sqlite_session(db_file) as conn:
        assert conn.execute("SELECT COUNT(*) FROM social_accounts WHERE id='soc_t1'").fetchone()[0] == 1

    # 3. Temporary 503 -> TOKEN_REFRESH_TEMPORARY_ERROR
    client_503 = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503, text="unavailable")))
    with pytest.raises(AppError) as ei_503:
        oauth.validate_and_refresh_account("soc_t1", http_client=client_503, force=True)
    assert ei_503.value.code == "TOKEN_REFRESH_TEMPORARY_ERROR"


def test_multilingual_metadata_and_utf8_byte_and_comma_tag_validation(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    gen = MetadataGenerator(settings)

    # Bengali Short
    bn_ev = ClipEvidenceBundle(
        export_id="e_bn",
        project_id="p1",
        media_asset_id="m1",
        duration_seconds=30.0,
        aspect_ratio="9:16",
        export_title="Kolkata Street Food",
        candidate_title="কলকাতার সেরা ফুচকা চ্যালেঞ্জ!",
        language="bn",
        transcript_segments=[{"start_time": 1.0, "end_time": 10.0, "text": "ধর্মতলায় ৫০ টাকায় আনলিমিটেড ফুচকা!"}],
    )
    rec, alts, mode, _, _ = gen.generate_for_platform(platform="youtube", evidence=bn_ev)
    assert mode == "deterministic_fallback"
    assert len(alts) == 3
    # No English prefixes on Bengali titles
    assert not any(a.metadata["title"].startswith(("Inside this moment:", "Guide:", "How:")) for a in alts)
    # Bengali tags preserved
    assert any("ফুচকা" in t or "কলকাতার" in t for t in rec["tags"])
    assert rec["default_language"] == "bn"

    # UTF-8 byte boundary: 1,700 Bengali chars = 5,100 bytes (>5000 bytes, even though <5000 chars!)
    bn_5100_bytes = "ক" * 1700
    res_bytes = validate_platform_metadata("youtube", {"title": "Test", "description": bn_5100_bytes})
    assert res_bytes.is_valid is False
    assert res_bytes.character_counts["description_utf8_bytes"] == 5100

    # Serialized tag budget with commas & spaces
    assert compute_youtube_tags_serialized_length(["one tag", "two"]) == len('"one tag",two')
