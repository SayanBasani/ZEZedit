"""Stage 1 tests: Social subsystem isolation, feature flag gating, AES-256-GCM security, and legacy credential handling."""

import base64
import json
import logging
import os

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.main import create_app
from app.social.config import SocialSubsystemConfig
from app.social.crypto import (
    CredentialDecryptionError,
    InvalidCredentialFormatError,
    LegacyCredentialError,
    SocialCredentialCipher,
)


def _valid_b64_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")


# -----------------------------------------------------------------------------
# 1. Feature Flag Disabled (Default)
# -----------------------------------------------------------------------------

def test_feature_flag_disabled_by_default_and_core_works(
    isolated_storage: StorageLayout,
    monkeypatch,
) -> None:
    """When ZEZEDIT_SOCIAL_PUBLISHING_ENABLED is default/false, core starts & works and social is disabled."""
    monkeypatch.delenv("ZEZEDIT_SOCIAL_PUBLISHING_ENABLED", raising=False)
    settings = Settings(storage_root=isolated_storage.root, _env_file=None)
    assert settings.social_publishing_enabled is False

    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        assert app.state.social_worker_initialized is False

        # Health check succeeds and exposes only boolean flag
        health_res = client.get("/api/v1/health")
        assert health_res.status_code == 200
        health_data = health_res.json()
        assert health_data["social_publishing_enabled"] is False
        assert "social_encryption_key" not in json.dumps(health_data)

        # Core project APIs work without social key or social initialization
        proj_res = client.post("/api/v1/projects", json={"name": "Core Only Project"})
        assert proj_res.status_code == 201
        pid = proj_res.json()["id"]

        list_res = client.get("/api/v1/projects")
        assert list_res.status_code == 200
        assert any(p["id"] == pid for p in list_res.json()["items"])

        # Core export APIs work
        presets_res = client.get(f"/api/v1/projects/{pid}/exports/presets")
        assert presets_res.status_code == 200

        # Social routes are unmounted / disabled and return JSON 404 (never 405 or HTML)
        assert client.get("/api/v1/social/platforms").status_code == 404
        assert client.get("/api/v1/social/accounts").status_code == 404
        post_res = client.post("/api/v1/social/publish", json={})
        assert post_res.status_code == 404
        assert post_res.headers["content-type"].startswith("application/json")


# -----------------------------------------------------------------------------
# 2. Feature Flag Enabled & AES-256-GCM Encryption Security
# -----------------------------------------------------------------------------

def test_feature_flag_enabled_missing_key_fails_closed(
    isolated_storage: StorageLayout,
) -> None:
    """When enabled without ZEZEDIT_SOCIAL_ENCRYPTION_KEY, credential storage fails closed (503)."""
    settings = Settings(
        storage_root=isolated_storage.root,
        social_publishing_enabled=True,
        social_encryption_key="",
    )
    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        # Stage 1 follow-up 1.2: credential-related background worker does NOT initialize without key
        assert app.state.social_worker_initialized is False
        assert client.get("/api/v1/health").json()["social_publishing_enabled"] is True

        res = client.post(
            "/api/v1/social/accounts/connect",
            json={
                "platform": "youtube",
                "account_name": "My Channel",
                "access_token": "ya29.secret-token",
            },
        )
        assert res.status_code == 503
        assert "ZEZEDIT_SOCIAL_ENCRYPTION_KEY" in res.text


def test_aes_256_gcm_roundtrip_and_tamper_rejection() -> None:
    """Verify AES-256-GCM encryption, unique nonces, tag verification, and AAD binding."""
    key_b64 = _valid_b64_key()
    cfg = SocialSubsystemConfig(enabled=True, raw_encryption_key=key_b64)
    cipher = SocialCredentialCipher(cfg)

    secret = "ya29.a0AfH6SM_very_secret_oauth_token_123"
    ct1 = cipher.encrypt(secret, account_id="soc_abc", platform="youtube")
    ct2 = cipher.encrypt(secret, account_id="soc_abc", platform="youtube")

    assert ct1.startswith("enc_v2:")
    assert ct2.startswith("enc_v2:")
    assert ct1 != ct2  # Unique 96-bit nonces
    assert secret not in ct1

    # Valid round-trip
    assert cipher.decrypt(ct1, account_id="soc_abc", platform="youtube") == secret

    # Wrong account_id AAD rejected
    try:
        cipher.decrypt(ct1, account_id="soc_other", platform="youtube")
        assert False, "Expected CredentialDecryptionError for wrong account_id AAD"
    except CredentialDecryptionError:
        pass

    # Wrong platform AAD rejected
    try:
        cipher.decrypt(ct1, account_id="soc_abc", platform="instagram")
        assert False, "Expected CredentialDecryptionError for wrong platform AAD"
    except CredentialDecryptionError:
        pass

    # Modified ciphertext / authentication tag rejected
    raw = bytearray(base64.urlsafe_b64decode(ct1[len("enc_v2:"):]))
    raw[-1] ^= 0xFF  # Flip bit in tag
    tampered = "enc_v2:" + base64.urlsafe_b64encode(bytes(raw)).decode("ascii")
    try:
        cipher.decrypt(tampered, account_id="soc_abc", platform="youtube")
        assert False, "Expected CredentialDecryptionError for modified tag"
    except CredentialDecryptionError:
        pass

    # Invalid / truncated ciphertext rejected
    try:
        cipher.decrypt("enc_v2:AAAA", account_id="soc_abc", platform="youtube")
        assert False, "Expected InvalidCredentialFormatError"
    except InvalidCredentialFormatError:
        pass

    # Plaintext rejected
    try:
        cipher.decrypt("ya29.plaintext_token", account_id="soc_abc", platform="youtube")
        assert False, "Expected InvalidCredentialFormatError for plaintext"
    except InvalidCredentialFormatError:
        pass

    # Legacy enc_v1 rejected by decrypt
    try:
        cipher.decrypt("enc_v1:deadbeef", account_id="soc_abc", platform="youtube")
        assert False, "Expected LegacyCredentialError for enc_v1"
    except LegacyCredentialError:
        pass


def test_tokens_and_keys_never_appear_in_responses_or_logs(
    isolated_storage: StorageLayout, caplog
) -> None:
    """Verify neither tokens nor encryption keys leak in API responses or logs."""
    key_b64 = _valid_b64_key()
    secret_access = "ya29.super_secret_access_987654"
    secret_refresh = "1//04_super_secret_refresh_987654"

    settings = Settings(
        storage_root=isolated_storage.root,
        social_publishing_enabled=True,
        social_encryption_key=key_b64,
    )
    app = create_app(settings_override=settings)
    with caplog.at_level(logging.DEBUG):
        with TestClient(app) as client:
            res = client.post(
                "/api/v1/social/accounts/connect",
                json={
                    "platform": "youtube",
                    "account_name": "Creator Channel",
                    "access_token": secret_access,
                    "refresh_token": secret_refresh,
                    "account_id": "UC_test_1",
                },
            )
            assert res.status_code == 201
            body = res.json()
            assert body["connection_status"] == "connected"
            assert body["requires_reconnection"] is False

            list_res = client.get("/api/v1/social/accounts")
            assert list_res.status_code == 200

            combined_responses = json.dumps(body) + json.dumps(list_res.json())
            assert secret_access not in combined_responses
            assert secret_refresh not in combined_responses
            assert key_b64 not in combined_responses

    assert secret_access not in caplog.text
    assert secret_refresh not in caplog.text
    assert key_b64 not in caplog.text


# -----------------------------------------------------------------------------
# 3. Legacy & Plaintext Credentials Handling
# -----------------------------------------------------------------------------

def test_legacy_and_plaintext_credentials_require_reconnection_and_preserve_metadata(
    isolated_storage: StorageLayout,
) -> None:
    """Legacy enc_v1 and plaintext rows must require reconnection without losing account metadata."""
    key_b64 = _valid_b64_key()
    settings = Settings(
        storage_root=isolated_storage.root,
        social_publishing_enabled=True,
        social_encryption_key=key_b64,
    )

    with sqlite_session(isolated_storage.db_file) as conn:
        conn.execute(
            """
            INSERT INTO social_accounts (
                id, platform, account_name, account_id, access_token_enc,
                created_at, updated_at
            ) VALUES (
                'soc_legacy_1', 'youtube', 'Legacy Channel', 'UC_legacy', 'enc_v1:legacy_payload_bytes',
                '2026-11-24T00:00:00Z', '2026-11-24T00:00:00Z'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO social_accounts (
                id, platform, account_name, account_id, access_token_enc,
                created_at, updated_at
            ) VALUES (
                'soc_plain_1', 'instagram', 'Plaintext IG', 'IG_plain', 'plaintext_unencrypted_tok',
                '2026-11-24T00:00:00Z', '2026-11-24T00:00:00Z'
            )
            """
        )

    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        res = client.get("/api/v1/social/accounts")
        assert res.status_code == 200
        accounts = {a["id"]: a for a in res.json()}

        # Metadata preserved, reconnection required
        assert "soc_legacy_1" in accounts
        assert accounts["soc_legacy_1"]["account_name"] == "Legacy Channel"
        assert accounts["soc_legacy_1"]["requires_reconnection"] is True
        assert accounts["soc_legacy_1"]["connection_status"] == "requires_reconnection"

        assert "soc_plain_1" in accounts
        assert accounts["soc_plain_1"]["account_name"] == "Plaintext IG"
        assert accounts["soc_plain_1"]["requires_reconnection"] is True
        assert accounts["soc_plain_1"]["connection_status"] == "requires_reconnection"

        # Platforms endpoint must NOT report legacy account as connected
        plats = {p["platform"]: p for p in client.get("/api/v1/social/platforms").json()}
        assert plats["youtube"]["is_connected"] is False
        assert plats["instagram"]["is_connected"] is False
