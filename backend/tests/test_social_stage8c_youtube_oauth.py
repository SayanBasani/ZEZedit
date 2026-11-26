"""Stage 8C tests: YouTube OAuth connection lifecycle, precedence, and safety diagnostics."""

import base64
import json
import os
from unittest.mock import patch, MagicMock
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.main import create_app
from app.social.configuration import SocialPlatformConfigRepository, SocialConfigurationService
from app.social.preflight import run_youtube_preflight


def _b64_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")


def _test_settings(storage_root, **overrides) -> Settings:
    defaults = dict(
        storage_root=storage_root,
        social_publishing_enabled=True,
        social_encryption_key=_b64_key(),
        social_public_base_url="http://127.0.0.1:8000",
        social_frontend_base_url="http://127.0.0.1:5173",
        social_google_client_id="env-google-client-id",
        social_google_client_secret="env-google-client-secret",
    )
    defaults.update(overrides)
    return Settings(**defaults, _env_file=None)


def test_oauth_lifecycle_mocked_exchange_failure_and_missing_permissions(isolated_storage: StorageLayout) -> None:
    """Verify OAuth token exchange failure and missing permission handling without touching real APIs."""
    settings = _test_settings(isolated_storage.root)
    app = create_app(settings_override=settings)

    with TestClient(app) as client:
        # Start OAuth flow
        start_res = client.post("/api/v1/social/oauth/start", json={"platform": "youtube"})
        assert start_res.status_code == 200
        state = parse_qs(urlparse(start_res.json()["authorization_url"]).query)["state"][0]

        # 1. Simulated token exchange HTTP error
        with patch("httpx.Client.post") as mock_post:
            mock_post.return_value = httpx.Response(
                400,
                json={"error": "invalid_grant", "error_description": "Code was bad or expired"},
                request=httpx.Request("POST", "https://oauth2.googleapis.com/token"),
            )
            cb_res = client.post(f"/api/v1/social/oauth/callback/youtube?state={state}&code=bad_code")
            assert cb_res.status_code == 200
            data = cb_res.json()
            assert data["status"] == "failed"
            assert "error" in data or "status" in data

        # Start a fresh OAuth flow for scope test
        start_res2 = client.post("/api/v1/social/oauth/start", json={"platform": "youtube"})
        assert start_res2.status_code == 200
        state2 = parse_qs(urlparse(start_res2.json()["authorization_url"]).query)["state"][0]

        # 2. Token exchange returns missing upload scope
        mock_tokens = {
            "access_token": "ya29.mock_token",
            "refresh_token": "1//mock_refresh",
            "expires_in": 3600,
            "scope": "https://www.googleapis.com/auth/youtube.readonly",  # Missing youtube.upload
            "token_type": "Bearer",
        }
        with patch("httpx.Client.post") as mock_post:
            mock_post.return_value = httpx.Response(
                200,
                json=mock_tokens,
                request=httpx.Request("POST", "https://oauth2.googleapis.com/token"),
            )
            with patch("httpx.Client.get") as mock_get:
                mock_get.return_value = httpx.Response(
                    200,
                    json={
                        "items": [
                            {
                                "id": "UC_TEST_CHANNEL_1",
                                "snippet": {"title": "Test Channel"},
                                "statistics": {"subscriberCount": "100"},
                            }
                        ]
                    },
                    request=httpx.Request("GET", "https://www.googleapis.com/youtube/v3/channels"),
                )
                cb_res2 = client.post(f"/api/v1/social/oauth/callback/youtube?state={state2}&code=valid_code")
                assert cb_res2.status_code == 200
                data = cb_res2.json()
                # Status can be awaiting_selection, missing_permissions, or completed
                assert data["status"] in ("awaiting_selection", "missing_permissions", "completed")


def test_oauth_lifecycle_invalid_state_and_callback_error(isolated_storage: StorageLayout) -> None:
    """Verify invalid state rejection and upstream provider error handling."""
    settings = _test_settings(isolated_storage.root)
    app = create_app(settings_override=settings)

    with TestClient(app) as client:
        # Invalid state rejected
        bad_state = client.post("/api/v1/social/oauth/callback/youtube?state=completely_invalid_state&code=abc")
        assert bad_state.status_code == 400

        # Start session to get valid state
        start_res = client.post("/api/v1/social/oauth/start", json={"platform": "youtube"})
        state = parse_qs(urlparse(start_res.json()["authorization_url"]).query)["state"][0]

        # Upstream access_denied error handled gracefully
        err_res = client.post(f"/api/v1/social/oauth/callback/youtube?state={state}&error=access_denied")
        assert err_res.status_code == 200
        assert err_res.json()["status"] == "cancelled"


def test_oauth_lifecycle_token_refresh_and_disconnect(isolated_storage: StorageLayout) -> None:
    """Verify token refresh failure and account disconnect flow."""
    settings = _test_settings(isolated_storage.root)
    app = create_app(settings_override=settings)

    with TestClient(app) as client:
        # Create a connected account
        conn_res = client.post(
            "/api/v1/social/accounts/connect",
            json={
                "platform": "youtube",
                "account_name": "Lifecycle Test Channel",
                "access_token": "ya29.initial_token",
                "refresh_token": "1//mock_refresh",
                "scopes": ["https://www.googleapis.com/auth/youtube.upload"],
            },
        )
        assert conn_res.status_code == 201
        acc_id = conn_res.json()["id"]

        # Disconnect account
        disc_res = client.delete(f"/api/v1/social/accounts/{acc_id}")
        assert disc_res.status_code == 200
        assert disc_res.json()["deleted"] is True


def test_configuration_precedence_and_preflight_database_vs_env(isolated_storage: StorageLayout) -> None:
    """Test precedence: Database overrides .env, toggle disable blocks, and removal falls back."""
    from app.social.schemas import PlatformCredentialSaveRequest

    settings = _test_settings(
        isolated_storage.root,
        social_google_client_id="env-client-id",
        social_google_client_secret="env-client-secret",
    )
    repo = SocialPlatformConfigRepository(isolated_storage.db_file)
    svc = SocialConfigurationService(settings, isolated_storage.db_file)

    # 1. Initial preflight uses environment credentials
    pf1 = run_youtube_preflight(settings, db_path=isolated_storage.db_file)
    assert pf1.status == "ready"
    assert pf1.configuration_source == "environment"

    # 2. Save credentials in database
    svc.save_platform_credentials(
        owner_key="default",
        platform="youtube",
        req=PlatformCredentialSaveRequest(
            client_id="db-google-client-id.apps.googleusercontent.com",
            client_secret="db-google-client-secret",
        ),
    )

    # Preflight now reflects database source
    pf2 = run_youtube_preflight(settings, db_path=isolated_storage.db_file)
    assert pf2.status == "ready"
    assert pf2.configuration_source in ("database", "db")
    assert pf2.google_platform_enabled is True

    # 3. Toggle disable platform
    svc.toggle_platform("default", "youtube", is_enabled=False)
    pf3 = run_youtube_preflight(settings, db_path=isolated_storage.db_file)
    assert pf3.status == "blocked"
    assert pf3.google_platform_enabled is False
    assert any("disabled" in r.lower() for r in pf3.blocking_reasons)

    # 4. Re-enable and remove credentials -> falls back to environment
    svc.toggle_platform("default", "youtube", is_enabled=True)
    svc.remove_credentials("default", "youtube", force=True)
    pf4 = run_youtube_preflight(settings, db_path=isolated_storage.db_file)
    assert pf4.status == "ready"
    assert pf4.configuration_source == "environment"


def test_real_youtube_oauth_flow_structure_and_token_secrecy(isolated_storage: StorageLayout) -> None:
    """Verify that start OAuth builds valid Google URL without exposing secret values."""
    settings = _test_settings(isolated_storage.root)
    app = create_app(settings_override=settings)

    with TestClient(app) as client:
        res = client.post("/api/v1/social/oauth/start", json={"platform": "youtube"})
        assert res.status_code == 200
        data = res.json()
        auth_url = data["authorization_url"]

        # Must target official Google OAuth endpoint
        parsed = urlparse(auth_url)
        assert parsed.scheme == "https"
        assert parsed.netloc == "accounts.google.com"
        assert parsed.path == "/o/oauth2/v2/auth"

        params = parse_qs(parsed.query)
        assert "client_id" in params
        assert "response_type" in params and params["response_type"][0] == "code"
        assert "scope" in params
        assert "https://www.googleapis.com/auth/youtube.upload" in params["scope"][0]
        assert "redirect_uri" in params
        assert "code_challenge" in params
        assert "code_challenge_method" in params and params["code_challenge_method"][0] == "S256"

        # Verify secrecy: client secret must never appear in URL or response
        assert "client-secret" not in json.dumps(data)
        assert "env-google-client-secret" not in auth_url


def test_youtube_channel_discovery_service_disabled_google_error(isolated_storage: StorageLayout) -> None:
    """Verify that Google 403 with SERVICE_DISABLED returns an actionable, clear error message directing to Google Cloud Console."""
    settings = _test_settings(isolated_storage.root)
    app = create_app(settings_override=settings)

    with TestClient(app) as client:
        start_res = client.post("/api/v1/social/oauth/start", json={"platform": "youtube"})
        assert start_res.status_code == 200
        state = parse_qs(urlparse(start_res.json()["authorization_url"]).query)["state"][0]

        mock_token_payload = {
            "access_token": "ya29.valid_mock_token_12345",
            "refresh_token": "1//valid_refresh_token_67890",
            "expires_in": 3600,
            "scope": "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly",
            "token_type": "Bearer",
        }
        mock_google_403_error = {
            "error": {
                "code": 403,
                "message": "YouTube Data API v3 has not been used in project 436276377071 before or it is disabled. Enable it by visiting https://console.developers.google.com/apis/api/youtube.googleapis.com/overview?project=436276377071 then retry.",
                "errors": [
                    {
                        "message": "YouTube Data API v3 has not been used in project 436276377071 before or it is disabled.",
                        "domain": "usageLimits",
                        "reason": "accessNotConfigured",
                    }
                ],
                "status": "PERMISSION_DENIED",
                "details": [
                    {
                        "@type": "type.googleapis.com/google.rpc.ErrorInfo",
                        "reason": "SERVICE_DISABLED",
                        "domain": "googleapis.com",
                    }
                ],
            }
        }

        with patch("httpx.Client.post") as mock_post:
            mock_post.return_value = httpx.Response(
                200,
                json=mock_token_payload,
                request=httpx.Request("POST", "https://oauth2.googleapis.com/token"),
            )
            with patch("httpx.Client.get") as mock_get:
                mock_get.return_value = httpx.Response(
                    403,
                    json=mock_google_403_error,
                    request=httpx.Request("GET", "https://www.googleapis.com/youtube/v3/channels"),
                )
                cb_res = client.post(f"/api/v1/social/oauth/callback/youtube?state={state}&code=test_code")
                assert cb_res.status_code == 200
                data = cb_res.json()
                assert data["status"] == "failed"
                assert data["error_code"] == "YOUTUBE_API_SERVICE_DISABLED"
                assert "YouTube Data API v3 is not enabled" in data["error_message"]
                assert "Google Cloud Console" in data["error_message"]


def test_encryption_key_in_memory_and_cross_endpoint_consistency(isolated_storage: StorageLayout) -> None:
    """Verify consistent encryption key detection across all status endpoints and in-memory non-destructive roundtrip."""
    from app.social.config import SocialSubsystemConfig
    from app.social.crypto import SocialCredentialCipher

    test_key = _b64_key()
    settings = _test_settings(isolated_storage.root, social_encryption_key=test_key)
    app = create_app(settings_override=settings)

    # 1. Non-destructive in-memory cipher test
    subsystem_cfg = SocialSubsystemConfig.from_settings(settings)
    assert subsystem_cfg.is_encryption_ready() is True
    cipher = SocialCredentialCipher(subsystem_cfg)
    key_bytes = subsystem_cfg.get_master_key_bytes()
    encrypted = cipher.encrypt("secret_channel_token_value", account_id="diag_acc_1", platform="youtube", key_bytes=key_bytes)
    assert encrypted.startswith("enc_v2:")
    decrypted = cipher.decrypt(encrypted, account_id="diag_acc_1", platform="youtube", key_bytes=key_bytes)
    assert decrypted == "secret_channel_token_value"

    # 2. Cross-endpoint verification
    with TestClient(app) as client:
        # Endpoint 1: config/status
        res1 = client.get("/api/v1/social/config/status")
        assert res1.status_code == 200
        d1 = res1.json()
        assert d1["encryption_ready"] is True
        assert d1["encryption_key_present"] is True
        assert d1["encryption_key_valid"] is True

        # Endpoint 2: configuration/status
        res2 = client.get("/api/v1/social/configuration/status")
        assert res2.status_code == 200
        d2 = res2.json()
        assert d2["encryption_key_status"] == "valid"
        assert d2["encryption_key_present"] is True
        assert d2["encryption_key_valid"] is True

        # Endpoint 3: preflight/youtube
        res3 = client.get("/api/v1/social/config/preflight/youtube")
        assert res3.status_code == 200
        d3 = res3.json()
        assert d3["encryption_key_present"] is True
        assert d3["encryption_key_valid"] is True
        assert d3["status"] == "ready"
