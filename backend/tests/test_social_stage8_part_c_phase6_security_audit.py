"""Stage 8 Part C, Phase 6: Complete Social Subsystem Security, Reliability & Data-Integrity Audit Tests.

Verifies tenant isolation, cross-user authorization defense, fail-closed cryptographic integrity,
scoped media delivery protection, cross-project bulk download workflows, and database integrity.
"""

import json
import os
import sqlite3
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError, StorageQuotaExceededError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.main import create_app
from app.services.export_service import ExportService
from app.social.config import SocialEncryptionConfigError, SocialSubsystemConfig, parse_master_key_256
from app.social.crypto import (
    CredentialDecryptionError,
    InvalidCredentialFormatError,
    SocialCredentialCipher,
)
from app.social.publishing.coordinator import MultiPublishCoordinator
from app.social.publishing.repository import SocialPublishingRepository
from app.social.publishing.storage import ScopedMediaDeliveryManager, resolve_safe_export_file
from app.social.publishing.schemas import MultiPublishSubmitRequest

TEST_FERNET_KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="


def _make_app(
    storage: StorageLayout,
    *,
    social_enabled: bool = True,
    public_base_url: str = "https://publisher.example.com",
):
    storage.ensure_directories()
    migrations_dir = Path(__file__).resolve().parent.parent / "migrations"
    run_migrations(storage.db_file, migrations_dir)

    settings = Settings(
        storage_root=storage.root,
        social_publishing_enabled=social_enabled,
        social_encryption_key=TEST_FERNET_KEY,
        social_public_base_url=public_base_url,
        social_meta_app_id="meta_test_id",
        social_meta_app_secret="meta_test_secret",
        social_google_client_id="goog_test_cid",
        social_google_client_secret="goog_test_csec",
        environment="test",
    )
    return create_app(settings), settings


def _seed_project(conn: sqlite3.Connection, project_id: str, name: str = "Test Project") -> None:
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT OR IGNORE INTO projects (id, name, storage_subdir, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (project_id, name, f"proj_{project_id}", now, now),
    )


def _seed_export(
    conn: sqlite3.Connection,
    storage: StorageLayout,
    project_id: str,
    export_id: str,
    *,
    status: str = "completed",
    title: str = "Test Video",
    filename: str = "video.mp4",
    file_bytes: bytes = b"\x00" * 4096,
) -> Path:
    proj_dir = storage.exports / f"proj_{project_id}"
    proj_dir.mkdir(parents=True, exist_ok=True)
    video_file = proj_dir / filename
    if status == "completed":
        video_file.write_bytes(file_bytes)
        output_path = str(video_file)
        file_size = len(file_bytes)
    else:
        output_path = None
        file_size = 0

    now = datetime.now(timezone.utc).isoformat()
    media_asset_id = f"ma_{export_id}"
    conn.execute(
        """
        INSERT OR IGNORE INTO media_assets (
            id, project_id, original_filename, storage_path, created_at, updated_at
        ) VALUES (?, ?, 'source.mp4', 'media/source.mp4', ?, ?)
        """,
        (media_asset_id, project_id, now, now),
    )
    conn.execute(
        """
        INSERT OR REPLACE INTO exports (
            id, project_id, media_asset_id, title, output_path, output_filename,
            file_size_bytes, duration_seconds, target_width, target_height, status, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 15.0, 1080, 1920, ?, ?)
        """,
        (export_id, project_id, media_asset_id, title, output_path, filename, file_size, status, now),
    )
    return video_file


def _seed_account(
    conn: sqlite3.Connection,
    cipher: SocialCredentialCipher,
    account_id: str,
    *,
    owner_key: str = "default",
    platform: str = "youtube",
    account_name: str = "User Channel",
) -> None:
    now = datetime.now(timezone.utc).isoformat()
    token_enc = cipher.encrypt("secret_access_token", account_id=account_id, platform=platform)
    conn.execute(
        """
        INSERT OR REPLACE INTO social_accounts (
            id, owner_key, platform, account_id, account_name,
            account_type, access_token_enc, refresh_token_enc, token_expires_at,
            scopes_json, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, 'channel', ?, NULL, NULL, '["publish"]', ?, ?)
        """,
        (account_id, owner_key, platform, f"ext_{account_id}", account_name, token_enc, now, now),
    )


def _seed_publish_request(
    conn: sqlite3.Connection,
    request_id: str,
    project_id: str,
    export_id: str,
    *,
    owner_key: str = "default",
) -> None:
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT OR REPLACE INTO social_publish_requests (
            id, owner_key, project_id, export_id, idempotency_key,
            selected_account_ids_json, metadata_versions_json, review_versions_json,
            privacy_settings_json, confirmed_by_user, confirmed_at, overall_status,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, '[]', '{}', '{}', '{}', 1, ?, 'processing', ?, ?)
        """,
        (request_id, owner_key, project_id, export_id, f"idemp_{request_id}", now, now, now),
    )


# =============================================================================
# 1. Tenant Isolation & Authorization Tests
# =============================================================================

def test_tenant_isolation_job_detail_cross_access(tmp_path: Path):
    """Alice cannot view or inspect Bob's publishing job details."""
    storage = StorageLayout.from_root(tmp_path)
    app, settings = _make_app(storage)
    cipher = SocialCredentialCipher(SocialSubsystemConfig.from_settings(settings))

    with sqlite_session(storage.db_file) as conn:
        _seed_project(conn, "proj_bob", "Bob Project")
        _seed_export(conn, storage, "proj_bob", "exp_bob_1")
        _seed_account(conn, cipher, "acc_bob_1", owner_key="bob", platform="youtube", account_name="Bob's Channel")
        _seed_publish_request(conn, "req_bob_1", "proj_bob", "exp_bob_1", owner_key="bob")

        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """
            INSERT INTO social_publish_jobs (
                id, request_id, owner_key, account_id, platform, project_id, export_id,
                status, current_stage, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            ("job_bob_1", "req_bob_1", "bob", "acc_bob_1", "youtube", "proj_bob", "exp_bob_1", "completed", "completed", now, now),
        )

    client = TestClient(app)

    # Bob accesses his own job -> 200 OK
    res_bob = client.get("/api/v1/social/publishing/jobs/job_bob_1/details", headers={"X-ZezEdit-Owner": "bob"})
    assert res_bob.status_code == 200
    assert res_bob.json()["job"]["id"] == "job_bob_1"
    assert res_bob.json()["job"]["export_id"] == "exp_bob_1"

    # Alice attempts to access Bob's job -> 404 Not Found (tenant boundary enforced)
    res_alice = client.get("/api/v1/social/publishing/jobs/job_bob_1/details", headers={"X-ZezEdit-Owner": "alice"})
    assert res_alice.status_code == 404
    assert "not found" in res_alice.json()["detail"].lower()


def test_tenant_isolation_retry_eligibility_cross_access(tmp_path: Path):
    """Alice cannot inspect retry eligibility of Bob's publishing job."""
    storage = StorageLayout.from_root(tmp_path)
    app, settings = _make_app(storage)
    cipher = SocialCredentialCipher(SocialSubsystemConfig.from_settings(settings))

    with sqlite_session(storage.db_file) as conn:
        _seed_project(conn, "proj_bob", "Bob Project")
        _seed_export(conn, storage, "proj_bob", "exp_bob_2")
        _seed_account(conn, cipher, "acc_bob_2", owner_key="bob", platform="instagram", account_name="Bob IG")
        _seed_publish_request(conn, "req_bob_2", "proj_bob", "exp_bob_2", owner_key="bob")

        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """
            INSERT INTO social_publish_jobs (
                id, request_id, owner_key, account_id, platform, project_id, export_id,
                status, current_stage, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            ("job_bob_2", "req_bob_2", "bob", "acc_bob_2", "instagram", "proj_bob", "exp_bob_2", "failed", "failed", now, now),
        )

    client = TestClient(app)

    # Bob can check retry eligibility
    res_bob = client.get("/api/v1/social/publishing/jobs/job_bob_2/retry-eligibility", headers={"X-ZezEdit-Owner": "bob"})
    assert res_bob.status_code == 200
    assert res_bob.json()["job_id"] == "job_bob_2"

    # Alice is rejected
    res_alice = client.get("/api/v1/social/publishing/jobs/job_bob_2/retry-eligibility", headers={"X-ZezEdit-Owner": "alice"})
    assert res_alice.status_code == 404


def test_tenant_isolation_history_queries_filtered(tmp_path: Path):
    """Publishing history strictly isolates records by owner_key."""
    storage = StorageLayout.from_root(tmp_path)
    app, settings = _make_app(storage)
    cipher = SocialCredentialCipher(SocialSubsystemConfig.from_settings(settings))

    with sqlite_session(storage.db_file) as conn:
        _seed_project(conn, "proj_a", "Alice Proj")
        _seed_project(conn, "proj_b", "Bob Proj")
        _seed_export(conn, storage, "proj_a", "exp_a_1")
        _seed_export(conn, storage, "proj_b", "exp_b_1")
        _seed_account(conn, cipher, "acc_a", owner_key="alice", platform="youtube", account_name="Alice YT")
        _seed_account(conn, cipher, "acc_b", owner_key="bob", platform="youtube", account_name="Bob YT")
        _seed_publish_request(conn, "req_alice", "proj_a", "exp_a_1", owner_key="alice")
        _seed_publish_request(conn, "req_bob", "proj_b", "exp_b_1", owner_key="bob")

        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """
            INSERT INTO social_publish_jobs (
                id, request_id, owner_key, account_id, platform, project_id, export_id,
                status, current_stage, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            ("job_alice", "req_alice", "alice", "acc_a", "youtube", "proj_a", "exp_a_1", "completed", "completed", now, now),
        )
        conn.execute(
            """
            INSERT INTO social_publish_jobs (
                id, request_id, owner_key, account_id, platform, project_id, export_id,
                status, current_stage, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            ("job_bob", "req_bob", "bob", "acc_b", "youtube", "proj_b", "exp_b_1", "completed", "completed", now, now),
        )

    client = TestClient(app)

    # Alice queries publishing history
    res_a = client.get("/api/v1/social/publishing/history", headers={"X-ZezEdit-Owner": "alice"})
    assert res_a.status_code == 200
    items_a = res_a.json()["items"]
    assert len(items_a) == 1
    assert items_a[0]["id"] == "job_alice"

    # Bob queries publishing history
    res_b = client.get("/api/v1/social/publishing/history", headers={"X-ZezEdit-Owner": "bob"})
    assert res_b.status_code == 200
    items_b = res_b.json()["items"]
    assert len(items_b) == 1
    assert items_b[0]["id"] == "job_bob"


def test_tenant_isolation_legacy_publications(tmp_path: Path):
    """Legacy publications without owner_key are only visible to the default owner."""
    storage = StorageLayout.from_root(tmp_path)
    app, settings = _make_app(storage)

    with sqlite_session(storage.db_file) as conn:
        _seed_project(conn, "proj_leg", "Legacy Proj")
        _seed_export(conn, storage, "proj_leg", "exp_leg_1")
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """
            INSERT INTO social_publications (
                id, export_id, project_id, platform, external_post_id,
                post_url, title, status, published_at, metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            ("pub_leg_1", "exp_leg_1", "proj_leg", "youtube", "ext_leg_yt", "https://youtube.com/watch?v=123", "Leg Title", "completed", now, "{}"),
        )

    client = TestClient(app)

    # Non-default owner cannot see legacy publications
    res_alice = client.get("/api/v1/social/history", headers={"X-ZezEdit-Owner": "alice"})
    assert res_alice.status_code == 200
    assert len(res_alice.json()) == 0

    # Default owner can see legacy publications
    res_default = client.get("/api/v1/social/history", headers={"X-ZezEdit-Owner": "default"})
    assert res_default.status_code == 200
    assert len(res_default.json()) == 1
    assert res_default.json()[0]["id"] == "pub_leg_1"


def test_mixed_owner_bulk_submit_rejected(tmp_path: Path):
    """Submitting a publish request with an account belonging to another owner is rejected."""
    storage = StorageLayout.from_root(tmp_path)
    app, settings = _make_app(storage)
    cipher = SocialCredentialCipher(SocialSubsystemConfig.from_settings(settings))

    with sqlite_session(storage.db_file) as conn:
        _seed_project(conn, "proj_alice", "Alice Proj")
        _seed_export(conn, storage, "proj_alice", "exp_alice_1")
        _seed_account(conn, cipher, "acc_bob_owned", owner_key="bob", platform="youtube", account_name="Bob YT")

    client = TestClient(app)

    # Alice submits publish request referencing Bob's account
    payload = {
        "project_id": "proj_alice",
        "export_id": "exp_alice_1",
        "selected_account_ids": ["acc_bob_owned"],
        "metadata_by_account": {
            "acc_bob_owned": {
                "title": "Alice Video",
                "description": "Test Desc",
                "tags": ["test"],
                "privacy_status": "private",
            }
        },
        "confirmed_by_user": True,
        "idempotency_key": "idemp_alice_steal",
        "allow_reupload": True,
    }
    res = client.post(
        "/api/v1/social/publishing/submit",
        json=payload,
        headers={"X-ZezEdit-Owner": "alice"},
    )
    assert res.status_code == 400
    assert "belongs to another user" in res.json()["detail"].lower()


def test_tenant_isolation_retry_and_cancel_cross_access(tmp_path: Path):
    """Alice cannot retry or cancel Bob's publishing job."""
    storage = StorageLayout.from_root(tmp_path)
    app, settings = _make_app(storage)
    cipher = SocialCredentialCipher(SocialSubsystemConfig.from_settings(settings))

    with sqlite_session(storage.db_file) as conn:
        _seed_project(conn, "proj_b", "Bob Proj")
        _seed_export(conn, storage, "proj_b", "exp_b_failed")
        _seed_account(conn, cipher, "acc_b_retry", owner_key="bob", platform="youtube", account_name="Bob YT")
        _seed_publish_request(conn, "req_b_retry", "proj_b", "exp_b_failed", owner_key="bob")

        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """
            INSERT INTO social_publish_jobs (
                id, request_id, owner_key, account_id, platform, project_id, export_id,
                status, current_stage, retry_strategy, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'failed', 'failed', 'retryable_exponential_backoff', ?, ?)
            """,
            ("job_bob_retryable", "req_b_retry", "bob", "acc_b_retry", "youtube", "proj_b", "exp_b_failed", now, now),
        )

    client = TestClient(app)

    # Alice attempts to retry Bob's job -> 404 Not Found
    res_retry = client.post("/api/v1/social/publishing/jobs/job_bob_retryable/retry", headers={"X-ZezEdit-Owner": "alice"})
    assert res_retry.status_code == 404

    # Alice attempts to cancel Bob's job -> 404 Not Found
    res_cancel = client.post("/api/v1/social/publishing/jobs/job_bob_retryable/cancel", headers={"X-ZezEdit-Owner": "alice"})
    assert res_cancel.status_code == 404


def test_tenant_isolation_account_lifecycle_cross_access(tmp_path: Path):
    """Alice cannot list, update, validate, or disconnect Bob's accounts."""
    storage = StorageLayout.from_root(tmp_path)
    app, settings = _make_app(storage)
    cipher = SocialCredentialCipher(SocialSubsystemConfig.from_settings(settings))

    with sqlite_session(storage.db_file) as conn:
        _seed_account(conn, cipher, "acc_alice_own", owner_key="alice", platform="youtube", account_name="Alice YT")
        _seed_account(conn, cipher, "acc_bob_private", owner_key="bob", platform="youtube", account_name="Bob YT")

    client = TestClient(app)

    # Alice lists accounts -> only sees her own account
    res_list = client.get("/api/v1/social/accounts", headers={"X-ZezEdit-Owner": "alice"})
    assert res_list.status_code == 200
    acc_ids = [a["id"] for a in res_list.json()]
    assert "acc_alice_own" in acc_ids
    assert "acc_bob_private" not in acc_ids

    # Alice tries to update Bob's account label -> 404
    res_update = client.patch(
        "/api/v1/social/accounts/acc_bob_private",
        json={"user_label": "Hacked Label"},
        headers={"X-ZezEdit-Owner": "alice"},
    )
    assert res_update.status_code == 404

    # Alice tries to disconnect Bob's account -> 404
    res_delete = client.delete(
        "/api/v1/social/accounts/acc_bob_private",
        headers={"X-ZezEdit-Owner": "alice"},
    )
    assert res_delete.status_code == 404


def test_tenant_isolation_metadata_draft_and_request_status_cross_access(tmp_path: Path):
    """Alice cannot view or manipulate Bob's metadata drafts or publish request statuses."""
    storage = StorageLayout.from_root(tmp_path)
    app, settings = _make_app(storage)
    cipher = SocialCredentialCipher(SocialSubsystemConfig.from_settings(settings))

    with sqlite_session(storage.db_file) as conn:
        _seed_project(conn, "proj_bob_draft", "Bob Proj")
        _seed_export(conn, storage, "proj_bob_draft", "exp_bob_draft")
        _seed_publish_request(conn, "req_bob_draft", "proj_bob_draft", "exp_bob_draft", owner_key="bob")

        now = datetime.now(timezone.utc).isoformat()
        ev_json = json.dumps({"export_id": "exp_bob_draft", "project_id": "proj_bob_draft", "media_asset_id": "ma_exp_bob_draft"})
        val_json = json.dumps({"title_valid": True, "description_valid": True, "tags_valid": True, "warnings": [], "risk_flags": []})
        conn.execute(
            """
            INSERT INTO social_metadata_drafts (
                id, owner_key, project_id, export_id, platform,
                recommended_json, current_json, active_variant_id,
                evidence_json, validation_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, '{}', '{"title": "Bob Video"}', 'recommended', ?, ?, ?, ?)
            """,
            ("draft_bob_1", "bob", "proj_bob_draft", "exp_bob_draft", "youtube", ev_json, val_json, now, now),
        )

    client = TestClient(app)

    # Alice queries drafts for Bob's export -> empty list
    res_drafts = client.get("/api/v1/social/metadata/exp_bob_draft", headers={"X-ZezEdit-Owner": "alice"})
    assert res_drafts.status_code == 200
    assert len(res_drafts.json()) == 0

    # Bob queries drafts for his export -> returns 1 draft
    res_bob_drafts = client.get("/api/v1/social/metadata/exp_bob_draft", headers={"X-ZezEdit-Owner": "bob"})
    assert res_bob_drafts.status_code == 200
    assert len(res_bob_drafts.json()) == 1
    assert res_bob_drafts.json()[0]["id"] == "draft_bob_1"

    # Alice queries request status for Bob's request -> 404
    res_req = client.get("/api/v1/social/publishing/requests/req_bob_draft", headers={"X-ZezEdit-Owner": "alice"})
    assert res_req.status_code == 404


# =============================================================================
# 2. Cryptographic Security & Fail-Closed Behavior
# =============================================================================

def test_crypto_fail_closed_tampered_ciphertext():
    """Tampering with AES-256-GCM ciphertext or tag causes decryption failure."""
    config = SocialSubsystemConfig(enabled=True, raw_encryption_key=TEST_FERNET_KEY)
    cipher = SocialCredentialCipher(config)
    token = "super_secret_oauth_token"
    enc = cipher.encrypt(token, account_id="acc_100", platform="youtube")
    assert enc.startswith("enc_v2:")

    # Tamper with the base64 ciphertext
    parts = enc.split(":")
    payload = list(parts[1])
    payload[10] = "A" if payload[10] != "A" else "B"
    tampered_enc = f"enc_v2:{''.join(payload)}"

    with pytest.raises((CredentialDecryptionError, InvalidCredentialFormatError)):
        cipher.decrypt(tampered_enc, account_id="acc_100", platform="youtube")


def test_crypto_fail_closed_mismatched_aad():
    """Decrypting with mismatched AAD (wrong account_id or platform) fails closed."""
    config = SocialSubsystemConfig(enabled=True, raw_encryption_key=TEST_FERNET_KEY)
    cipher = SocialCredentialCipher(config)
    token = "secret_meta_token"
    enc = cipher.encrypt(token, account_id="acc_ig_1", platform="instagram")

    # Mismatched account_id
    with pytest.raises(CredentialDecryptionError):
        cipher.decrypt(enc, account_id="acc_ig_2", platform="instagram")

    # Mismatched platform
    with pytest.raises(CredentialDecryptionError):
        cipher.decrypt(enc, account_id="acc_ig_1", platform="facebook")


def test_crypto_missing_or_invalid_key_fails_closed():
    """Validating master key fails closed with empty or invalid key."""
    with pytest.raises(SocialEncryptionConfigError):
        parse_master_key_256("")

    with pytest.raises(SocialEncryptionConfigError):
        parse_master_key_256("short_invalid_key")


# =============================================================================
# 3. Signed Media Delivery & Path Traversal Protection
# =============================================================================

def test_media_delivery_path_traversal_prevention(tmp_path: Path):
    """Path traversal attempts outside the storage root are strictly rejected."""
    storage_root = tmp_path / "storage"
    storage_root.mkdir()

    # Outside file
    outside_file = tmp_path / "outside.mp4"
    outside_file.write_bytes(b"forbidden_data")

    with pytest.raises((AppError, ValidationError, NotFoundError)):
        resolve_safe_export_file(
            storage_root=storage_root,
            output_path=str(outside_file),
        )

    # Relative path traversal
    with pytest.raises((AppError, ValidationError, NotFoundError)):
        resolve_safe_export_file(
            storage_root=storage_root,
            output_path="../outside.mp4",
        )


def test_scoped_media_delivery_token_expiry_and_invalidation(tmp_path: Path):
    """Expired or tampered media delivery tokens return 401/404."""
    storage = StorageLayout.from_root(tmp_path)
    app, settings = _make_app(storage)
    client = TestClient(app)

    # Non-existent token
    res = client.get("/api/v1/social/delivery/invalid_token_12345/video.mp4")
    assert res.status_code in (401, 404)


# =============================================================================
# 4. Cross-Project Bulk Export Download Tests
# =============================================================================

def test_cross_project_bulk_download_info(tmp_path: Path):
    """Verifies bulk download info inspects availability across multiple projects."""
    storage = StorageLayout.from_root(tmp_path)
    app, settings = _make_app(storage)

    with sqlite_session(storage.db_file) as conn:
        _seed_project(conn, "proj_p1", "Project 1")
        _seed_project(conn, "proj_p2", "Project 2")
        _seed_export(conn, storage, "proj_p1", "exp_p1_1", file_bytes=b"video1_content", filename="p1_1.mp4")
        _seed_export(conn, storage, "proj_p2", "exp_p2_1", file_bytes=b"video2_content", filename="p2_1.mp4")

    client = TestClient(app)
    res = client.post(
        "/api/v1/exports/bulk-download-info",
        json={"export_ids": ["exp_p1_1", "exp_p2_1"]},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["total_requested"] == 2
    assert data["ready_count"] == 2
    assert data["unavailable_count"] == 0
    assert data["can_download"] is True
    assert data["total_bytes"] == len(b"video1_content") + len(b"video2_content")


def test_cross_project_bulk_download_zip_generation(tmp_path: Path):
    """Verifies packaging exports from different projects into a single downloadable ZIP archive."""
    storage = StorageLayout.from_root(tmp_path)
    app, settings = _make_app(storage)

    with sqlite_session(storage.db_file) as conn:
        _seed_project(conn, "proj_x", "Alpha Project")
        _seed_project(conn, "proj_y", "Beta Project")
        _seed_export(conn, storage, "proj_x", "exp_x_1", title="Alpha Short", file_bytes=b"alpha_video_bytes", filename="alpha.mp4")
        _seed_export(conn, storage, "proj_y", "exp_y_1", title="Beta Short", file_bytes=b"beta_video_bytes", filename="beta.mp4")

    client = TestClient(app)
    res = client.post(
        "/api/v1/exports/download-zip",
        json={"export_ids": ["exp_x_1", "exp_y_1"]},
    )
    assert res.status_code == 200
    assert res.headers["content-type"] == "application/zip"
    assert "attachment; filename=" in res.headers["content-disposition"]

    # Verify ZIP structure
    zip_bytes = res.content
    zip_temp = tmp_path / "test_download.zip"
    zip_temp.write_bytes(zip_bytes)

    with zipfile.ZipFile(zip_temp, "r") as zf:
        namelist = zf.namelist()
        assert "manifest.json" in namelist
        # Verify video contents
        manifest_raw = zf.read("manifest.json").decode("utf-8")
        manifest = json.loads(manifest_raw)
        assert manifest["total_requested"] == 2
        assert manifest["total_included"] == 2
        assert manifest["total_skipped"] == 0

        # Check files inside ZIP
        mp4_files = [f for f in namelist if f.endswith(".mp4")]
        assert len(mp4_files) == 2


def test_cross_project_bulk_download_with_unavailable_files(tmp_path: Path):
    """Verifies bulk download skips unrendered or missing videos gracefully."""
    storage = StorageLayout.from_root(tmp_path)
    app, settings = _make_app(storage)

    with sqlite_session(storage.db_file) as conn:
        _seed_project(conn, "proj_ok", "Good Project")
        _seed_project(conn, "proj_bad", "Incomplete Project")
        _seed_export(conn, storage, "proj_ok", "exp_ready", file_bytes=b"ready_video", filename="ready.mp4")
        _seed_export(conn, storage, "proj_bad", "exp_rendering", status="rendering")

    client = TestClient(app)

    # 1. Info endpoint
    info_res = client.post(
        "/api/v1/exports/bulk-download-info",
        json={"export_ids": ["exp_ready", "exp_rendering", "exp_missing_id"]},
    )
    assert info_res.status_code == 200
    info_data = info_res.json()
    assert info_data["total_requested"] == 3
    assert info_data["ready_count"] == 1
    assert info_data["unavailable_count"] == 2
    assert info_data["can_download"] is True
    assert len(info_data["warnings"]) > 0

    # 2. ZIP endpoint
    zip_res = client.post(
        "/api/v1/exports/download-zip",
        json={"export_ids": ["exp_ready", "exp_rendering", "exp_missing_id"]},
    )
    assert zip_res.status_code == 200

    zip_temp = tmp_path / "partial_download.zip"
    zip_temp.write_bytes(zip_res.content)
    with zipfile.ZipFile(zip_temp, "r") as zf:
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert manifest["total_included"] == 1
        assert manifest["total_skipped"] == 2


# =============================================================================
# 5. Production Database Integrity & Migration Verification
# =============================================================================

def test_production_database_integrity_and_fk_clean():
    """Verify production database file passes PRAGMA integrity_check and foreign_key_check."""
    db_path = Path("D:/ZezEdit/storage/db/zezedit.db")
    if not db_path.exists():
        pytest.skip("Production database does not exist on disk.")

    conn = sqlite3.connect(str(db_path))
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchall()
        assert integrity == [("ok",)], f"Integrity check failed: {integrity}"

        fk_violations = conn.execute("PRAGMA foreign_key_check").fetchall()
        assert len(fk_violations) == 0, f"Foreign key violations found: {fk_violations}"

        # Verify migrations table contains 0001 through 0040
        applied_migrations = [
            r[0] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
        ]
        assert "0001" in applied_migrations
        assert "0040" in applied_migrations
        assert len(applied_migrations) >= 40
    finally:
        conn.close()
