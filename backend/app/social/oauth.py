"""OAuth 2.0 authorization, PKCE, account discovery, token refresh, and revocation for Social Accounts."""

import base64
import hashlib
import json
import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

import httpx

from app.core.errors import AppError, NotFoundError, ValidationError
from app.db.connection import sqlite_session
from app.social.config import PlatformOAuthCredentials, SocialSubsystemConfig
from app.social.crypto import (
    CredentialDecryptionError,
    InvalidCredentialFormatError,
    LegacyCredentialError,
    SocialCredentialCipher,
)
from app.social.schemas import (
    DiscoveredAccountItem,
    OAuthSessionStatusResponse,
    OAuthStartResponse,
    TroubleshootingItemResponse,
)

logger = logging.getLogger("zezedit.social.oauth")

YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]
INSTAGRAM_LOGIN_SCOPES = [
    "instagram_business_basic",
    "instagram_business_content_publish",
]
INSTAGRAM_META_SCOPES = [
    "instagram_basic",
    "instagram_content_publish",
    "pages_show_list",
    "pages_read_engagement",
]
FACEBOOK_SCOPES = [
    "pages_show_list",
    "pages_read_engagement",
    "pages_manage_posts",
    "publish_video",
]

TROUBLESHOOTING_GUIDE: List[TroubleshootingItemResponse] = [
    TroubleshootingItemResponse(
        code="google_auth_cancelled",
        title="Google authorization cancelled",
        platforms=["youtube"],
        cause="You closed the Google sign-in window or clicked Cancel before granting access.",
        resolution="Click 'Retry Authorization' and complete the Google consent screen.",
    ),
    TroubleshootingItemResponse(
        code="wrong_google_account",
        title="Wrong Google account selected",
        platforms=["youtube"],
        cause="You signed in with a Google account that does not manage your target YouTube channel.",
        resolution="Restart the wizard and choose the Google account that owns or manages the desired channel.",
    ),
    TroubleshootingItemResponse(
        code="no_youtube_channel",
        title="No eligible YouTube channel found",
        platforms=["youtube"],
        cause="The authorized Google account does not have an active YouTube channel.",
        resolution="Create a YouTube channel on YouTube.com with that Google account, then click Retry.",
    ),
    TroubleshootingItemResponse(
        code="meta_auth_cancelled",
        title="Meta authorization cancelled",
        platforms=["instagram", "facebook"],
        cause="The Meta authorization dialog was cancelled or denied.",
        resolution="Restart the connection wizard and approve the requested permissions.",
    ),
    TroubleshootingItemResponse(
        code="instagram_unsupported_type",
        title="Instagram account type unsupported",
        platforms=["instagram"],
        cause="Personal Instagram accounts cannot use Meta's Content Publishing API.",
        resolution="Switch your Instagram account to a Business or Creator account in Instagram Settings, or use Manual Upload Fallback.",
    ),
    TroubleshootingItemResponse(
        code="facebook_page_missing",
        title="No Facebook Page found",
        platforms=["facebook"],
        cause="Your Facebook profile does not manage any Facebook Pages. Personal profiles cannot receive direct API video uploads.",
        resolution="Create a Facebook Page or request Admin/Editor access to an existing Page, then reconnect.",
    ),
    TroubleshootingItemResponse(
        code="missing_page_permissions",
        title="Missing Facebook Page permissions",
        platforms=["facebook", "instagram"],
        cause="Required Page publishing permissions (CREATE_CONTENT / publish_video / pages_manage_posts) were unchecked.",
        resolution="Reconnect and ensure all requested Pages and permissions remain checked in the Meta dialog.",
    ),
    TroubleshootingItemResponse(
        code="app_config_incomplete",
        title="Application configuration incomplete",
        platforms=["youtube", "instagram", "facebook"],
        cause="One-time ZEZEdit OAuth client ID/secret or ZEZEDIT_SOCIAL_ENCRYPTION_KEY is not configured.",
        resolution="Ask the administrator to configure the missing environment variables listed in the Setup Guide.",
    ),
    TroubleshootingItemResponse(
        code="redirect_uri_mismatch",
        title="OAuth redirect URI mismatch",
        platforms=["youtube", "instagram", "facebook"],
        cause="The callback URL configured in Google Cloud Console or Meta App Dashboard does not match ZEZEdit's callback URL.",
        resolution="Register the exact callback URL shown in the Platform Configuration panel inside your developer app settings.",
    ),
    TroubleshootingItemResponse(
        code="oauth_state_mismatch",
        title="OAuth state invalid or expired",
        platforms=["youtube", "instagram", "facebook"],
        cause="The authorization session expired (15-minute limit) or CSRF state verification failed.",
        resolution="Close this message and start a fresh connection attempt from the wizard.",
    ),
    TroubleshootingItemResponse(
        code="token_expired",
        title="Authorization token expired",
        platforms=["youtube", "instagram", "facebook"],
        cause="The platform access token expired or was invalidated (e.g., password change or 60-day Meta token expiry).",
        resolution="Click 'Reconnect' on the account card to re-authorize cleanly.",
    ),
    TroubleshootingItemResponse(
        code="provider_unavailable",
        title="Provider temporarily unavailable",
        platforms=["youtube", "instagram", "facebook"],
        cause="Google or Meta OAuth/API endpoints returned a temporary network or upstream error.",
        resolution="Wait a moment and click Retry. Your existing account metadata remains safe.",
    ),
]


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


class SocialOAuthManager:
    """Manages secure OAuth 2.0 connection flows and server-side credential discovery."""

    def __init__(self, config: SocialSubsystemConfig, db_path: Path) -> None:
        self.config = config
        self.db_path = db_path
        self.cipher = SocialCredentialCipher(config)

    def _resolve_creds(
        self,
        platform: str,
        *,
        owner_key: str = "default",
        redirect_uri: Optional[str] = None,
    ) -> PlatformOAuthCredentials:
        """Resolve active OAuth credentials: database first, falling back to environment."""
        try:
            from app.social.configuration import SocialPlatformConfigRepository

            repo = SocialPlatformConfigRepository(self.db_path)
            db_plat = "meta" if platform in ("instagram", "facebook") else "youtube"
            db_cred = repo.get_credential(owner_key, db_plat)
            if db_cred:
                if not db_cred.is_enabled:
                    raise AppError(
                        code="SOCIAL_PLATFORM_DISABLED",
                        message=f"Integration for '{platform}' is currently disabled in the Social Platform Configuration Center.",
                        status_code=403,
                        details={"platform": platform},
                    )
                key_bytes = self.config.get_master_key_bytes()
                validated_redirect = self.config.validate_redirect_uri(platform, redirect_uri)
                secret = self.cipher.decrypt(
                    db_cred.client_secret_enc,
                    account_id=f"app_{db_plat}",
                    platform=db_plat,
                    key_bytes=key_bytes,
                )
                auth_mode = "google" if platform == "youtube" else "facebook_business"
                return PlatformOAuthCredentials(
                    platform=platform,
                    client_id=db_cred.client_id,
                    client_secret=secret,
                    redirect_uri=validated_redirect,
                    auth_mode=auth_mode,
                )
        except AppError:
            raise
        except Exception as exc:
            logger.warning("Could not resolve credentials from database, falling back to config: %s", exc)

        return self.config.require_platform_oauth(platform, redirect_uri=redirect_uri)

    def start_oauth(
        self,
        platform: str,
        *,
        owner_key: str = "default",
        redirect_uri: Optional[str] = None,
    ) -> OAuthStartResponse:
        """Validate configuration, create an OAuth session with state + PKCE, and return auth URL."""
        creds = self._resolve_creds(platform, owner_key=owner_key, redirect_uri=redirect_uri)
        key_bytes = self.config.get_master_key_bytes()

        session_id = f"oas_{uuid.uuid4().hex[:14]}"
        state = secrets.token_urlsafe(32)
        code_verifier = secrets.token_urlsafe(64)
        code_challenge = _pkce_challenge(code_verifier)

        now = datetime.now(timezone.utc)
        expires_at = (now + timedelta(minutes=15)).isoformat()
        now_iso = now.isoformat()

        enc_verifier = self.cipher.encrypt(
            code_verifier,
            account_id=session_id,
            platform=platform,
            key_bytes=key_bytes,
        )

        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO social_oauth_sessions (
                    id, owner_key, platform, state, code_verifier_enc, redirect_uri,
                    status, expires_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'awaiting_authorization', ?, ?, ?)
                """,
                (
                    session_id,
                    owner_key,
                    platform,
                    state,
                    enc_verifier,
                    creds.redirect_uri,
                    expires_at,
                    now_iso,
                    now_iso,
                ),
            )

        auth_url, scopes = self._build_authorization_url(creds, state=state, code_challenge=code_challenge)
        return OAuthStartResponse(
            session_id=session_id,
            platform=platform,
            authorization_url=auth_url,
            redirect_uri=creds.redirect_uri,
            scopes=scopes,
            expires_at=expires_at,
        )

    def _build_authorization_url(
        self,
        creds: PlatformOAuthCredentials,
        *,
        state: str,
        code_challenge: str,
    ) -> tuple[str, List[str]]:
        if creds.platform == "youtube":
            scopes = YOUTUBE_SCOPES
            params = {
                "client_id": creds.client_id,
                "redirect_uri": creds.redirect_uri,
                "response_type": "code",
                "scope": " ".join(scopes),
                "access_type": "offline",
                "prompt": "consent",
                "include_granted_scopes": "true",
                "state": state,
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
            }
            return f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}", scopes

        if creds.platform == "instagram":
            if creds.auth_mode == "instagram_login":
                scopes = INSTAGRAM_LOGIN_SCOPES
                params = {
                    "client_id": creds.client_id,
                    "redirect_uri": creds.redirect_uri,
                    "response_type": "code",
                    "scope": ",".join(scopes),
                    "state": state,
                }
                return f"https://www.instagram.com/oauth/authorize?{urlencode(params)}", scopes

            scopes = INSTAGRAM_META_SCOPES
            params = {
                "client_id": creds.client_id,
                "redirect_uri": creds.redirect_uri,
                "response_type": "code",
                "scope": ",".join(scopes),
                "state": state,
            }
            return f"https://www.facebook.com/v21.0/dialog/oauth?{urlencode(params)}", scopes

        scopes = FACEBOOK_SCOPES
        params = {
            "client_id": creds.client_id,
            "redirect_uri": creds.redirect_uri,
            "response_type": "code",
            "scope": ",".join(scopes),
            "state": state,
        }
        return f"https://www.facebook.com/v21.0/dialog/oauth?{urlencode(params)}", scopes

    def handle_callback(
        self,
        platform: str,
        *,
        state: str,
        code: Optional[str] = None,
        error: Optional[str] = None,
        error_description: Optional[str] = None,
        http_client: Optional[httpx.Client] = None,
    ) -> OAuthSessionStatusResponse:
        """Process OAuth callback, validate state/CSRF, exchange code, and discover accounts."""
        if not state or not state.strip():
            raise ValidationError("Missing OAuth state parameter.")

        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM social_oauth_sessions WHERE state = ? AND platform = ?",
                (state.strip(), platform),
            ).fetchone()

        if not row:
            raise AppError(
                code="OAUTH_STATE_MISMATCH",
                message="Invalid or unknown OAuth state parameter.",
                status_code=400,
            )

        session_id = row["id"]
        owner_key = row["owner_key"]
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()

        # Idempotent handling if callback is hit repeatedly for already-processed session
        if row["status"] in ("awaiting_selection", "completed"):
            return self.get_session_status(session_id, owner_key=owner_key)

        exp_dt = datetime.fromisoformat(row["expires_at"])
        if exp_dt.tzinfo is None:
            exp_dt = exp_dt.replace(tzinfo=timezone.utc)
        if now > exp_dt:
            self._update_session_error(
                session_id,
                status="failed",
                error_code="OAUTH_STATE_EXPIRED",
                error_message="Authorization session expired. Please start again.",
            )
            return self.get_session_status(session_id, owner_key=owner_key)

        if error:
            err_lower = error.lower()
            is_cancelled = "denied" in err_lower or "cancel" in err_lower
            self._update_session_error(
                session_id,
                status="cancelled" if is_cancelled else "failed",
                error_code="OAUTH_CANCELLED" if is_cancelled else "OAUTH_PROVIDER_ERROR",
                error_message=error_description or f"Authorization was not completed ({error}).",
            )
            return self.get_session_status(session_id, owner_key=owner_key)

        if not code or not code.strip():
            self._update_session_error(
                session_id,
                status="failed",
                error_code="OAUTH_CODE_MISSING",
                error_message="Authorization code missing from provider callback.",
            )
            return self.get_session_status(session_id, owner_key=owner_key)

        creds = self._resolve_creds(platform, owner_key=owner_key, redirect_uri=row["redirect_uri"])
        key_bytes = self.config.get_master_key_bytes()
        code_verifier = self.cipher.decrypt(
            row["code_verifier_enc"],
            account_id=session_id,
            platform=platform,
            key_bytes=key_bytes,
        )

        client = http_client or httpx.Client(timeout=30.0)
        close_client = http_client is None
        try:
            discovered_payload = self._exchange_and_discover(
                client=client,
                creds=creds,
                code=code.strip(),
                code_verifier=code_verifier,
            )
        except AppError as exc:
            self._update_session_error(
                session_id,
                status="failed",
                error_code=exc.code,
                error_message=exc.message,
            )
            return self.get_session_status(session_id, owner_key=owner_key)
        except Exception as exc:
            logger.error("OAuth discovery failed for session=%s platform=%s: %s", session_id, platform, type(exc).__name__)
            self._update_session_error(
                session_id,
                status="failed",
                error_code="TEMPORARILY_UNAVAILABLE",
                error_message="Could not complete authorization with provider. Please try again.",
            )
            return self.get_session_status(session_id, owner_key=owner_key)
        finally:
            if close_client:
                client.close()

        if not discovered_payload:
            err_code = "NO_ELIGIBLE_CHANNEL" if platform == "youtube" else "NO_ELIGIBLE_ACCOUNT"
            err_msg = (
                "No YouTube channels were found on this Google account."
                if platform == "youtube"
                else f"No eligible {platform.capitalize()} accounts/Pages were discovered."
            )
            self._update_session_error(session_id, status="failed", error_code=err_code, error_message=err_msg)
            return self.get_session_status(session_id, owner_key=owner_key)

        enc_discovered = self.cipher.encrypt(
            json.dumps(discovered_payload),
            account_id=session_id,
            platform=platform,
            key_bytes=key_bytes,
        )

        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                UPDATE social_oauth_sessions
                SET status = 'awaiting_selection',
                    discovered_accounts_enc = ?,
                    error_code = NULL,
                    error_message = NULL,
                    updated_at = ?
                WHERE id = ?
                """,
                (enc_discovered, now_iso, session_id),
            )

        return self.get_session_status(session_id, owner_key=owner_key)

    def _exchange_and_discover(
        self,
        *,
        client: httpx.Client,
        creds: PlatformOAuthCredentials,
        code: str,
        code_verifier: str,
    ) -> List[Dict[str, Any]]:
        """Exchange code for tokens and discover eligible accounts/channels/Pages."""
        if creds.platform == "youtube":
            token_res = client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "code": code,
                    "client_id": creds.client_id,
                    "client_secret": creds.client_secret,
                    "redirect_uri": creds.redirect_uri,
                    "grant_type": "authorization_code",
                    "code_verifier": code_verifier,
                },
            )
            if token_res.status_code >= 400:
                raise AppError(
                    code="GOOGLE_TOKEN_EXCHANGE_FAILED",
                    message="Google rejected the authorization code exchange.",
                    status_code=502,
                )
            tok = token_res.json()
            access_token = tok.get("access_token", "")
            refresh_token = tok.get("refresh_token")
            expires_in = tok.get("expires_in", 3600)
            granted_scopes = (tok.get("scope") or "").split()

            if not access_token:
                raise AppError(code="GOOGLE_TOKEN_MISSING", message="Google did not return an access token.", status_code=502)

            ch_res = client.get(
                "https://www.googleapis.com/youtube/v3/channels",
                params={"part": "snippet,contentDetails,statistics", "mine": "true"},
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if ch_res.status_code >= 400:
                google_msg = ""
                google_reason = ""
                try:
                    err_payload = ch_res.json().get("error", {})
                    google_msg = str(err_payload.get("message", "")).strip()
                    err_items = err_payload.get("errors", [])
                    if err_items and isinstance(err_items, list) and isinstance(err_items[0], dict):
                        google_reason = err_items[0].get("reason", "")
                    details_items = err_payload.get("details", [])
                    if not google_reason and details_items and isinstance(details_items, list) and isinstance(details_items[0], dict):
                        google_reason = details_items[0].get("reason", "")
                except Exception:
                    pass

                # Sanitize client secret or tokens from message
                sanitized_msg = google_msg
                if creds.client_secret:
                    sanitized_msg = sanitized_msg.replace(creds.client_secret, "[REDACTED]")
                if access_token:
                    sanitized_msg = sanitized_msg.replace(access_token, "[REDACTED]")

                is_api_disabled = (
                    google_reason in ("SERVICE_DISABLED", "accessNotConfigured")
                    or "disabled" in sanitized_msg.lower()
                    or "has not been used in project" in sanitized_msg.lower()
                )

                if is_api_disabled:
                    code = "YOUTUBE_API_SERVICE_DISABLED"
                    msg = (
                        "YouTube Data API v3 is not enabled in your Google Cloud Console project. "
                        "Please open Google Cloud Console -> APIs & Services -> Library, search 'YouTube Data API v3', "
                        "click 'Enable', and retry authorization."
                    )
                elif google_reason == "insufficientPermissions":
                    code = "YOUTUBE_INSUFFICIENT_PERMISSIONS"
                    msg = f"Google rejected channel access (insufficient permissions): {sanitized_msg}"
                elif sanitized_msg:
                    code = "YOUTUBE_CHANNEL_DISCOVERY_FAILED"
                    msg = f"Google rejected channel query ({ch_res.status_code}): {sanitized_msg}"
                else:
                    code = "YOUTUBE_CHANNEL_DISCOVERY_FAILED"
                    msg = f"Failed to retrieve YouTube channels from Google (HTTP {ch_res.status_code})."

                logger.error(
                    "YouTube channel discovery failed (status=%d, reason=%s): %s",
                    ch_res.status_code,
                    google_reason or "unknown",
                    sanitized_msg or "No error payload",
                )
                raise AppError(
                    code=code,
                    message=msg,
                    status_code=502,
                    details={"google_status": ch_res.status_code, "google_reason": google_reason},
                )
            channels = ch_res.json().get("items", [])
            has_upload = "https://www.googleapis.com/auth/youtube.upload" in granted_scopes or "https://www.googleapis.com/auth/youtube" in granted_scopes
            results: List[Dict[str, Any]] = []
            for ch in channels:
                snippet = ch.get("snippet", {})
                thumb = (snippet.get("thumbnails", {}).get("default") or {}).get("url")
                results.append(
                    {
                        "account_id": ch["id"],
                        "account_name": snippet.get("title") or ch["id"],
                        "account_type": "youtube_channel",
                        "eligible": True if (not granted_scopes or has_upload) else False,
                        "eligibility_reason": None if (not granted_scopes or has_upload) else "Missing youtube.upload permission.",
                        "thumbnail_url": thumb,
                        "granted_scopes": granted_scopes or YOUTUBE_SCOPES,
                        "access_token": access_token,
                        "refresh_token": refresh_token,
                        "expires_in_seconds": expires_in,
                        "metadata": {
                            "custom_url": snippet.get("customUrl"),
                            "subscriber_count": (ch.get("statistics") or {}).get("subscriberCount"),
                        },
                    }
                )
            return results

        if creds.platform == "instagram":
            if creds.auth_mode == "instagram_login":
                token_res = client.post(
                    "https://api.instagram.com/oauth/access_token",
                    data={
                        "client_id": creds.client_id,
                        "client_secret": creds.client_secret,
                        "grant_type": "authorization_code",
                        "redirect_uri": creds.redirect_uri,
                        "code": code,
                    },
                )
                if token_res.status_code >= 400:
                    raise AppError(
                        code="INSTAGRAM_TOKEN_EXCHANGE_FAILED",
                        message="Instagram rejected the authorization code exchange.",
                        status_code=502,
                    )
                short_tok = token_res.json()
                access_token = short_tok.get("access_token", "")
                expires_in = 3600

                # Attempt exchange for 60-day long-lived token
                ll_res = client.get(
                    "https://graph.instagram.com/access_token",
                    params={
                        "grant_type": "ig_exchange_token",
                        "client_secret": creds.client_secret,
                        "access_token": access_token,
                    },
                )
                if ll_res.status_code == 200 and ll_res.json().get("access_token"):
                    access_token = ll_res.json()["access_token"]
                    expires_in = ll_res.json().get("expires_in", 5184000)

                me_res = client.get(
                    "https://graph.instagram.com/me",
                    params={"fields": "id,username,name,account_type", "access_token": access_token},
                )
                if me_res.status_code >= 400:
                    raise AppError(
                        code="INSTAGRAM_PROFILE_FAILED",
                        message="Failed to inspect Instagram account profile.",
                        status_code=502,
                    )
                me = me_res.json()
                acct_type = (me.get("account_type") or "PERSONAL").upper()
                eligible = acct_type in ("BUSINESS", "MEDIA_CREATOR", "CREATOR")
                return [
                    {
                        "account_id": str(me.get("id") or short_tok.get("user_id")),
                        "account_name": me.get("username") or me.get("name") or "Instagram Account",
                        "account_type": acct_type.lower(),
                        "eligible": eligible,
                        "eligibility_reason": (
                            None
                            if eligible
                            else "Personal Instagram accounts are not supported by the Content Publishing API. Convert to Business or Creator, or use Manual Upload Fallback."
                        ),
                        "thumbnail_url": None,
                        "granted_scopes": INSTAGRAM_LOGIN_SCOPES,
                        "access_token": access_token,
                        "refresh_token": None,
                        "expires_in_seconds": expires_in,
                        "metadata": {"auth_mode": "instagram_login", "account_type": acct_type},
                    }
                ]

            # Facebook Login for Business -> linked instagram_business_account discovery
            user_token, expires_in = self._exchange_meta_code(client, creds, code)
            access_token, expires_in, _ = self._upgrade_meta_user_token(client, creds, user_token, expires_in)
            pages_res = client.get(
                "https://graph.facebook.com/v21.0/me/accounts",
                params={
                    "fields": "id,name,instagram_business_account{id,username,name,profile_picture_url}",
                    "access_token": access_token,
                },
            )
            if pages_res.status_code >= 400:
                err_detail = self._extract_meta_error_message(pages_res)
                raise AppError(
                    code="META_DISCOVERY_FAILED",
                    message=f"Failed to retrieve linked Instagram Business accounts from Meta: {err_detail}" if err_detail else "Failed to retrieve linked Instagram Business accounts from Meta.",
                    status_code=502,
                )
            results = []
            for page in pages_res.json().get("data", []):
                ig = page.get("instagram_business_account")
                if ig:
                    results.append(
                        {
                            "account_id": ig["id"],
                            "account_name": ig.get("username") or ig.get("name") or ig["id"],
                            "account_type": "business",
                            "eligible": True,
                            "eligibility_reason": None,
                            "thumbnail_url": ig.get("profile_picture_url"),
                            "granted_scopes": INSTAGRAM_META_SCOPES,
                            "access_token": access_token,
                            "refresh_token": None,
                            "expires_in_seconds": expires_in,
                            "metadata": {
                                "auth_mode": "facebook_login",
                                "linked_page_id": page["id"],
                                "linked_page_name": page.get("name"),
                            },
                        }
                    )
            return results

        # Facebook Pages
        user_token, expires_in = self._exchange_meta_code(client, creds, code)
        long_lived_token, long_expires_in, is_long_lived = self._upgrade_meta_user_token(
            client, creds, user_token, expires_in
        )
        pages_res = client.get(
            "https://graph.facebook.com/v21.0/me/accounts",
            params={"fields": "id,name,tasks,access_token", "access_token": long_lived_token},
        )
        if pages_res.status_code >= 400:
            err_detail = self._extract_meta_error_message(pages_res)
            raise AppError(
                code="FACEBOOK_PAGE_DISCOVERY_FAILED",
                message=f"Failed to retrieve managed Facebook Pages: {err_detail}" if err_detail else "Failed to retrieve managed Facebook Pages.",
                status_code=502,
            )
        results = []
        for page in pages_res.json().get("data", []):
            tasks = page.get("tasks") or []
            page_token = page.get("access_token")
            can_publish = ("CREATE_CONTENT" in tasks or "MANAGE" in tasks or not tasks) and bool(page_token)
            results.append(
                {
                    "account_id": page["id"],
                    "account_name": page.get("name") or page["id"],
                    "account_type": "facebook_page",
                    "eligible": can_publish,
                    "eligibility_reason": (
                        None
                        if can_publish
                        else "Missing CREATE_CONTENT / Page Access Token permission for this Page."
                    ),
                    "thumbnail_url": None,
                    "granted_scopes": FACEBOOK_SCOPES,
                    "access_token": page_token or long_lived_token,
                    "refresh_token": None,
                    "expires_in_seconds": None if (is_long_lived and page_token) else long_expires_in,
                    "metadata": {"tasks": tasks, "long_lived_page_token": bool(is_long_lived and page_token)},
                }
            )
        return results

    @staticmethod
    def _extract_meta_error_message(res: httpx.Response) -> str:
        try:
            err = (res.json() or {}).get("error") or {}
            msg = str(err.get("message") or "").strip()
            code = err.get("code")
            if msg and code is not None:
                return f"{msg} (Meta error {code})"
            return msg
        except Exception:
            return ""

    def _upgrade_meta_user_token(
        self,
        client: httpx.Client,
        creds: PlatformOAuthCredentials,
        short_token: str,
        expires_in: int,
    ) -> tuple[str, int, bool]:
        """Best-effort exchange for a long-lived Meta user token so /me/accounts yields non-expiring Page tokens."""
        try:
            res = client.get(
                "https://graph.facebook.com/v21.0/oauth/access_token",
                params={
                    "grant_type": "fb_exchange_token",
                    "client_id": creds.client_id,
                    "client_secret": creds.client_secret,
                    "fb_exchange_token": short_token,
                },
            )
            if res.status_code == 200:
                tok = res.json()
                long_tok = str(tok.get("access_token") or "").strip()
                if long_tok:
                    return long_tok, int(tok.get("expires_in", 5184000)), True
        except Exception:
            pass
        return short_token, expires_in, False

    def _exchange_meta_code(self, client: httpx.Client, creds: PlatformOAuthCredentials, code: str) -> tuple[str, int]:
        token_res = client.get(
            "https://graph.facebook.com/v21.0/oauth/access_token",
            params={
                "client_id": creds.client_id,
                "client_secret": creds.client_secret,
                "redirect_uri": creds.redirect_uri,
                "code": code,
            },
        )
        if token_res.status_code >= 400:
            err_detail = self._extract_meta_error_message(token_res)
            raise AppError(
                code="META_TOKEN_EXCHANGE_FAILED",
                message=f"Meta rejected the authorization code exchange: {err_detail}" if err_detail else "Meta rejected the authorization code exchange.",
                status_code=502,
            )
        tok = token_res.json()
        access_token = tok.get("access_token", "")
        if not access_token:
            raise AppError(code="META_TOKEN_MISSING", message="Meta did not return an access token.", status_code=502)
        return access_token, int(tok.get("expires_in", 5184000))

    def get_session_status(self, session_id: str, *, owner_key: str = "default") -> OAuthSessionStatusResponse:
        """Return safe OAuth session status and discovered accounts (without secrets/tokens)."""
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM social_oauth_sessions WHERE id = ? AND owner_key = ?",
                (session_id, owner_key),
            ).fetchone()
        if not row:
            raise NotFoundError(f"OAuth session '{session_id}' not found.")

        discovered_items: List[DiscoveredAccountItem] = []
        if row["discovered_accounts_enc"]:
            key_bytes = self.config.get_master_key_bytes()
            raw_json = self.cipher.decrypt(
                row["discovered_accounts_enc"],
                account_id=session_id,
                platform=row["platform"],
                key_bytes=key_bytes,
            )
            for item in json.loads(raw_json):
                discovered_items.append(
                    DiscoveredAccountItem(
                        account_id=item["account_id"],
                        account_name=item["account_name"],
                        account_type=item["account_type"],
                        eligible=bool(item.get("eligible", True)),
                        eligibility_reason=item.get("eligibility_reason"),
                        thumbnail_url=item.get("thumbnail_url"),
                        granted_scopes=item.get("granted_scopes") or [],
                        metadata=item.get("metadata") or {},
                    )
                )

        return OAuthSessionStatusResponse(
            session_id=row["id"],
            platform=row["platform"],
            status=row["status"],
            discovered_accounts=discovered_items,
            connected_account_ids=json.loads(row["connected_account_ids_json"] or "[]"),
            error_code=row["error_code"],
            error_message=row["error_message"],
            expires_at=row["expires_at"],
        )

    def finalize_session(
        self,
        session_id: str,
        *,
        selected_account_ids: List[str],
        labels: Optional[Dict[str, str]] = None,
        owner_key: str = "default",
    ) -> List[str]:
        """Persist user-selected discovered accounts into `social_accounts` with AES-256-GCM encryption."""
        key_bytes = self.config.get_master_key_bytes()
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM social_oauth_sessions WHERE id = ? AND owner_key = ?",
                (session_id, owner_key),
            ).fetchone()
        if not row:
            raise NotFoundError(f"OAuth session '{session_id}' not found.")

        if row["status"] == "completed":
            return json.loads(row["connected_account_ids_json"] or "[]")
        if row["status"] != "awaiting_selection" or not row["discovered_accounts_enc"]:
            raise ValidationError("OAuth session is not ready for account selection.")

        raw_json = self.cipher.decrypt(
            row["discovered_accounts_enc"],
            account_id=session_id,
            platform=row["platform"],
            key_bytes=key_bytes,
        )
        discovered_by_id = {item["account_id"]: item for item in json.loads(raw_json)}

        chosen_items: List[Dict[str, Any]] = []
        for aid in selected_account_ids:
            if aid not in discovered_by_id:
                raise ValidationError(f"Selected account '{aid}' was not verified in this OAuth session.")
            item = discovered_by_id[aid]
            if not item.get("eligible", True):
                raise AppError(
                    code="UNSUPPORTED_ACCOUNT_TYPE",
                    message=item.get("eligibility_reason") or f"Account '{aid}' is not eligible for direct publishing.",
                    status_code=400,
                )
            chosen_items.append(item)

        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        connected_ids: List[str] = []
        label_map = labels or {}

        with sqlite_session(self.db_path) as conn:
            for item in chosen_items:
                ext_id = item["account_id"]
                existing = conn.execute(
                    "SELECT id, user_label FROM social_accounts WHERE owner_key = ? AND platform = ? AND account_id = ?",
                    (owner_key, row["platform"], ext_id),
                ).fetchone()
                soc_id = existing["id"] if existing else f"soc_{uuid.uuid4().hex[:12]}"
                user_label = (label_map.get(ext_id) or (existing["user_label"] if existing else None) or item["account_name"]).strip()

                expires_at = None
                if item.get("expires_in_seconds"):
                    expires_at = (now + timedelta(seconds=int(item["expires_in_seconds"]))).isoformat()

                enc_access = self.cipher.encrypt(
                    item["access_token"],
                    account_id=soc_id,
                    platform=row["platform"],
                    key_bytes=key_bytes,
                )
                enc_refresh = (
                    self.cipher.encrypt(
                        item["refresh_token"],
                        account_id=soc_id,
                        platform=row["platform"],
                        key_bytes=key_bytes,
                    )
                    if item.get("refresh_token")
                    else None
                )
                scopes_json = json.dumps(item.get("granted_scopes") or [])
                meta_json = json.dumps(item.get("metadata") or {})

                if existing:
                    conn.execute(
                        """
                        UPDATE social_accounts
                        SET account_name = ?, user_label = ?, account_type = ?, scopes_json = ?,
                            access_token_enc = ?, refresh_token_enc = COALESCE(?, refresh_token_enc),
                            token_expires_at = ?, metadata_json = ?,
                            authorized_at = ?, last_validated_at = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            item["account_name"],
                            user_label,
                            item.get("account_type"),
                            scopes_json,
                            enc_access,
                            enc_refresh,
                            expires_at,
                            meta_json,
                            now_iso,
                            now_iso,
                            now_iso,
                            soc_id,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO social_accounts (
                            id, owner_key, platform, account_name, user_label, account_id, account_type,
                            scopes_json, access_token_enc, refresh_token_enc, token_expires_at,
                            metadata_json, authorized_at, last_validated_at, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            soc_id,
                            owner_key,
                            row["platform"],
                            item["account_name"],
                            user_label,
                            ext_id,
                            item.get("account_type"),
                            scopes_json,
                            enc_access,
                            enc_refresh,
                            expires_at,
                            meta_json,
                            now_iso,
                            now_iso,
                            now_iso,
                            now_iso,
                        ),
                    )
                connected_ids.append(soc_id)

            # Wipe temporary discovered token payload after finalizing
            conn.execute(
                """
                UPDATE social_oauth_sessions
                SET status = 'completed',
                    discovered_accounts_enc = NULL,
                    connected_account_ids_json = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (json.dumps(connected_ids), now_iso, session_id),
            )

        return connected_ids

    def validate_and_refresh_account(
        self,
        account_id: str,
        *,
        owner_key: str = "default",
        http_client: Optional[httpx.Client] = None,
        force: bool = False,
    ) -> None:
        """Validate stored account credentials and refresh expired tokens where supported."""
        key_bytes = self.config.get_master_key_bytes()
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM social_accounts WHERE id = ? AND owner_key = ?",
                (account_id, owner_key),
            ).fetchone()
        if not row:
            raise NotFoundError(f"Social account '{account_id}' not found.")

        # Decrypt access token to ensure integrity
        access_tok = self.cipher.decrypt(
            row["access_token_enc"], account_id=row["id"], platform=row["platform"], key_bytes=key_bytes
        )

        now = datetime.now(timezone.utc)
        is_expired = False
        if row["token_expires_at"]:
            exp_dt = datetime.fromisoformat(row["token_expires_at"])
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=timezone.utc)
            is_expired = now > exp_dt

        if row["platform"] in ("facebook", "instagram"):
            if is_expired:
                raise AppError(
                    code="OAUTH_REAUTH_REQUIRED",
                    message=f"{row['platform'].title()} access token has expired; please reconnect your account.",
                    status_code=401,
                )
            if force and http_client is not None:
                meta_info = {}
                try:
                    meta_info = json.loads(row["metadata_json"] or "{}") if "metadata_json" in row.keys() else {}
                except Exception:
                    meta_info = {}
                is_ig_login = row["platform"] == "instagram" and meta_info.get("auth_mode") == "instagram_login"
                try:
                    if is_ig_login:
                        res = http_client.get(
                            "https://graph.instagram.com/refresh_access_token",
                            params={"grant_type": "ig_refresh_token", "access_token": access_tok},
                        )
                    else:
                        res = http_client.get(
                            "https://graph.facebook.com/v21.0/me",
                            params={"fields": "id", "access_token": access_tok},
                        )
                except httpx.HTTPError as exc:
                    raise AppError(
                        code="TOKEN_REFRESH_TEMPORARY_ERROR",
                        message=f"Temporary network error validating {row['platform'].title()} token ({type(exc).__name__}).",
                        status_code=503,
                    ) from exc
                if res.status_code >= 500:
                    raise AppError(
                        code="TOKEN_REFRESH_TEMPORARY_ERROR",
                        message=f"Meta Graph API temporarily unavailable (HTTP {res.status_code}).",
                        status_code=503,
                    )
                if res.status_code >= 400:
                    raise AppError(
                        code="OAUTH_REAUTH_REQUIRED",
                        message=f"{row['platform'].title()} authorization was revoked or expired; please reconnect your account.",
                        status_code=401,
                    )
                if is_ig_login:
                    tok_data = res.json()
                    refreshed_tok = str(tok_data.get("access_token") or "").strip()
                    if refreshed_tok:
                        new_exp = (now + timedelta(seconds=int(tok_data.get("expires_in", 5184000)))).isoformat()
                        enc_new = self.cipher.encrypt(
                            refreshed_tok, account_id=row["id"], platform="instagram", key_bytes=key_bytes
                        )
                        with sqlite_session(self.db_path) as conn:
                            conn.execute(
                                "UPDATE social_accounts SET access_token_enc = ?, token_expires_at = ?, last_validated_at = ?, updated_at = ? WHERE id = ?",
                                (enc_new, new_exp, now.isoformat(), now.isoformat(), row["id"]),
                            )
                        return

        if (is_expired or force) and row["platform"] == "youtube" and row["refresh_token_enc"]:
            refresh_tok = self.cipher.decrypt(
                row["refresh_token_enc"],
                account_id=row["id"],
                platform=row["platform"],
                key_bytes=key_bytes,
            )
            creds = self._resolve_creds("youtube", owner_key=row["owner_key"])
            client = http_client or httpx.Client(timeout=20.0)
            close_client = http_client is None
            try:
                try:
                    res = client.post(
                        "https://oauth2.googleapis.com/token",
                        data={
                            "refresh_token": refresh_tok,
                            "client_id": creds.client_id,
                            "client_secret": creds.client_secret,
                            "grant_type": "refresh_token",
                        },
                    )
                except httpx.HTTPError as exc:
                    raise AppError(
                        code="TOKEN_REFRESH_TEMPORARY_ERROR",
                        message=f"Temporary network error refreshing YouTube token ({type(exc).__name__}).",
                        status_code=503,
                    ) from exc

                if res.status_code >= 500:
                    raise AppError(
                        code="TOKEN_REFRESH_TEMPORARY_ERROR",
                        message=f"Google OAuth temporarily unavailable (HTTP {res.status_code}).",
                        status_code=503,
                    )
                if res.status_code >= 400:
                    err_code_str = ""
                    try:
                        err_code_str = str(res.json().get("error") or "").lower()
                    except Exception:
                        pass
                    if "invalid_grant" in err_code_str or res.status_code in (400, 401):
                        raise AppError(
                            code="OAUTH_REAUTH_REQUIRED",
                            message="YouTube authorization was revoked or expired; please reconnect your YouTube account.",
                            status_code=401,
                        )
                    raise AppError(
                        code="TOKEN_REFRESH_FAILED",
                        message="Google rejected token refresh; please reconnect your YouTube account.",
                        status_code=401,
                    )

                tok = res.json()
                new_access = str(tok.get("access_token") or "").strip()
                if not new_access:
                    raise AppError(
                        code="TOKEN_REFRESH_INVALID_RESPONSE",
                        message="Google refresh response did not include a valid access token.",
                        status_code=502,
                    )
                new_exp = (now + timedelta(seconds=int(tok.get("expires_in", 3600)))).isoformat()
                enc_new = self.cipher.encrypt(new_access, account_id=row["id"], platform="youtube", key_bytes=key_bytes)
                new_refresh = str(tok.get("refresh_token") or "").strip()
                enc_refresh = (
                    self.cipher.encrypt(new_refresh, account_id=row["id"], platform="youtube", key_bytes=key_bytes)
                    if new_refresh
                    else row["refresh_token_enc"]
                )
                with sqlite_session(self.db_path) as conn:
                    conn.execute(
                        "UPDATE social_accounts SET access_token_enc = ?, refresh_token_enc = ?, token_expires_at = ?, last_validated_at = ?, updated_at = ? WHERE id = ?",
                        (enc_new, enc_refresh, new_exp, now.isoformat(), now.isoformat(), row["id"]),
                    )
                return
            finally:
                if close_client:
                    client.close()

        with sqlite_session(self.db_path) as conn:
            conn.execute(
                "UPDATE social_accounts SET last_validated_at = ?, updated_at = ? WHERE id = ?",
                (now.isoformat(), now.isoformat(), row["id"]),
            )

    def revoke_and_disconnect(
        self,
        account_id: str,
        *,
        owner_key: str = "default",
        http_client: Optional[httpx.Client] = None,
    ) -> bool:
        """Best-effort provider token revocation followed by secure credential deletion."""
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM social_accounts WHERE id = ? AND owner_key = ?",
                (account_id, owner_key),
            ).fetchone()
        if not row:
            raise NotFoundError(f"Social account '{account_id}' not found.")

        # Best-effort provider revocation if key & token are valid
        if self.config.is_encryption_ready():
            try:
                token = self.cipher.decrypt(
                    row["access_token_enc"],
                    account_id=row["id"],
                    platform=row["platform"],
                )
                client = http_client or httpx.Client(timeout=10.0)
                close_client = http_client is None
                try:
                    if row["platform"] == "youtube":
                        client.post("https://oauth2.googleapis.com/revoke", data={"token": token})
                    elif row["platform"] in ("facebook", "instagram"):
                        client.delete(
                            "https://graph.facebook.com/v21.0/me/permissions",
                            headers={"Authorization": f"Bearer {token}"},
                        )
                except Exception:
                    pass
                finally:
                    if close_client:
                        client.close()
            except (LegacyCredentialError, InvalidCredentialFormatError, CredentialDecryptionError):
                pass

        with sqlite_session(self.db_path) as conn:
            conn.execute("DELETE FROM social_accounts WHERE id = ? AND owner_key = ?", (account_id, owner_key))
        return True

    def _update_session_error(self, session_id: str, *, status: str, error_code: str, error_message: str) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                UPDATE social_oauth_sessions
                SET status = ?, error_code = ?, error_message = ?, updated_at = ?
                WHERE id = ?
                """,
                (status, error_code, error_message, now_iso, session_id),
            )
