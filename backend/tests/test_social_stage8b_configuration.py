"""Stage 8B tests: Social Platform Configuration Center, Encrypted Credential Management & Precedence."""

import base64
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.main import create_app
from app.social.configuration import (
    SocialConfigurationService,
    SocialPlatformConfigRepository,
)
from app.social.oauth import SocialOAuthManager
from app.social.schemas import (
    EnvImportRequest,
    PlatformCredentialSaveRequest,
    PlatformToggleRequest,
)


def _b64_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")


def _config_settings(storage_root, **overrides) -> Settings:
    defaults = dict(
        storage_root=storage_root,
        social_publishing_enabled=True,
        social_encryption_key=_b64_key(),
        social_public_base_url="http://127.0.0.1:8000",
        social_frontend_base_url="http://127.0.0.1:5173",
        social_google_client_id="env-google-client-id",
        social_google_client_secret="env-google-secret-raw",
        social_meta_app_id="env-meta-app-id",
        social_meta_app_secret="env-meta-secret-raw",
    )
    defaults.update(overrides)
    return Settings(**defaults)


# -----------------------------------------------------------------------------
# 1. Repository & AES-256-GCM Encrypted Storage Tests
# -----------------------------------------------------------------------------

def test_credential_encryption_at_rest_and_no_plaintext(isolated_storage: StorageLayout) -> None:
    settings = _config_settings(isolated_storage.root)
    service = SocialConfigurationService(settings, isolated_storage.db_file)

    saved = service.save_platform_credentials(
        owner_key="default",
        platform="youtube",
        req=PlatformCredentialSaveRequest(
            client_id="yt-client-id-1234.apps.googleusercontent.com",
            client_secret="super-confidential-google-secret",
        ),
    )

    assert saved.client_id == "yt-client-id-1234.apps.googleusercontent.com"
    assert saved.has_secret is True
    assert saved.config_source == "database"

    # Verify directly in SQLite that plaintext secret is NEVER stored
    with sqlite_session(isolated_storage.db_file) as conn:
        row = conn.execute(
            "SELECT client_secret_enc FROM social_platform_app_credentials WHERE platform = 'youtube'"
        ).fetchone()
        assert row is not None
        ciphertext = row["client_secret_enc"]
        assert ciphertext.startswith("enc_v2:")
        assert "super-confidential-google-secret" not in ciphertext

    # Status summary never leaks secret
    status = service.get_status(owner_key="default")
    dump = status.model_dump_json()
    assert "super-confidential-google-secret" not in dump


def test_update_credentials_preserves_existing_secret_when_blank(isolated_storage: StorageLayout) -> None:
    settings = _config_settings(isolated_storage.root)
    service = SocialConfigurationService(settings, isolated_storage.db_file)

    service.save_platform_credentials(
        owner_key="default",
        platform="youtube",
        req=PlatformCredentialSaveRequest(
            client_id="initial-client-id",
            client_secret="original-secret-to-preserve",
        ),
    )

    # Update with new client ID but blank secret
    updated = service.save_platform_credentials(
        owner_key="default",
        platform="youtube",
        req=PlatformCredentialSaveRequest(
            client_id="updated-client-id-v2",
            client_secret="",  # blank keeps original
        ),
    )

    assert updated.client_id == "updated-client-id-v2"
    assert updated.has_secret is True

    # Confirm original secret can still be decrypted correctly
    creds = service.resolve_oauth_credentials(owner_key="default", platform="youtube")
    assert creds.client_id == "updated-client-id-v2"
    assert creds.client_secret == "original-secret-to-preserve"


# -----------------------------------------------------------------------------
# 2. Precedence Engine: Database Overrides Environment Fallback
# -----------------------------------------------------------------------------

def test_database_overrides_env_and_fallback_when_db_absent(isolated_storage: StorageLayout) -> None:
    settings = _config_settings(
        isolated_storage.root,
        social_google_client_id="env-google-id",
        social_google_client_secret="env-google-secret",
    )
    service = SocialConfigurationService(settings, isolated_storage.db_file)

    # Initially, no DB record: resolves from environment
    creds_initial = service.resolve_oauth_credentials(owner_key="default", platform="youtube")
    assert creds_initial.client_id == "env-google-id"
    assert creds_initial.client_secret == "env-google-secret"

    # Save to database
    service.save_platform_credentials(
        owner_key="default",
        platform="youtube",
        req=PlatformCredentialSaveRequest(
            client_id="db-google-id",
            client_secret="db-google-secret",
        ),
    )

    # Now, database takes precedence
    creds_db = service.resolve_oauth_credentials(owner_key="default", platform="youtube")
    assert creds_db.client_id == "db-google-id"
    assert creds_db.client_secret == "db-google-secret"


# -----------------------------------------------------------------------------
# 3. Enable / Disable Platform Integration
# -----------------------------------------------------------------------------

def test_toggle_platform_disables_oauth(isolated_storage: StorageLayout) -> None:
    settings = _config_settings(isolated_storage.root)
    service = SocialConfigurationService(settings, isolated_storage.db_file)

    service.save_platform_credentials(
        owner_key="default",
        platform="youtube",
        req=PlatformCredentialSaveRequest(
            client_id="yt-client-id",
            client_secret="yt-secret",
            is_enabled=True,
        ),
    )

    # Disable platform
    toggled = service.toggle_platform(owner_key="default", platform="youtube", is_enabled=False)
    assert toggled.is_enabled is False

    # Attempting to resolve credentials raises 403 SOCIAL_PLATFORM_DISABLED
    with pytest.raises(Exception) as exc_info:
        service.resolve_oauth_credentials(owner_key="default", platform="youtube")
    assert "SOCIAL_PLATFORM_DISABLED" in str(exc_info.value) or "disabled" in str(exc_info.value).lower()


# -----------------------------------------------------------------------------
# 4. Safe Import from .env with Conflict Handling
# -----------------------------------------------------------------------------

def test_import_from_env_clean_and_conflict_handling(isolated_storage: StorageLayout) -> None:
    settings = _config_settings(
        isolated_storage.root,
        social_google_client_id="env-import-google-id",
        social_google_client_secret="env-import-google-secret",
        social_meta_app_id="env-import-meta-id",
        social_meta_app_secret="env-import-meta-secret",
    )
    service = SocialConfigurationService(settings, isolated_storage.db_file)

    # 1. Clean import
    res1 = service.import_from_env(owner_key="default", overwrite=False)
    assert "youtube" in res1.imported_platforms
    assert "meta" in res1.imported_platforms
    assert len(res1.conflicts) == 0

    # Verify stored as imported_env
    yt_rec = service.repo.get_credential("default", "youtube")
    assert yt_rec is not None
    assert yt_rec.config_source == "imported_env"
    assert yt_rec.client_id == "env-import-google-id"

    # 2. Second import without overwrite flags conflicts
    res2 = service.import_from_env(owner_key="default", overwrite=False)
    assert len(res2.imported_platforms) == 0
    assert len(res2.conflicts) == 2

    # 3. Third import with overwrite=True succeeds
    res3 = service.import_from_env(owner_key="default", overwrite=True)
    assert len(res3.imported_platforms) == 2
    assert len(res3.conflicts) == 0


# -----------------------------------------------------------------------------
# 5. Removal Impact & Dependent Account Protection
# -----------------------------------------------------------------------------

def test_removal_impact_and_force_removal(isolated_storage: StorageLayout) -> None:
    settings = _config_settings(isolated_storage.root)
    service = SocialConfigurationService(settings, isolated_storage.db_file)

    service.save_platform_credentials(
        owner_key="default",
        platform="youtube",
        req=PlatformCredentialSaveRequest(client_id="yt-id", client_secret="yt-sec"),
    )

    # Simulate 2 dependent connected accounts in social_accounts
    with sqlite_session(isolated_storage.db_file) as conn:
        conn.execute(
            """
            INSERT INTO social_accounts (id, owner_key, platform, account_name, access_token_enc, created_at, updated_at)
            VALUES ('acc_1', 'default', 'youtube', 'Channel 1', 'enc_v2:abc', '2026-11-26', '2026-11-26'),
                   ('acc_2', 'default', 'youtube', 'Channel 2', 'enc_v2:xyz', '2026-11-26', '2026-11-26')
            """
        )

    # Inspect impact
    impact = service.inspect_removal_impact("default", "youtube")
    assert impact.affected_accounts_count == 2
    assert "2 connected account(s)" in impact.warning_message

    # Removal without force raises conflict error
    with pytest.raises(Exception) as exc_info:
        service.remove_credentials("default", "youtube", force=False)
    assert getattr(exc_info.value, "code", "") == "DEPENDENT_ACCOUNTS_REQUIRE_CONFIRMATION" or "depend on these credentials" in str(exc_info.value)

    # Force removal succeeds and preserves account records
    res = service.remove_credentials("default", "youtube", force=True)
    assert res.affected_accounts_count == 2

    # Verify credentials deleted from social_platform_app_credentials
    assert service.repo.get_credential("default", "youtube") is None

    # Verify accounts still intact in social_accounts
    with sqlite_session(isolated_storage.db_file) as conn:
        count = conn.execute("SELECT COUNT(*) FROM social_accounts WHERE owner_key = 'default'").fetchone()[0]
        assert count == 2


# -----------------------------------------------------------------------------
# 6. HTTP API Endpoints Test
# -----------------------------------------------------------------------------

def test_configuration_center_api_endpoints(isolated_storage: StorageLayout) -> None:
    settings = _config_settings(isolated_storage.root)
    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        # 1. Status endpoint
        status_res = client.get("/api/v1/social/configuration/status")
        assert status_res.status_code == 200
        data = status_res.json()
        assert data["social_publishing_enabled"] is True
        assert data["encryption_key_status"] == "valid"
        assert len(data["platforms"]) == 2

        # 2. Save credentials
        save_res = client.post(
            "/api/v1/social/configuration/platforms/youtube",
            json={"client_id": "test-yt-id.apps.googleusercontent.com", "client_secret": "secret123"},
        )
        assert save_res.status_code == 200
        saved_data = save_res.json()
        assert saved_data["platform"] == "youtube"
        assert saved_data["has_secret"] is True
        assert "secret123" not in json.dumps(saved_data)

        # 3. Test validation
        val_res = client.post("/api/v1/social/configuration/platforms/youtube/test")
        assert val_res.status_code == 200
        assert val_res.json()["status"] in ("valid", "invalid")

        # 4. Toggle
        toggle_res = client.patch(
            "/api/v1/social/configuration/platforms/youtube/toggle",
            json={"is_enabled": False},
        )
        assert toggle_res.status_code == 200
        assert toggle_res.json()["is_enabled"] is False

        # 5. Guides
        guides_res = client.get("/api/v1/social/configuration/guides")
        assert guides_res.status_code == 200
        guides = guides_res.json()
        assert len(guides) == 2
        assert any(g["platform"] == "youtube" for g in guides)
        assert any(g["platform"] == "meta" for g in guides)
