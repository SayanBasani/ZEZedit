"""YT-03.1 Privacy Default Remediation & Regression Tests."""

import json
from pathlib import Path
import httpx
import pytest

from app.core.config import Settings
from app.core.errors import ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.social.connectors import YouTubeConnector
from app.social.crypto import SocialCredentialCipher
from app.social.config import SocialSubsystemConfig
from app.social.publishing.base import PublishContext
from app.social.publishing.coordinator import MultiPublishCoordinator
from app.social.publishing.schemas import MultiPublishSubmitRequest
from app.social.publishing.youtube import YouTubePublishingConnector
from app.social.schemas import SocialPublishRequest


def test_legacy_social_publish_request_defaults_to_private() -> None:
    req = SocialPublishRequest(project_id="p1", export_id="e1", platform="youtube")
    assert req.privacy_status == "private"


def test_legacy_youtube_connector_defaults_missing_to_private_and_rejects_invalid(tmp_path: Path) -> None:
    vid = tmp_path / "test.mp4"
    vid.write_bytes(b"0" * 1024)
    captured_payloads = []

    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "POST":
            captured_payloads.append(json.loads(req.content))
            return httpx.Response(200, headers={"Location": "https://upload.yt/s1"})
        if req.method == "PUT":
            return httpx.Response(201, json={"id": "yt_v1"})
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    conn = YouTubeConnector(http_client=client)

    # Empty privacy -> defaults to private
    conn.publish(
        vid, title="T", caption="C", tags=["Shorts"], privacy_status="",
        account_external_id="UC1", access_token="tok",
    )
    assert captured_payloads[-1]["status"]["privacyStatus"] == "private"

    # Explicit unlisted & public preserved
    conn.publish(
        vid, title="T", caption="C", tags=["Shorts"], privacy_status="unlisted",
        account_external_id="UC1", access_token="tok",
    )
    assert captured_payloads[-1]["status"]["privacyStatus"] == "unlisted"

    conn.publish(
        vid, title="T", caption="C", tags=["Shorts"], privacy_status="public",
        account_external_id="UC1", access_token="tok",
    )
    assert captured_payloads[-1]["status"]["privacyStatus"] == "public"

    # Invalid privacy -> rejected safely
    with pytest.raises(ValidationError):
        conn.publish(
            vid, title="T", caption="C", tags=["Shorts"], privacy_status="friends_only",
            account_external_id="UC1", access_token="tok",
        )


def test_coordinator_defaults_missing_privacy_to_private_and_rejects_invalid(tmp_path: Path) -> None:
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
    enc_tok = cipher.encrypt("tok_1", account_id="soc_p1", platform="youtube")

    exp_file = storage.exports / "exp_p1.mp4"
    exp_file.write_bytes(b"1234" * 256)

    with sqlite_session(storage.db_file) as conn:
        conn.execute("INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES ('p1', 'Proj', 'p1', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')")
        conn.execute(
            "INSERT INTO media_assets (id, project_id, original_filename, storage_path, media_type, created_at, updated_at) VALUES ('m1', 'p1', 'v.mp4', 'v.mp4', 'video', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO exports (id, project_id, media_asset_id, title, target_aspect_ratio, status, output_filename, output_path, created_at) VALUES ('exp_p1', 'p1', 'm1', 'Test Export', '9:16', 'completed', 'exp_p1.mp4', 'exports/exp_p1.mp4', '2026-01-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO social_accounts (id, owner_key, platform, account_name, account_id, access_token_enc, created_at, updated_at) VALUES ('soc_p1', 'default', 'youtube', 'Ch', 'UC_P1', ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
            (enc_tok,),
        )

    from app.social.metadata.schemas import MetadataGenerateRequest
    from app.social.metadata.service import SocialMetadataService

    SocialMetadataService(settings, storage.db_file).generate_metadata(
        MetadataGenerateRequest(project_id="p1", export_id="exp_p1", platforms=["youtube"])
    )

    coord = MultiPublishCoordinator(settings, storage.db_file)
    # Missing privacy_settings -> defaults to private
    res = coord.submit_publish_request(
        MultiPublishSubmitRequest(
            project_id="p1",
            export_id="exp_p1",
            selected_account_ids=["soc_p1"],
            idempotency_key="idem_priv_default_1",
            confirmed_by_user=True,
            privacy_settings={},
        ),
        run_async=False,
    )
    assert res.jobs[0].privacy_status == "private"

    # Invalid privacy_settings -> rejected
    with pytest.raises(ValidationError):
        coord.submit_publish_request(
            MultiPublishSubmitRequest(
                project_id="p1",
                export_id="exp_p1",
                selected_account_ids=["soc_p1"],
                idempotency_key="idem_priv_invalid_2",
                confirmed_by_user=True,
                privacy_settings={"soc_p1": "invalid_vis"},
                allow_reupload=True,
            ),
            run_async=False,
        )
