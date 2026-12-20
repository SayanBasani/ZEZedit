"""Isolated domain service for social account management, OAuth connection flows, and publishing."""

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional

import httpx

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError, ValidationError
from app.db.connection import sqlite_session
from app.models.export import ExportRecord
from app.social.config import SocialSubsystemConfig, SocialSubsystemDisabledError
from app.social.connectors import PLATFORM_SPECS, get_connector
from app.social.crypto import (
    CredentialDecryptionError,
    InvalidCredentialFormatError,
    LegacyCredentialError,
    SocialCredentialCipher,
)
from app.social.duplicates import DuplicateDetector, get_or_compute_export_sha256
from app.social.history import SocialHistoryRepository
from app.social.oauth import (
    FACEBOOK_SCOPES,
    INSTAGRAM_META_SCOPES,
    TROUBLESHOOTING_GUIDE,
    YOUTUBE_SCOPES,
    SocialOAuthManager,
)
from app.social.schemas import (
    DestinationAccountValidationResult,
    DestinationNotice,
    DestinationPreferencesResponse,
    DestinationPreferencesUpdateRequest,
    DestinationSelectionValidationRequest,
    DestinationSelectionValidationResponse,
    DestinationSessionResponse,
    ManualFallbackDataResponse,
    OAuthFinalizeResponse,
    OAuthSessionStatusResponse,
    OAuthStartResponse,
    PlatformConfigStatusResponse,
    SocialAccountConnectRequest,
    SocialAccountResponse,
    SocialAccountUpdateRequest,
    SocialConfigStatusResponse,
    SocialPlatformInfo,
    SocialPublicationRecordResponse,
    SocialPublishRequest,
    SocialPublishResponse,
    TroubleshootingItemResponse,
    YouTubePreflightResponse,
    PlatformPreflightResponse,
)

logger = logging.getLogger("zezedit.social")


class SocialService:
    """Manages social platform integration, OAuth flows, AES-256-GCM credentials, and publishing."""

    def __init__(self, settings: Settings, db_path: Path) -> None:
        self.settings = settings
        self.db_path = db_path
        self.config = SocialSubsystemConfig.from_settings(settings)
        self.cipher = SocialCredentialCipher(self.config)
        self.history = SocialHistoryRepository(db_path)
        self.oauth = SocialOAuthManager(self.config, db_path)
        self.duplicates = DuplicateDetector(db_path, settings.storage_root)

    def _require_enabled(self) -> None:
        if not self.config.enabled:
            raise SocialSubsystemDisabledError()

    def get_config_status(self) -> SocialConfigStatusResponse:
        """Return non-sensitive platform OAuth configuration readiness."""
        self._require_enabled()
        enc_present = bool(self.config.raw_encryption_key.strip())
        enc_ready = self.config.is_encryption_ready()
        platforms: List[PlatformConfigStatusResponse] = []
        for plat_id in PLATFORM_SPECS.keys():
            missing = self.config.get_platform_missing_fields(plat_id)
            if plat_id == "youtube":
                cid_set = bool(self.config.google_client_id)
                sec_set = bool(self.config.google_client_secret)
                scopes = list(YOUTUBE_SCOPES)
            elif plat_id == "instagram":
                cid_set = bool(self.config.instagram_app_id or self.config.meta_app_id)
                sec_set = bool(self.config.instagram_app_secret or self.config.meta_app_secret)
                scopes = list(INSTAGRAM_META_SCOPES)
            else:
                cid_set = bool(self.config.meta_app_id)
                sec_set = bool(self.config.meta_app_secret)
                scopes = list(FACEBOOK_SCOPES)
            platforms.append(
                PlatformConfigStatusResponse(
                    platform=plat_id,
                    configured=len(missing) == 0,
                    encryption_ready=enc_ready,
                    missing_fields=missing,
                    redirect_uri=self.config.get_redirect_uri(plat_id),
                    client_id_configured=cid_set,
                    client_secret_configured=sec_set,
                    required_scopes=scopes,
                    redirect_uri_consistent=True,
                    callback_route_available=True,
                )
            )
        return SocialConfigStatusResponse(
            social_publishing_enabled=self.config.enabled,
            encryption_ready=enc_ready,
            encryption_key_present=enc_present,
            encryption_key_valid=enc_ready,
            platforms=platforms,
        )

    def get_youtube_preflight(self) -> YouTubePreflightResponse:
        """Return YouTube OAuth preflight status and diagnostic readiness."""
        self._require_enabled()
        from app.social.preflight import run_youtube_preflight

        return run_youtube_preflight(settings=self.settings, db_path=self.db_path)

    def get_instagram_preflight(
        self, *, owner_key: str = "default", export_id: Optional[str] = None
    ) -> PlatformPreflightResponse:
        """Return Instagram Reels OAuth, developer credentials, and media delivery diagnostic readiness."""
        self._require_enabled()
        from app.social.preflight import run_instagram_preflight

        return run_instagram_preflight(
            settings=self.settings,
            db_path=self.db_path,
            owner_key=owner_key,
            export_id=export_id,
        )

    def get_facebook_preflight(
        self, *, owner_key: str = "default", export_id: Optional[str] = None
    ) -> PlatformPreflightResponse:
        """Return Facebook Reels OAuth, developer credentials, Page eligibility, and binary upload readiness."""
        self._require_enabled()
        from app.social.preflight import run_facebook_preflight

        return run_facebook_preflight(
            settings=self.settings,
            db_path=self.db_path,
            owner_key=owner_key,
            export_id=export_id,
        )

    def get_platform_preflight(
        self, platform: str, *, owner_key: str = "default", export_id: Optional[str] = None
    ) -> PlatformPreflightResponse:
        """Return unified platform-specific preflight diagnostics."""
        self._require_enabled()
        from app.social.preflight import run_platform_preflight

        return run_platform_preflight(
            platform=platform,
            settings=self.settings,
            db_path=self.db_path,
            owner_key=owner_key,
            export_id=export_id,
        )

    def get_troubleshooting_guide(self) -> List[TroubleshootingItemResponse]:
        self._require_enabled()
        return TROUBLESHOOTING_GUIDE

    def list_platforms(self, *, owner_key: str = "default") -> List[SocialPlatformInfo]:
        """List supported social publishing platforms with connection status and config readiness."""
        self._require_enabled()
        all_accounts = self.list_connected_accounts(owner_key=owner_key)
        results: List[SocialPlatformInfo] = []

        from app.social.configuration import SocialPlatformConfigRepository

        cfg_repo = SocialPlatformConfigRepository(self.db_path)

        for plat_id, data in PLATFORM_SPECS.items():
            plat_accounts = [a for a in all_accounts if a.platform == plat_id]
            active_accounts = [a for a in plat_accounts if a.connection_status == "connected"]
            primary = active_accounts[0] if active_accounts else None
            db_plat = "meta" if plat_id in ("instagram", "facebook") else "youtube"
            try:
                db_cred = cfg_repo.get_credential(owner_key, db_plat)
            except Exception:
                db_cred = None

            if db_cred and db_cred.client_id.strip() and db_cred.client_secret_enc.strip():
                missing = [] if db_cred.is_enabled else [f"{db_plat}_integration_disabled"]
            else:
                missing = self.config.get_platform_missing_fields(plat_id)
            results.append(
                SocialPlatformInfo(
                    platform=plat_id,
                    name=data["name"],
                    description=data["description"],
                    icon=data["icon"],
                    supported=True,
                    direct_api_supported=True,
                    manual_fallback_supported=True,
                    manual_upload_url=data["manual_upload_url"],
                    specs=data["specs"],
                    is_connected=len(active_accounts) > 0,
                    connected_count=len(active_accounts),
                    connected_account_name=primary.user_label or primary.account_name if primary else None,
                    connected_account_id=primary.id if primary else None,
                    oauth_configured=len(missing) == 0,
                    missing_config_fields=missing,
                    redirect_uri=self.config.get_redirect_uri(plat_id),
                )
            )
        return results

    # -------------------------------------------------------------------------
    # Guided OAuth Connection Flows (Stage 2)
    # -------------------------------------------------------------------------

    def start_oauth(
        self,
        platform: str,
        *,
        owner_key: str = "default",
        redirect_uri: Optional[str] = None,
    ) -> OAuthStartResponse:
        self._require_enabled()
        return self.oauth.start_oauth(platform, owner_key=owner_key, redirect_uri=redirect_uri)

    def handle_oauth_callback(
        self,
        platform: str,
        *,
        state: str,
        code: Optional[str] = None,
        error: Optional[str] = None,
        error_description: Optional[str] = None,
        http_client: Optional[httpx.Client] = None,
    ) -> OAuthSessionStatusResponse:
        self._require_enabled()
        return self.oauth.handle_callback(
            platform,
            state=state,
            code=code,
            error=error,
            error_description=error_description,
            http_client=http_client,
        )

    def get_oauth_session(self, session_id: str, *, owner_key: str = "default") -> OAuthSessionStatusResponse:
        self._require_enabled()
        return self.oauth.get_session_status(session_id, owner_key=owner_key)

    def finalize_oauth_session(
        self,
        session_id: str,
        *,
        selected_account_ids: List[str],
        labels: Optional[dict[str, str]] = None,
        owner_key: str = "default",
    ) -> OAuthFinalizeResponse:
        self._require_enabled()
        session = self.oauth.get_session_status(session_id, owner_key=owner_key)
        connected_ids = self.oauth.finalize_session(
            session_id,
            selected_account_ids=selected_account_ids,
            labels=labels,
            owner_key=owner_key,
        )
        accounts = [self.get_account(aid, owner_key=owner_key) for aid in connected_ids]
        return OAuthFinalizeResponse(
            session_id=session_id,
            platform=session.platform,
            connected_accounts=accounts,
        )

    # -------------------------------------------------------------------------
    # Account Management
    # -------------------------------------------------------------------------

    def connect_account(self, req: SocialAccountConnectRequest, *, owner_key: str = "default") -> SocialAccountResponse:
        """Store social account credentials using AES-256-GCM authenticated encryption."""
        self._require_enabled()
        if req.platform not in PLATFORM_SPECS:
            raise ValidationError(
                f"Unsupported social platform '{req.platform}'. Supported: {list(PLATFORM_SPECS.keys())}"
            )

        key_bytes = self.config.get_master_key_bytes()
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()

        expires_at = None
        if req.expires_in_seconds and req.expires_in_seconds > 0:
            expires_at = (now + timedelta(seconds=req.expires_in_seconds)).isoformat()

        with sqlite_session(self.db_path) as conn:
            existing = None
            if req.account_id:
                existing = conn.execute(
                    "SELECT id FROM social_accounts WHERE owner_key = ? AND platform = ? AND account_id = ?",
                    (owner_key, req.platform, req.account_id),
                ).fetchone()

            account_row_id = existing["id"] if existing else f"soc_{uuid.uuid4().hex[:12]}"
            enc_access_token = self.cipher.encrypt(
                req.access_token,
                account_id=account_row_id,
                platform=req.platform,
                key_bytes=key_bytes,
            )
            enc_refresh_token = (
                self.cipher.encrypt(
                    req.refresh_token,
                    account_id=account_row_id,
                    platform=req.platform,
                    key_bytes=key_bytes,
                )
                if req.refresh_token
                else None
            )
            user_label = (req.user_label or req.account_name).strip()
            scopes_json = json.dumps(req.scopes or [])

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
                        req.account_name.strip(),
                        user_label,
                        req.account_type,
                        scopes_json,
                        enc_access_token,
                        enc_refresh_token,
                        expires_at,
                        json.dumps(req.metadata or {}),
                        now_iso,
                        now_iso,
                        now_iso,
                        account_row_id,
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
                        account_row_id,
                        owner_key,
                        req.platform,
                        req.account_name.strip(),
                        user_label,
                        req.account_id,
                        req.account_type,
                        scopes_json,
                        enc_access_token,
                        enc_refresh_token,
                        expires_at,
                        json.dumps(req.metadata or {}),
                        now_iso,
                        now_iso,
                        now_iso,
                        now_iso,
                    ),
                )

        return self.get_account(account_row_id, owner_key=owner_key)

    def list_connected_accounts(self, *, owner_key: str = "default") -> List[SocialAccountResponse]:
        """List all social accounts for an owner with safe status metadata (never exposing tokens)."""
        self._require_enabled()
        with sqlite_session(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM social_accounts WHERE owner_key = ? ORDER BY created_at DESC",
                (owner_key,),
            ).fetchall()
            return [self._row_to_account_response(r) for r in rows]

    def get_account(self, account_id: str, *, owner_key: str = "default") -> SocialAccountResponse:
        """Get social account metadata without exposing encrypted or plaintext credentials."""
        self._require_enabled()
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM social_accounts WHERE id = ? AND owner_key = ?",
                (account_id, owner_key),
            ).fetchone()
            if not row:
                raise NotFoundError(f"Social account with ID '{account_id}' does not exist.")
            return self._row_to_account_response(row)

    def update_account(
        self,
        account_id: str,
        req: SocialAccountUpdateRequest,
        *,
        owner_key: str = "default",
    ) -> SocialAccountResponse:
        self._require_enabled()
        self.get_account(account_id, owner_key=owner_key)
        now_iso = datetime.now(timezone.utc).isoformat()
        with sqlite_session(self.db_path) as conn:
            if req.user_label is not None:
                conn.execute(
                    "UPDATE social_accounts SET user_label = ?, updated_at = ? WHERE id = ? AND owner_key = ?",
                    (req.user_label.strip() or None, now_iso, account_id, owner_key),
                )
        return self.get_account(account_id, owner_key=owner_key)

    def validate_account(
        self,
        account_id: str,
        *,
        owner_key: str = "default",
        http_client: Optional[httpx.Client] = None,
    ) -> SocialAccountResponse:
        self._require_enabled()
        self.oauth.validate_and_refresh_account(account_id, owner_key=owner_key, http_client=http_client)
        return self.get_account(account_id, owner_key=owner_key)

    def disconnect_account(
        self,
        account_id: str,
        *,
        owner_key: str = "default",
        http_client: Optional[httpx.Client] = None,
    ) -> bool:
        """Revoke provider token where supported and delete stored credentials (preserving history)."""
        self._require_enabled()
        return self.oauth.revoke_and_disconnect(account_id, owner_key=owner_key, http_client=http_client)

    # -------------------------------------------------------------------------
    # Stage 3: Destination Preferences, Eligibility & Validation
    # -------------------------------------------------------------------------

    def _prefs_key(self, owner_key: str) -> str:
        return f"social_destination_prefs:{owner_key}"

    def get_destination_preferences(self, *, owner_key: str = "default") -> DestinationPreferencesResponse:
        """Read user-specific default destination preferences from app_settings."""
        self._require_enabled()
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT value_json, updated_at FROM app_settings WHERE key = ?",
                (self._prefs_key(owner_key),),
            ).fetchone()
        if not row:
            return DestinationPreferencesResponse(
                preference_mode="all_eligible_connected_accounts",
                last_selected_account_ids=[],
                updated_at=None,
            )
        data = json.loads(row["value_json"] or "{}")
        mode = data.get("preference_mode", "all_eligible_connected_accounts")
        if mode not in ("all_eligible_connected_accounts", "remember_last_selected"):
            mode = "all_eligible_connected_accounts"
        return DestinationPreferencesResponse(
            preference_mode=mode,
            last_selected_account_ids=list(data.get("last_selected_account_ids") or []),
            updated_at=row["updated_at"],
        )

    def update_destination_preferences(
        self,
        req: DestinationPreferencesUpdateRequest,
        *,
        owner_key: str = "default",
    ) -> DestinationPreferencesResponse:
        """Persist user-specific default destination preferences."""
        self._require_enabled()
        current = self.get_destination_preferences(owner_key=owner_key)
        new_mode = req.preference_mode or current.preference_mode
        new_last_ids = (
            list(dict.fromkeys(req.last_selected_account_ids))
            if req.last_selected_account_ids is not None
            else current.last_selected_account_ids
        )
        now_iso = datetime.now(timezone.utc).isoformat()
        payload = json.dumps(
            {
                "preference_mode": new_mode,
                "last_selected_account_ids": new_last_ids,
            }
        )
        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO app_settings (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                """,
                (self._prefs_key(owner_key), payload, now_iso),
            )
        return self.get_destination_preferences(owner_key=owner_key)

    def get_destination_session(self, *, owner_key: str = "default") -> DestinationSessionResponse:
        """Compute live destination selection defaults and eligibility for a new publishing session."""
        self._require_enabled()
        prefs = self.get_destination_preferences(owner_key=owner_key)
        accounts = self.list_connected_accounts(owner_key=owner_key)
        accounts_by_id = {a.id: a for a in accounts}
        eligible_accounts = [a for a in accounts if a.eligible_for_publishing]
        ineligible_accounts = [a for a in accounts if not a.eligible_for_publishing]

        notices: List[DestinationNotice] = []
        if prefs.preference_mode == "remember_last_selected":
            default_selected: List[str] = []
            for aid in prefs.last_selected_account_ids:
                acc = accounts_by_id.get(aid)
                if not acc:
                    notices.append(
                        DestinationNotice(
                            account_id=aid,
                            account_name=aid,
                            platform="unknown",
                            reason="Previously selected account is no longer connected and was removed from selection.",
                        )
                    )
                elif not acc.eligible_for_publishing:
                    notices.append(
                        DestinationNotice(
                            account_id=acc.id,
                            account_name=acc.user_label or acc.account_name,
                            platform=acc.platform,
                            reason=acc.eligibility_reason or f"Account is {acc.eligibility_status} and cannot be selected.",
                        )
                    )
                else:
                    default_selected.append(acc.id)
        else:
            default_selected = [a.id for a in eligible_accounts]

        return DestinationSessionResponse(
            preference_mode=prefs.preference_mode,
            accounts=accounts,
            default_selected_account_ids=default_selected,
            eligible_count=len(eligible_accounts),
            ineligible_count=len(ineligible_accounts),
            notices=notices,
        )

    def validate_destination_selection(
        self,
        req: DestinationSelectionValidationRequest,
        *,
        owner_key: str = "default",
    ) -> DestinationSelectionValidationResponse:
        """Validate video ownership, account ownership, duplicates, and live eligibility without publishing."""
        self._require_enabled()

        # 1. Verify export exists and belongs to the project
        export = self._get_export_record(req.project_id, req.export_id)
        if export.status != "completed" or not export.output_path:
            raise ValidationError(
                f"Export '{req.export_id}' is not completed or is missing its rendered video file."
            )

        # 2. Reject duplicate account IDs
        seen: set[str] = set()
        duplicates: List[str] = []
        for aid in req.selected_account_ids:
            if aid in seen:
                duplicates.append(aid)
            seen.add(aid)
        if duplicates:
            raise ValidationError(f"Duplicate destination account IDs are not allowed: {', '.join(duplicates)}")

        # 3. Validate ownership & live eligibility of every selected account
        accounts = self.list_connected_accounts(owner_key=owner_key)
        owned_by_id = {a.id: a for a in accounts}

        results: List[DestinationAccountValidationResult] = []
        eligible_ids: List[str] = []
        ineligible_count = 0

        for aid in req.selected_account_ids:
            acc = owned_by_id.get(aid)
            if not acc:
                raise NotFoundError(
                    f"Destination account '{aid}' does not exist or is not owned by the current user."
                )
            if acc.eligible_for_publishing:
                eligible_ids.append(acc.id)
            else:
                ineligible_count += 1
            results.append(
                DestinationAccountValidationResult(
                    account_id=acc.id,
                    platform=acc.platform,
                    account_name=acc.account_name,
                    user_label=acc.user_label,
                    connection_status=acc.connection_status,
                    eligible=acc.eligible_for_publishing,
                    eligibility_status=acc.eligibility_status,
                    reason=acc.eligibility_reason,
                )
            )

        prefs = self.get_destination_preferences(owner_key=owner_key)
        effective_mode = req.preference_mode or prefs.preference_mode
        if effective_mode == "remember_last_selected" or req.preference_mode is not None:
            self.update_destination_preferences(
                DestinationPreferencesUpdateRequest(
                    preference_mode=effective_mode,
                    last_selected_account_ids=eligible_ids if effective_mode == "remember_last_selected" else None,
                ),
                owner_key=owner_key,
            )

        return DestinationSelectionValidationResponse(
            valid=(ineligible_count == 0 and len(eligible_ids) > 0),
            project_id=req.project_id,
            export_id=req.export_id,
            preference_mode=effective_mode,
            idempotency_key=req.idempotency_key,
            total_selected=len(results),
            eligible_count=len(eligible_ids),
            ineligible_count=ineligible_count,
            results=results,
        )

    # -------------------------------------------------------------------------
    # Publishing & Manual Fallback (Existing Stage 1 boundary)
    # -------------------------------------------------------------------------

    def publish_video(self, req: SocialPublishRequest, *, owner_key: str = "default") -> SocialPublishResponse:
        """Publish a rendered video export to a social platform (or simulated test mode)."""
        self._require_enabled()
        if req.platform not in PLATFORM_SPECS:
            raise ValidationError(f"Unsupported social platform '{req.platform}'.")

        export = self._get_export_record(req.project_id, req.export_id)
        if export.status != "completed" or not export.output_path:
            raise ValidationError(f"Export '{req.export_id}' is not in completed status or missing output file.")

        video_file = Path(export.output_path).resolve()
        if not video_file.exists():
            raise NotFoundError(f"Rendered video file missing on disk: {video_file}")

        with sqlite_session(self.db_path) as conn:
            file_sha256 = get_or_compute_export_sha256(conn, req.export_id, self.settings.storage_root)

        if not req.allow_reupload:
            dup_check = self.duplicates.check_duplicates(req.export_id, owner_key=owner_key)
            if dup_check.has_duplicates:
                raise ValidationError(
                    "Duplicate upload detected: This video or similar content has already been published. Confirm re-upload to proceed.",
                    details=dup_check.model_dump(),
                )

        title = req.title or export.title or "ZEZEdit Rendered Short"
        caption = req.caption or f"{title}\n\nCreated with ZEZEdit 2.0"
        tags = req.tags or ["Shorts", "ZEZEdit", "Video"]

        now_iso = datetime.now(timezone.utc).isoformat()
        pub_id = f"pub_{uuid.uuid4().hex[:12]}"

        if req.is_test_mode:
            ext_id = f"{req.platform[:2]}_{uuid.uuid4().hex[:10]}"
            if req.platform == "youtube":
                post_url = f"https://youtube.com/shorts/{ext_id}"
            elif req.platform == "instagram":
                post_url = f"https://instagram.com/reel/{ext_id}"
            else:
                post_url = f"https://facebook.com/watch/?v={ext_id}"

            self.history.record_publication(
                pub_id=pub_id,
                export_id=req.export_id,
                project_id=req.project_id,
                platform=req.platform,
                external_post_id=ext_id,
                post_url=post_url,
                title=title,
                caption=caption,
                status="published",
                error_message=None,
                published_at=now_iso,
                sha256=file_sha256,
                metadata={"test_mode": True, "privacy_status": req.privacy_status},
            )

            return SocialPublishResponse(
                publication_id=pub_id,
                export_id=req.export_id,
                project_id=req.project_id,
                platform=req.platform,
                external_post_id=ext_id,
                post_url=post_url,
                status="published",
                published_at=now_iso,
            )

        with sqlite_session(self.db_path) as conn:
            if req.account_id:
                row = conn.execute(
                    "SELECT * FROM social_accounts WHERE id = ? AND owner_key = ?",
                    (req.account_id, owner_key),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM social_accounts WHERE platform = ? AND owner_key = ? ORDER BY updated_at DESC LIMIT 1",
                    (req.platform, owner_key),
                ).fetchone()

        if not row:
            raise ValidationError(
                f"No connected {req.platform} account found. Connect an account or use manual upload fallback."
            )

        access_token = self.cipher.decrypt(
            row["access_token_enc"],
            account_id=row["id"],
            platform=row["platform"],
        )

        if req.platform == "youtube":
            raw_priv = (req.privacy_status or "").strip().lower()
            if not raw_priv:
                req.privacy_status = "private"
            elif raw_priv in ("private", "unlisted", "public"):
                req.privacy_status = raw_priv
            else:
                raise ValidationError(
                    f"Unsupported YouTube privacy status '{req.privacy_status}'. Must be private, unlisted, or public."
                )

        connector = get_connector(req.platform)
        try:
            ext_id, post_url = connector.publish(
                video_file,
                title=title,
                caption=caption,
                tags=tags,
                privacy_status=req.privacy_status,
                account_external_id=row["account_id"],
                access_token=access_token,
            )

            self.history.record_publication(
                pub_id=pub_id,
                export_id=req.export_id,
                project_id=req.project_id,
                platform=req.platform,
                external_post_id=ext_id,
                post_url=post_url,
                title=title,
                caption=caption,
                status="published",
                error_message=None,
                published_at=now_iso,
                sha256=file_sha256,
                metadata={"account_id": row["id"], "privacy_status": req.privacy_status},
            )

            return SocialPublishResponse(
                publication_id=pub_id,
                export_id=req.export_id,
                project_id=req.project_id,
                platform=req.platform,
                external_post_id=ext_id,
                post_url=post_url,
                status="published",
                published_at=now_iso,
            )
        except Exception as exc:
            logger.error("Social publishing failed for platform=%s pub_id=%s: %s", req.platform, pub_id, type(exc).__name__)
            self.history.record_publication(
                pub_id=pub_id,
                export_id=req.export_id,
                project_id=req.project_id,
                platform=req.platform,
                external_post_id=None,
                post_url=None,
                title=title,
                caption=caption,
                status="failed",
                error_message=str(exc),
                published_at=now_iso,
                metadata={"account_id": row["id"]},
            )
            return SocialPublishResponse(
                publication_id=pub_id,
                export_id=req.export_id,
                project_id=req.project_id,
                platform=req.platform,
                external_post_id=None,
                post_url=None,
                status="failed",
                error_message=str(exc),
                published_at=now_iso,
            )

    def get_manual_fallback_data(
        self,
        project_id: str,
        export_id: str,
        platform: str,
        custom_title: Optional[str] = None,
        custom_caption: Optional[str] = None,
    ) -> ManualFallbackDataResponse:
        """Generate ready-to-copy package for manual uploading when direct API is unconfigured."""
        self._require_enabled()
        if platform not in PLATFORM_SPECS:
            raise ValidationError(f"Unsupported social platform '{platform}'.")

        export = self._get_export_record(project_id, export_id)
        base_title = custom_title or export.title or "ZEZEdit Short"

        hashtags = ["#Shorts", "#viral", "#reels", "#fyp", "#trending"]
        if platform == "youtube":
            title = f"{base_title} #Shorts"
            caption = custom_caption or f"{base_title}\n\nEdited with ZEZEdit 2.0 Studio."
            guidance = [
                "1. Click 'Download Video' to save the verified MP4 file to your computer.",
                "2. Click 'Open YouTube Studio' to go directly to the upload page.",
                "3. Drag and drop your downloaded MP4.",
                "4. Paste the copied Title and Description.",
                "5. Complete publishing on YouTube Studio.",
            ]
        elif platform == "instagram":
            title = base_title
            caption = custom_caption or f"{base_title}\n\n.\n.\n{' '.join(hashtags)}"
            guidance = [
                "1. Click 'Download Video' to save the MP4 file.",
                "2. Click 'Open Instagram' to open Instagram Web or transfer file to mobile device.",
                "3. Create a new Reel and select your downloaded video.",
                "4. Paste the copied Caption and Hashtags.",
                "5. Complete sharing on Instagram.",
            ]
        else:
            title = base_title
            caption = custom_caption or f"{base_title}\n\n{' '.join(hashtags)}"
            guidance = [
                "1. Click 'Download Video' to save the MP4 file.",
                "2. Click 'Open Facebook Reels' or Meta Business Suite.",
                "3. Upload the MP4 video.",
                "4. Paste your caption and select your Page.",
                "5. Complete publishing on Facebook.",
            ]

        hashtags_text = " ".join(hashtags)
        download_url = f"/api/v1/projects/{project_id}/exports/{export_id}/video"

        pub_id = f"pub_{uuid.uuid4().hex[:12]}"
        now_iso = datetime.now(timezone.utc).isoformat()
        self.history.record_publication(
            pub_id=pub_id,
            export_id=export_id,
            project_id=project_id,
            platform=platform,
            external_post_id=None,
            post_url=None,
            title=title,
            caption=caption,
            status="manual_fallback",
            error_message=None,
            published_at=now_iso,
            metadata={"manual_fallback": True},
        )

        return ManualFallbackDataResponse(
            export_id=export_id,
            project_id=project_id,
            platform=platform,
            download_url=download_url,
            title=title,
            caption=caption,
            hashtags=hashtags,
            hashtags_text=hashtags_text,
            manual_upload_url=PLATFORM_SPECS[platform]["manual_upload_url"],
            upload_guidance=guidance,
        )

    def list_publications(
        self,
        project_id: Optional[str] = None,
        export_id: Optional[str] = None,
        limit: int = 50,
        owner_key: str = "default",
    ) -> List[SocialPublicationRecordResponse]:
        self._require_enabled()
        return self.history.list_publications(project_id=project_id, export_id=export_id, limit=limit, owner_key=owner_key)

    def check_publish_duplicates(
        self,
        export_id: str,
        *,
        owner_key: str = "default",
    ) -> DuplicateCheckResponse:
        self._require_enabled()
        return self.duplicates.check_duplicates(export_id, owner_key=owner_key)

    def _get_export_record(self, project_id: str, export_id: str) -> ExportRecord:
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM exports WHERE id = ? AND project_id = ?",
                (export_id, project_id),
            ).fetchone()
            if not row:
                raise NotFoundError(f"Export '{export_id}' does not exist in project '{project_id}'.")
            return ExportRecord(
                id=row["id"],
                project_id=row["project_id"],
                candidate_id=row["candidate_id"],
                media_asset_id=row["media_asset_id"],
                reframing_plan_id=row["reframing_plan_id"],
                framing_revision_id=row["framing_revision_id"],
                render_job_id=row["render_job_id"],
                title=row["title"],
                export_preset=row["export_preset"],
                target_aspect_ratio=row["target_aspect_ratio"],
                target_width=row["target_width"],
                target_height=row["target_height"],
                video_codec=row["video_codec"],
                audio_codec=row["audio_codec"],
                pixel_fmt=row["pixel_fmt"],
                fps=row["fps"],
                crf=row["crf"],
                video_bitrate=row["video_bitrate"],
                audio_bitrate=row["audio_bitrate"],
                caption_config=json.loads(row["caption_config_json"] or "{}"),
                audio_config=json.loads(row["audio_config_json"] or "{}"),
                output_path=row["output_path"],
                output_filename=row["output_filename"],
                file_size_bytes=row["file_size_bytes"],
                duration_seconds=row["duration_seconds"],
                status=row["status"],
                validation_status=row["validation_status"],
                validation_details=json.loads(row["validation_details_json"] or "{}"),
                error_message=row["error_message"],
                created_at=row["created_at"],
                completed_at=row["completed_at"],
            )

    def _row_to_account_response(self, row) -> SocialAccountResponse:
        row_keys = row.keys()
        expires_at = row["token_expires_at"]
        is_expired = False
        if expires_at:
            try:
                exp_dt = datetime.fromisoformat(expires_at)
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                is_expired = datetime.now(timezone.utc) > exp_dt
            except Exception:
                pass

        stored_token = row["access_token_enc"]
        fmt = self.cipher.inspect_format(stored_token)
        requires_reconnection = False
        connection_status = "connected"
        status_reason: Optional[str] = None
        suggested_action: Optional[str] = None

        if fmt == "enc_v1":
            requires_reconnection = True
            connection_status = "requires_reconnection"
            status_reason = "Legacy enc_v1 credential cannot be safely verified; please reconnect account."
            suggested_action = "Click Reconnect to authorize with AES-256-GCM."
        elif fmt != "enc_v2":
            requires_reconnection = True
            connection_status = "requires_reconnection"
            status_reason = "Invalid or unencrypted credential format; please reconnect account."
            suggested_action = "Click Reconnect to re-authorize."
        else:
            if self.config.is_encryption_ready():
                try:
                    self.cipher.decrypt(
                        stored_token,
                        account_id=row["id"],
                        platform=row["platform"],
                    )
                except (CredentialDecryptionError, InvalidCredentialFormatError, LegacyCredentialError):
                    requires_reconnection = True
                    connection_status = "requires_reconnection"
                    status_reason = "Stored credential failed authentication under current key; reconnection required."
                    suggested_action = "Click Reconnect to re-authorize this account."
                except AppError as exc:
                    requires_reconnection = True
                    connection_status = "requires_reconnection"
                    status_reason = exc.message
                    suggested_action = "Check ZEZEDIT_SOCIAL_ENCRYPTION_KEY and reconnect."
            else:
                requires_reconnection = True
                connection_status = "configuration_missing"
                status_reason = "ZEZEDIT_SOCIAL_ENCRYPTION_KEY is not configured."
                suggested_action = "Configure ZEZEDIT_SOCIAL_ENCRYPTION_KEY in environment settings."

        if not requires_reconnection and is_expired:
            connection_status = "expired"
            status_reason = "Authorization token has expired."
            suggested_action = "Click Validate/Refresh or Reconnect to renew access."

        scopes = json.loads(row["scopes_json"] or "[]") if "scopes_json" in row_keys else []
        user_label = row["user_label"] if "user_label" in row_keys else None
        account_type = row["account_type"] if "account_type" in row_keys else None
        authorized_at = row["authorized_at"] if "authorized_at" in row_keys else row["created_at"]
        last_validated_at = row["last_validated_at"] if "last_validated_at" in row_keys else None
        metadata = json.loads(row["metadata_json"] or "{}")

        eligible, eligibility_status, eligibility_reason = self._evaluate_account_eligibility(
            platform=row["platform"],
            connection_status=connection_status,
            is_expired=is_expired,
            status_reason=status_reason,
            scopes=scopes,
            account_type=account_type,
            metadata=metadata,
        )

        return SocialAccountResponse(
            id=row["id"],
            platform=row["platform"],
            account_name=row["account_name"],
            user_label=user_label or row["account_name"],
            account_id=row["account_id"],
            account_type=account_type,
            scopes=scopes,
            has_refresh_token=bool(row["refresh_token_enc"]),
            token_expires_at=expires_at,
            is_expired=is_expired,
            requires_reconnection=requires_reconnection,
            connection_status=connection_status,
            status_reason=status_reason,
            suggested_action=suggested_action,
            eligible_for_publishing=eligible,
            eligibility_status=eligibility_status,
            eligibility_reason=eligibility_reason,
            authorized_at=authorized_at,
            last_validated_at=last_validated_at,
            metadata=metadata,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _evaluate_account_eligibility(
        *,
        platform: str,
        connection_status: str,
        is_expired: bool,
        status_reason: Optional[str],
        scopes: List[str],
        account_type: Optional[str],
        metadata: dict,
    ) -> tuple[bool, str, Optional[str]]:
        """Evaluate publishing eligibility separately from raw OAuth connection status."""
        if connection_status == "requires_reconnection":
            return False, "requires_reconnection", status_reason or "Account requires reconnection."
        if connection_status == "configuration_missing":
            return False, "publishing_capability_unavailable", status_reason or "Encryption key missing."
        if connection_status == "revoked":
            return False, "revoked", status_reason or "Authorization was revoked."
        if connection_status == "disconnected":
            return False, "disconnected", status_reason or "Account is disconnected."
        if connection_status == "expired" or is_expired:
            return False, "expired", "Authorization token has expired; validate or reconnect."
        if connection_status == "temporarily_unavailable":
            return False, "temporarily_unavailable", status_reason or "Provider temporarily unavailable."

        acct_lower = (account_type or "").lower()
        if platform == "youtube":
            if scopes and not any(
                s in scopes
                for s in (
                    "https://www.googleapis.com/auth/youtube.upload",
                    "https://www.googleapis.com/auth/youtube",
                )
            ):
                return False, "missing_permissions", "Missing YouTube upload permission (youtube.upload)."
        elif platform == "instagram":
            if acct_lower == "personal":
                return (
                    False,
                    "unsupported_account_type",
                    "Personal Instagram accounts cannot use the Content Publishing API.",
                )
            if scopes and not any(
                s in scopes
                for s in ("instagram_business_content_publish", "instagram_content_publish")
            ):
                return False, "missing_permissions", "Missing Instagram content publishing permission."
        elif platform == "facebook":
            if acct_lower in ("personal", "profile"):
                return (
                    False,
                    "unsupported_account_type",
                    "Personal Facebook profiles cannot receive API video uploads; connect a Page.",
                )
            tasks = metadata.get("tasks") or []
            if tasks and not any(t in tasks for t in ("CREATE_CONTENT", "MANAGE")):
                return (
                    False,
                    "missing_permissions",
                    "Missing CREATE_CONTENT or MANAGE task permission on this Facebook Page.",
                )
            if scopes and not any(s in scopes for s in ("publish_video", "pages_manage_posts")):
                return False, "missing_permissions", "Missing Facebook Page publishing permissions."

        return True, "eligible", None
