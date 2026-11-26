"""Stage 2 tests: Guided OAuth flows, multi-account discovery, security, revocation, and isolation."""

import base64
import json
import logging
import os
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.main import create_app
from app.social.config import SocialSubsystemConfig
from app.social.service import SocialService


def _b64_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")


def _oauth_settings(storage_root, **overrides) -> Settings:
    defaults = dict(
        storage_root=storage_root,
        social_publishing_enabled=True,
        social_encryption_key=_b64_key(),
        social_public_base_url="http://127.0.0.1:8000",
        social_frontend_base_url="http://127.0.0.1:5173",
        social_google_client_id="google-client-id",
        social_google_client_secret="google-client-secret",
        social_meta_app_id="meta-app-id",
        social_meta_app_secret="meta-app-secret",
        social_instagram_app_id="ig-app-id",
        social_instagram_app_secret="ig-app-secret",
    )
    defaults.update(overrides)
    return Settings(**defaults)


# -----------------------------------------------------------------------------
# 1. Missing Application Config & Redirect URI Validation
# -----------------------------------------------------------------------------

def test_oauth_start_missing_app_credentials_fails_closed(isolated_storage: StorageLayout) -> None:
    settings = _oauth_settings(
        isolated_storage.root,
        social_google_client_id="",
        social_google_client_secret="",
    )
    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        cfg_res = client.get("/api/v1/social/config/status")
        assert cfg_res.status_code == 200
        yt_cfg = next(p for p in cfg_res.json()["platforms"] if p["platform"] == "youtube")
        assert yt_cfg["configured"] is False
        assert "ZEZEDIT_SOCIAL_GOOGLE_CLIENT_ID" in yt_cfg["missing_fields"]
        assert "google-client-secret" not in json.dumps(cfg_res.json())

        start_res = client.post("/api/v1/social/oauth/start", json={"platform": "youtube"})
        assert start_res.status_code == 503


def test_oauth_start_rejects_arbitrary_redirect_uri(isolated_storage: StorageLayout) -> None:
    settings = _oauth_settings(isolated_storage.root)
    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        res = client.post(
            "/api/v1/social/oauth/start",
            json={"platform": "youtube", "redirect_uri": "https://evil.example.com/steal"},
        )
        assert res.status_code == 400
        assert "Redirect URI mismatch" in res.text


# -----------------------------------------------------------------------------
# 2. YouTube Multi-Channel Discovery, Idempotency, Refresh & Revoke
# -----------------------------------------------------------------------------

def test_youtube_oauth_multi_channel_and_token_secrecy(
    isolated_storage: StorageLayout, caplog
) -> None:
    settings = _oauth_settings(isolated_storage.root)
    service = SocialService(settings=settings, db_path=isolated_storage.db_file)

    secret_access = "ya29.mock_yt_access_secret_xyz"
    secret_refresh = "1//04_mock_yt_refresh_secret_xyz"
    auth_code = "4/0A_mock_auth_code_secret"

    def yt_handler(request: httpx.Request) -> httpx.Response:
        if "oauth2.googleapis.com/token" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "access_token": secret_access,
                    "refresh_token": secret_refresh,
                    "expires_in": 3600,
                    "scope": "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly",
                },
            )
        if "youtube/v3/channels" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "items": [
                        {"id": "UC_personal_1", "snippet": {"title": "Personal Channel"}},
                        {"id": "UC_ent_2", "snippet": {"title": "Entertainment Channel"}},
                    ]
                },
            )
        if "oauth2.googleapis.com/revoke" in str(request.url):
            return httpx.Response(200, json={})
        return httpx.Response(404)

    mock_client = httpx.Client(transport=httpx.MockTransport(yt_handler))
    with caplog.at_level(logging.DEBUG):
        start = service.start_oauth("youtube")
        parsed = urlparse(start.authorization_url)
        state = parse_qs(parsed.query)["state"][0]
        assert "code_challenge" in parse_qs(parsed.query)

        # Process callback with mocked Google provider
        session = service.handle_oauth_callback("youtube", state=state, code=auth_code, http_client=mock_client)
        assert session.status == "awaiting_selection"
        assert len(session.discovered_accounts) == 2

        # Idempotent repeated callback does not fail or duplicate
        session_repeat = service.handle_oauth_callback("youtube", state=state, code=auth_code, http_client=mock_client)
        assert session_repeat.status == "awaiting_selection"

        # Finalize both channels with custom labels
        finalized = service.finalize_oauth_session(
            session.session_id,
            selected_account_ids=["UC_personal_1", "UC_ent_2"],
            labels={"UC_personal_1": "My Personal YT", "UC_ent_2": "Shorts Hub"},
        )
        assert len(finalized.connected_accounts) == 2

        # Verify no secrets in serialized responses or logs
        dump = json.dumps([a.model_dump() for a in finalized.connected_accounts])
        assert secret_access not in dump
        assert secret_refresh not in dump
        assert auth_code not in dump
        assert settings.social_google_client_secret not in dump

        # Validate & disconnect first account (with revocation call)
        acc1_id = finalized.connected_accounts[0].id
        validated = service.validate_account(acc1_id, http_client=mock_client)
        assert validated.connection_status == "connected"
        assert validated.last_validated_at is not None

        assert service.disconnect_account(acc1_id, http_client=mock_client) is True
        assert len(service.list_connected_accounts()) == 1

    assert secret_access not in caplog.text
    assert secret_refresh not in caplog.text
    assert auth_code not in caplog.text
    mock_client.close()


def test_youtube_expired_token_refresh(isolated_storage: StorageLayout) -> None:
    settings = _oauth_settings(isolated_storage.root)
    service = SocialService(settings=settings, db_path=isolated_storage.db_file)

    acc = service.connect_account(
        # Connect initially via service, then backdate expiry in DB
        __import__("app.social.schemas", fromlist=["SocialAccountConnectRequest"]).SocialAccountConnectRequest(
            platform="youtube",
            account_name="Expired Channel",
            account_id="UC_exp_1",
            access_token="old_expired_token",
            refresh_token="valid_refresh_token",
            expires_in_seconds=60,
        )
    )
    past = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    with sqlite_session(isolated_storage.db_file) as conn:
        conn.execute("UPDATE social_accounts SET token_expires_at = ? WHERE id = ?", (past, acc.id))

    assert service.get_account(acc.id).connection_status == "expired"

    def refresh_handler(request: httpx.Request) -> httpx.Response:
        if "oauth2.googleapis.com/token" in str(request.url):
            return httpx.Response(200, json={"access_token": "brand_new_access_token", "expires_in": 3600})
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(refresh_handler)) as mc:
        refreshed = service.validate_account(acc.id, http_client=mc)
        assert refreshed.connection_status == "connected"
        assert refreshed.is_expired is False


# -----------------------------------------------------------------------------
# 3. Instagram Business vs Unsupported Personal Account
# -----------------------------------------------------------------------------

def test_instagram_business_supported_and_personal_rejected(isolated_storage: StorageLayout) -> None:
    settings = _oauth_settings(isolated_storage.root)
    service = SocialService(settings=settings, db_path=isolated_storage.db_file)

    def ig_personal_handler(request: httpx.Request) -> httpx.Response:
        if "api.instagram.com/oauth/access_token" in str(request.url):
            return httpx.Response(200, json={"access_token": "ig_short_tok", "user_id": "12345"})
        if "graph.instagram.com/access_token" in str(request.url):
            return httpx.Response(200, json={"access_token": "ig_long_tok", "expires_in": 5184000})
        if "graph.instagram.com/me" in str(request.url):
            return httpx.Response(200, json={"id": "ig_p_1", "username": "personal_user", "account_type": "PERSONAL"})
        return httpx.Response(404)

    start1 = service.start_oauth("instagram")
    state1 = parse_qs(urlparse(start1.authorization_url).query)["state"][0]
    with httpx.Client(transport=httpx.MockTransport(ig_personal_handler)) as mc:
        sess1 = service.handle_oauth_callback("instagram", state=state1, code="ig_code_1", http_client=mc)
    assert sess1.discovered_accounts[0].eligible is False
    assert "Personal Instagram accounts" in (sess1.discovered_accounts[0].eligibility_reason or "")

    with pytest.raises(Exception) as exc_info:
        service.finalize_oauth_session(sess1.session_id, selected_account_ids=["ig_p_1"])
    assert "UNSUPPORTED_ACCOUNT_TYPE" in str(getattr(exc_info.value, "code", ""))

    # Now test Business account
    def ig_biz_handler(request: httpx.Request) -> httpx.Response:
        if "api.instagram.com/oauth/access_token" in str(request.url):
            return httpx.Response(200, json={"access_token": "ig_short_tok2", "user_id": "999"})
        if "graph.instagram.com/access_token" in str(request.url):
            return httpx.Response(200, json={"access_token": "ig_long_tok2", "expires_in": 5184000})
        if "graph.instagram.com/me" in str(request.url):
            return httpx.Response(200, json={"id": "ig_biz_1", "username": "studio_creator", "account_type": "BUSINESS"})
        return httpx.Response(404)

    start2 = service.start_oauth("instagram")
    state2 = parse_qs(urlparse(start2.authorization_url).query)["state"][0]
    with httpx.Client(transport=httpx.MockTransport(ig_biz_handler)) as mc:
        sess2 = service.handle_oauth_callback("instagram", state=state2, code="ig_code_2", http_client=mc)
    assert sess2.discovered_accounts[0].eligible is True
    fin2 = service.finalize_oauth_session(sess2.session_id, selected_account_ids=["ig_biz_1"])
    assert fin2.connected_accounts[0].account_type == "business"


# -----------------------------------------------------------------------------
# 4. Facebook Multiple Pages Discovery & Missing Permissions
# -----------------------------------------------------------------------------

def test_facebook_multiple_pages_discovery_and_missing_permissions(isolated_storage: StorageLayout) -> None:
    settings = _oauth_settings(isolated_storage.root)
    service = SocialService(settings=settings, db_path=isolated_storage.db_file)

    def fb_handler(request: httpx.Request) -> httpx.Response:
        if "oauth/access_token" in str(request.url):
            return httpx.Response(200, json={"access_token": "fb_user_tok", "expires_in": 5184000})
        if "/me/accounts" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "pg_1", "name": "Page A", "tasks": ["CREATE_CONTENT", "MODERATE"], "access_token": "pg_tok_a"},
                        {"id": "pg_2", "name": "Page B", "tasks": ["MANAGE"], "access_token": "pg_tok_b"},
                        {"id": "pg_ro", "name": "ReadOnly Page", "tasks": ["ANALYZE"], "access_token": "pg_tok_ro"},
                    ]
                },
            )
        return httpx.Response(404)

    start = service.start_oauth("facebook")
    state = parse_qs(urlparse(start.authorization_url).query)["state"][0]
    with httpx.Client(transport=httpx.MockTransport(fb_handler)) as mc:
        sess = service.handle_oauth_callback("facebook", state=state, code="fb_code", http_client=mc)

    by_id = {d.account_id: d for d in sess.discovered_accounts}
    assert by_id["pg_1"].eligible is True
    assert by_id["pg_2"].eligible is True
    assert by_id["pg_ro"].eligible is False

    fin = service.finalize_oauth_session(sess.session_id, selected_account_ids=["pg_1", "pg_2"])
    assert len(fin.connected_accounts) == 2


# -----------------------------------------------------------------------------
# 5. Cancellation, Invalid State & Ownership Isolation
# -----------------------------------------------------------------------------

def test_oauth_cancellation_invalid_state_and_owner_isolation(isolated_storage: StorageLayout) -> None:
    settings = _oauth_settings(isolated_storage.root)
    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        # Start OAuth as owner_a
        start_res = client.post(
            "/api/v1/social/oauth/start",
            json={"platform": "youtube"},
            headers={"X-ZezEdit-Owner": "owner_a"},
        )
        assert start_res.status_code == 200
        sid = start_res.json()["session_id"]
        state = parse_qs(urlparse(start_res.json()["authorization_url"]).query)["state"][0]

        # Owner B cannot inspect Owner A's session
        b_res = client.get(f"/api/v1/social/oauth/sessions/{sid}", headers={"X-ZezEdit-Owner": "owner_b"})
        assert b_res.status_code == 404

        # Invalid state rejected
        bad_state = client.post("/api/v1/social/oauth/callback/youtube?state=wrong_state&code=abc")
        assert bad_state.status_code == 400

        # Provider cancellation recorded safely
        cancel_res = client.post(f"/api/v1/social/oauth/callback/youtube?state={state}&error=access_denied")
        assert cancel_res.status_code == 200
        assert cancel_res.json()["status"] == "cancelled"


def test_youtube_preflight_diagnostic(isolated_storage: StorageLayout) -> None:
    from app.social.preflight import run_youtube_preflight

    # 1. When disabled
    disabled_settings = _oauth_settings(isolated_storage.root, social_publishing_enabled=False)
    dis_res = run_youtube_preflight(disabled_settings)
    assert dis_res.feature_flag_enabled is False
    assert dis_res.status == "disabled"
    assert any("ZEZEDIT_SOCIAL_PUBLISHING_ENABLED" in r for r in dis_res.blocking_reasons)

    # 2. When missing credentials and key
    missing_settings = _oauth_settings(
        isolated_storage.root,
        social_encryption_key="",
        social_google_client_id="",
        social_google_client_secret="",
    )
    blk_res = run_youtube_preflight(missing_settings)
    assert blk_res.feature_flag_enabled is True
    assert blk_res.encryption_key_present is False
    assert blk_res.google_client_id_present is False
    assert blk_res.google_client_secret_present is False
    assert blk_res.status == "blocked"
    assert len(blk_res.blocking_reasons) >= 3

    # 3. When fully configured
    ready_settings = _oauth_settings(isolated_storage.root)
    ready_res = run_youtube_preflight(ready_settings)
    assert ready_res.feature_flag_enabled is True
    assert ready_res.encryption_key_present is True
    assert ready_res.encryption_key_valid is True
    assert ready_res.google_client_id_present is True
    assert ready_res.google_client_secret_present is True
    assert ready_res.status == "ready"
    assert len(ready_res.blocking_reasons) == 0

    # 4. Via HTTP endpoint
    app = create_app(settings_override=ready_settings)
    with TestClient(app) as client:
        ep_res = client.get("/api/v1/social/config/preflight/youtube")
        assert ep_res.status_code == 200
        data = ep_res.json()
        assert data["status"] == "ready"
        assert data["redirect_uri"] == "http://127.0.0.1:8000/api/v1/social/oauth/callback/youtube"
        assert "https://www.googleapis.com/auth/youtube.upload" in data["required_scopes"]
        assert "google-client-secret" not in json.dumps(data)

