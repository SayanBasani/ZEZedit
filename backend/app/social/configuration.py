"""Social Platform Configuration Center: Repository, Precedence Engine, and Service."""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError, ValidationError
from app.db.connection import sqlite_session
from app.social.config import (
    PlatformOAuthCredentials,
    SocialOAuthConfigError,
    SocialSubsystemConfig,
    is_social_publishing_enabled,
)
from app.social.crypto import SocialCredentialCipher
from app.social.oauth import (
    FACEBOOK_SCOPES,
    INSTAGRAM_META_SCOPES,
    YOUTUBE_SCOPES,
)
from app.social.schemas import (
    ConfigurationCenterStatusResponse,
    EnvImportConflictItem,
    EnvImportResultResponse,
    PlatformConfigSummary,
    PlatformCredentialSaveRequest,
    PlatformRemovalImpactResponse,
    PlatformValidationResponse,
    SetupGuideSection,
    SetupGuideStep,
)

logger = logging.getLogger("zezedit.social.configuration")

SUPPORTED_CONFIG_PLATFORMS = ("youtube", "meta")


@dataclass(frozen=True)
class PlatformCredentialRecord:
    id: str
    owner_key: str
    platform: str
    client_id: str
    client_secret_enc: str
    is_enabled: bool
    config_source: str
    last_validated_at: Optional[str]
    validation_status: str
    validation_error: Optional[str]
    created_at: str
    updated_at: str


class SocialPlatformConfigRepository:
    """SQLite repository for encrypted application developer credentials."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def get_credential(self, owner_key: str, platform: str) -> Optional[PlatformCredentialRecord]:
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT id, owner_key, platform, client_id, client_secret_enc,
                       is_enabled, config_source, last_validated_at, validation_status,
                       validation_error, created_at, updated_at
                FROM social_platform_app_credentials
                WHERE owner_key = ? AND platform = ?
                """,
                (owner_key, platform),
            ).fetchone()
            if not row:
                return None
            return PlatformCredentialRecord(
                id=row["id"],
                owner_key=row["owner_key"],
                platform=row["platform"],
                client_id=row["client_id"],
                client_secret_enc=row["client_secret_enc"],
                is_enabled=bool(row["is_enabled"]),
                config_source=row["config_source"],
                last_validated_at=row["last_validated_at"],
                validation_status=row["validation_status"],
                validation_error=row["validation_error"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
            )

    def list_credentials(self, owner_key: str) -> List[PlatformCredentialRecord]:
        with sqlite_session(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT id, owner_key, platform, client_id, client_secret_enc,
                       is_enabled, config_source, last_validated_at, validation_status,
                       validation_error, created_at, updated_at
                FROM social_platform_app_credentials
                WHERE owner_key = ?
                ORDER BY platform ASC
                """,
                (owner_key,),
            ).fetchall()
            return [
                PlatformCredentialRecord(
                    id=r["id"],
                    owner_key=r["owner_key"],
                    platform=r["platform"],
                    client_id=r["client_id"],
                    client_secret_enc=r["client_secret_enc"],
                    is_enabled=bool(r["is_enabled"]),
                    config_source=r["config_source"],
                    last_validated_at=r["last_validated_at"],
                    validation_status=r["validation_status"],
                    validation_error=r["validation_error"],
                    created_at=r["created_at"],
                    updated_at=r["updated_at"],
                )
                for r in rows
            ]

    def upsert_credential(
        self,
        *,
        owner_key: str,
        platform: str,
        client_id: str,
        client_secret_enc: str,
        is_enabled: bool = True,
        config_source: str = "database",
        validation_status: str = "not_validated",
        validation_error: Optional[str] = None,
        last_validated_at: Optional[str] = None,
    ) -> PlatformCredentialRecord:
        now_iso = datetime.now(timezone.utc).isoformat()
        with sqlite_session(self.db_path) as conn:
            existing = conn.execute(
                "SELECT id, created_at FROM social_platform_app_credentials WHERE owner_key = ? AND platform = ?",
                (owner_key, platform),
            ).fetchone()
            if existing:
                rec_id = existing["id"]
                conn.execute(
                    """
                    UPDATE social_platform_app_credentials
                    SET client_id = ?,
                        client_secret_enc = ?,
                        is_enabled = ?,
                        config_source = ?,
                        validation_status = ?,
                        validation_error = ?,
                        last_validated_at = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        client_id.strip(),
                        client_secret_enc,
                        1 if is_enabled else 0,
                        config_source,
                        validation_status,
                        validation_error,
                        last_validated_at,
                        now_iso,
                        rec_id,
                    ),
                )
            else:
                rec_id = f"spc_{platform}_{uuid.uuid4().hex[:10]}"
                conn.execute(
                    """
                    INSERT INTO social_platform_app_credentials (
                        id, owner_key, platform, client_id, client_secret_enc,
                        is_enabled, config_source, validation_status, validation_error,
                        last_validated_at, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        rec_id,
                        owner_key,
                        platform,
                        client_id.strip(),
                        client_secret_enc,
                        1 if is_enabled else 0,
                        config_source,
                        validation_status,
                        validation_error,
                        last_validated_at,
                        now_iso,
                        now_iso,
                    ),
                )
        return self.get_credential(owner_key, platform)  # type: ignore

    def toggle_enabled(self, owner_key: str, platform: str, is_enabled: bool) -> Optional[PlatformCredentialRecord]:
        now_iso = datetime.now(timezone.utc).isoformat()
        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                UPDATE social_platform_app_credentials
                SET is_enabled = ?, updated_at = ?
                WHERE owner_key = ? AND platform = ?
                """,
                (1 if is_enabled else 0, now_iso, owner_key, platform),
            )
        return self.get_credential(owner_key, platform)

    def update_validation(
        self,
        owner_key: str,
        platform: str,
        *,
        status: str,
        error: Optional[str] = None,
        validated_at: Optional[str] = None,
    ) -> None:
        now_iso = validated_at or datetime.now(timezone.utc).isoformat()
        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                UPDATE social_platform_app_credentials
                SET validation_status = ?, validation_error = ?, last_validated_at = ?, updated_at = ?
                WHERE owner_key = ? AND platform = ?
                """,
                (status, error, now_iso, now_iso, owner_key, platform),
            )

    def delete_credential(self, owner_key: str, platform: str) -> bool:
        with sqlite_session(self.db_path) as conn:
            cursor = conn.execute(
                "DELETE FROM social_platform_app_credentials WHERE owner_key = ? AND platform = ?",
                (owner_key, platform),
            )
            return cursor.rowcount > 0

    def count_dependent_accounts(self, owner_key: str, platform: str) -> int:
        """Count user-connected social accounts that depend on these platform credentials."""
        with sqlite_session(self.db_path) as conn:
            if platform == "youtube":
                row = conn.execute(
                    "SELECT COUNT(*) as cnt FROM social_accounts WHERE owner_key = ? AND platform = 'youtube'",
                    (owner_key,),
                ).fetchone()
            elif platform == "meta":
                row = conn.execute(
                    "SELECT COUNT(*) as cnt FROM social_accounts WHERE owner_key = ? AND platform IN ('instagram', 'facebook')",
                    (owner_key,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT COUNT(*) as cnt FROM social_accounts WHERE owner_key = ? AND platform = ?",
                    (owner_key, platform),
                ).fetchone()
            return int(row["cnt"]) if row else 0


class SocialConfigurationService:
    """Domain service managing platform developer credentials, .env precedence, and health."""

    def __init__(self, settings: Settings, db_path: Path) -> None:
        self.settings = settings
        self.db_path = db_path
        self.config = SocialSubsystemConfig.from_settings(settings)
        self.cipher = SocialCredentialCipher(self.config)
        self.repo = SocialPlatformConfigRepository(db_path)

    def _require_enabled(self) -> None:
        if not is_social_publishing_enabled(self.settings):
            raise AppError(
                code="SOCIAL_PUBLISHING_DISABLED",
                message="Social publishing subsystem is disabled (ZEZEDIT_SOCIAL_PUBLISHING_ENABLED=false).",
                status_code=404,
            )

    # -------------------------------------------------------------------------
    # Configuration Status & Summaries
    # -------------------------------------------------------------------------

    def get_status(self, owner_key: str = "default") -> ConfigurationCenterStatusResponse:
        self._require_enabled()
        key_valid = self.config.is_encryption_ready()
        key_present = bool(self.config.raw_encryption_key.strip())
        if not key_present:
            enc_status = "missing"
        elif key_valid:
            enc_status = "valid"
        else:
            enc_status = "invalid"

        db_records = {r.platform: r for r in self.repo.list_credentials(owner_key)}
        summaries: List[PlatformConfigSummary] = []
        env_available: List[str] = []

        # 1. Google / YouTube
        yt_db = db_records.get("youtube")
        has_env_yt = bool(self.config.google_client_id and self.config.google_client_secret)
        if has_env_yt:
            env_available.append("youtube")

        if yt_db:
            summaries.append(
                PlatformConfigSummary(
                    platform="youtube",
                    name="Google / YouTube",
                    client_id=yt_db.client_id,
                    has_secret=bool(yt_db.client_secret_enc),
                    is_enabled=yt_db.is_enabled,
                    config_source=yt_db.config_source,
                    last_validated_at=yt_db.last_validated_at,
                    validation_status=yt_db.validation_status,
                    validation_error=yt_db.validation_error,
                    dependent_accounts_count=self.repo.count_dependent_accounts(owner_key, "youtube"),
                    redirect_uri=self.config.get_redirect_uri("youtube"),
                    required_scopes=list(YOUTUBE_SCOPES),
                    updated_at=yt_db.updated_at,
                )
            )
        elif has_env_yt:
            summaries.append(
                PlatformConfigSummary(
                    platform="youtube",
                    name="Google / YouTube",
                    client_id=self.config.google_client_id,
                    has_secret=True,
                    is_enabled=True,
                    config_source="environment",
                    last_validated_at=None,
                    validation_status="not_validated",
                    validation_error=None,
                    dependent_accounts_count=self.repo.count_dependent_accounts(owner_key, "youtube"),
                    redirect_uri=self.config.get_redirect_uri("youtube"),
                    required_scopes=list(YOUTUBE_SCOPES),
                    updated_at=None,
                )
            )
        else:
            summaries.append(
                PlatformConfigSummary(
                    platform="youtube",
                    name="Google / YouTube",
                    client_id=None,
                    has_secret=False,
                    is_enabled=False,
                    config_source="none",
                    last_validated_at=None,
                    validation_status="not_validated",
                    validation_error=None,
                    dependent_accounts_count=self.repo.count_dependent_accounts(owner_key, "youtube"),
                    redirect_uri=self.config.get_redirect_uri("youtube"),
                    required_scopes=list(YOUTUBE_SCOPES),
                    updated_at=None,
                )
            )

        # 2. Meta (Instagram & Facebook)
        meta_db = db_records.get("meta")
        has_env_meta = bool(self.config.meta_app_id and self.config.meta_app_secret)
        if has_env_meta:
            env_available.append("meta")

        if meta_db:
            summaries.append(
                PlatformConfigSummary(
                    platform="meta",
                    name="Meta (Instagram & Facebook)",
                    client_id=meta_db.client_id,
                    has_secret=bool(meta_db.client_secret_enc),
                    is_enabled=meta_db.is_enabled,
                    config_source=meta_db.config_source,
                    last_validated_at=meta_db.last_validated_at,
                    validation_status=meta_db.validation_status,
                    validation_error=meta_db.validation_error,
                    dependent_accounts_count=self.repo.count_dependent_accounts(owner_key, "meta"),
                    redirect_uri=self.config.get_redirect_uri("facebook"),
                    required_scopes=list(set(FACEBOOK_SCOPES + INSTAGRAM_META_SCOPES)),
                    updated_at=meta_db.updated_at,
                )
            )
        elif has_env_meta:
            summaries.append(
                PlatformConfigSummary(
                    platform="meta",
                    name="Meta (Instagram & Facebook)",
                    client_id=self.config.meta_app_id,
                    has_secret=True,
                    is_enabled=True,
                    config_source="environment",
                    last_validated_at=None,
                    validation_status="not_validated",
                    validation_error=None,
                    dependent_accounts_count=self.repo.count_dependent_accounts(owner_key, "meta"),
                    redirect_uri=self.config.get_redirect_uri("facebook"),
                    required_scopes=list(set(FACEBOOK_SCOPES + INSTAGRAM_META_SCOPES)),
                    updated_at=None,
                )
            )
        else:
            summaries.append(
                PlatformConfigSummary(
                    platform="meta",
                    name="Meta (Instagram & Facebook)",
                    client_id=None,
                    has_secret=False,
                    is_enabled=False,
                    config_source="none",
                    last_validated_at=None,
                    validation_status="not_validated",
                    validation_error=None,
                    dependent_accounts_count=self.repo.count_dependent_accounts(owner_key, "meta"),
                    redirect_uri=self.config.get_redirect_uri("facebook"),
                    required_scopes=list(set(FACEBOOK_SCOPES + INSTAGRAM_META_SCOPES)),
                    updated_at=None,
                )
            )

        # Actions & Overall Status
        required_actions: List[str] = []
        if enc_status != "valid":
            required_actions.append(
                "Configure a valid 256-bit ZEZEDIT_SOCIAL_ENCRYPTION_KEY in .env before managing credentials."
            )
        configured_count = sum(1 for s in summaries if s.has_secret and s.client_id)
        if configured_count == 0:
            overall = "missing_credentials"
            required_actions.append("Add Google or Meta application credentials to enable social publishing.")
        elif configured_count < len(summaries):
            overall = "partially_configured"
        else:
            overall = "ready"

        if enc_status != "valid":
            overall = "blocked"

        return ConfigurationCenterStatusResponse(
            social_publishing_enabled=True,
            encryption_key_status=enc_status,
            encryption_key_present=key_present,
            encryption_key_valid=key_valid,
            platforms=summaries,
            has_env_credentials=len(env_available) > 0,
            env_platforms_available=env_available,
            callback_url_match=True,
            overall_status=overall,
            required_actions=required_actions,
        )

    # -------------------------------------------------------------------------
    # Credential Add / Update / Remove / Toggle
    # -------------------------------------------------------------------------

    def save_platform_credentials(
        self,
        owner_key: str,
        platform: str,
        req: PlatformCredentialSaveRequest,
    ) -> PlatformConfigSummary:
        self._require_enabled()
        if platform not in SUPPORTED_CONFIG_PLATFORMS:
            raise ValidationError(f"Unsupported configuration platform '{platform}'. Supported: {', '.join(SUPPORTED_CONFIG_PLATFORMS)}")

        key_bytes = self.config.get_master_key_bytes()
        client_id = req.client_id.strip()
        if not client_id:
            raise ValidationError("Client ID / App ID cannot be empty.")

        existing = self.repo.get_credential(owner_key, platform)
        secret_raw = (req.client_secret or "").strip()

        if secret_raw:
            secret_enc = self.cipher.encrypt(
                secret_raw,
                account_id=f"app_{platform}",
                platform=platform,
                key_bytes=key_bytes,
            )
        elif existing and existing.client_secret_enc:
            # Keep existing secret unchanged
            secret_enc = existing.client_secret_enc
        else:
            raise ValidationError(f"Client Secret is required for new {platform.capitalize()} configuration.")

        is_enabled = req.is_enabled if req.is_enabled is not None else (existing.is_enabled if existing else True)

        self.repo.upsert_credential(
            owner_key=owner_key,
            platform=platform,
            client_id=client_id,
            client_secret_enc=secret_enc,
            is_enabled=is_enabled,
            config_source="database",
            validation_status="not_validated",
            validation_error=None,
        )

        status = self.get_status(owner_key)
        return next(p for p in status.platforms if p.platform == platform)

    def toggle_platform(self, owner_key: str, platform: str, is_enabled: bool) -> PlatformConfigSummary:
        self._require_enabled()
        if platform not in SUPPORTED_CONFIG_PLATFORMS:
            raise ValidationError(f"Unsupported platform '{platform}'.")

        existing = self.repo.get_credential(owner_key, platform)
        if existing:
            self.repo.toggle_enabled(owner_key, platform, is_enabled)
        else:
            # If present in .env, import into DB and set enabled flag
            has_env = (
                bool(self.config.google_client_id and self.config.google_client_secret)
                if platform == "youtube"
                else bool(self.config.meta_app_id and self.config.meta_app_secret)
            )
            if not has_env:
                raise NotFoundError(f"No stored or environment credentials found for '{platform}'.")

            key_bytes = self.config.get_master_key_bytes()
            if platform == "youtube":
                cid = self.config.google_client_id
                sec = self.config.google_client_secret
            else:
                cid = self.config.meta_app_id
                sec = self.config.meta_app_secret

            sec_enc = self.cipher.encrypt(sec, account_id=f"app_{platform}", platform=platform, key_bytes=key_bytes)
            self.repo.upsert_credential(
                owner_key=owner_key,
                platform=platform,
                client_id=cid,
                client_secret_enc=sec_enc,
                is_enabled=is_enabled,
                config_source="imported_env",
            )

        status = self.get_status(owner_key)
        return next(p for p in status.platforms if p.platform == platform)

    def inspect_removal_impact(self, owner_key: str, platform: str) -> PlatformRemovalImpactResponse:
        self._require_enabled()
        count = self.repo.count_dependent_accounts(owner_key, platform)
        if count > 0:
            warning = (
                f"Removing {platform.capitalize()} credentials will prevent reconnecting or refreshing tokens "
                f"for {count} connected account(s). Existing account records, videos, drafts, and publication "
                f"history will remain safe in your database."
            )
        else:
            warning = f"No connected accounts depend on {platform.capitalize()} credentials. Safe to remove."
        return PlatformRemovalImpactResponse(
            platform=platform,
            affected_accounts_count=count,
            warning_message=warning,
            can_remove=True,
        )

    def remove_credentials(self, owner_key: str, platform: str, force: bool = False) -> PlatformRemovalImpactResponse:
        self._require_enabled()
        impact = self.inspect_removal_impact(owner_key, platform)
        if impact.affected_accounts_count > 0 and not force:
            raise AppError(
                code="DEPENDENT_ACCOUNTS_REQUIRE_CONFIRMATION",
                message=(
                    f"{impact.affected_accounts_count} connected account(s) depend on these credentials. "
                    "Confirm deletion with force=true to proceed."
                ),
                status_code=409,
                details={"affected_accounts_count": impact.affected_accounts_count},
            )

        self.repo.delete_credential(owner_key, platform)
        return impact

    # -------------------------------------------------------------------------
    # Import from .env
    # -------------------------------------------------------------------------

    def import_from_env(self, owner_key: str, overwrite: bool = False) -> EnvImportResultResponse:
        self._require_enabled()
        key_bytes = self.config.get_master_key_bytes()

        imported: List[str] = []
        conflicts: List[EnvImportConflictItem] = []
        skipped: List[str] = []

        # Check YouTube
        if self.config.google_client_id and self.config.google_client_secret:
            existing_yt = self.repo.get_credential(owner_key, "youtube")
            if existing_yt and not overwrite:
                conflicts.append(
                    EnvImportConflictItem(
                        platform="youtube",
                        existing_source=existing_yt.config_source,
                        env_client_id=self.config.google_client_id,
                    )
                )
            else:
                sec_enc = self.cipher.encrypt(
                    self.config.google_client_secret,
                    account_id="app_youtube",
                    platform="youtube",
                    key_bytes=key_bytes,
                )
                self.repo.upsert_credential(
                    owner_key=owner_key,
                    platform="youtube",
                    client_id=self.config.google_client_id,
                    client_secret_enc=sec_enc,
                    is_enabled=True,
                    config_source="imported_env",
                )
                imported.append("youtube")
        else:
            skipped.append("youtube")

        # Check Meta
        if self.config.meta_app_id and self.config.meta_app_secret:
            existing_meta = self.repo.get_credential(owner_key, "meta")
            if existing_meta and not overwrite:
                conflicts.append(
                    EnvImportConflictItem(
                        platform="meta",
                        existing_source=existing_meta.config_source,
                        env_client_id=self.config.meta_app_id,
                    )
                )
            else:
                sec_enc = self.cipher.encrypt(
                    self.config.meta_app_secret,
                    account_id="app_meta",
                    platform="meta",
                    key_bytes=key_bytes,
                )
                self.repo.upsert_credential(
                    owner_key=owner_key,
                    platform="meta",
                    client_id=self.config.meta_app_id,
                    client_secret_enc=sec_enc,
                    is_enabled=True,
                    config_source="imported_env",
                )
                imported.append("meta")
        else:
            skipped.append("meta")

        if conflicts and not imported:
            msg = f"Credentials already exist in database for {', '.join(c.platform for c in conflicts)}. Review conflict."
        elif imported and conflicts:
            msg = f"Imported {', '.join(imported)}. Conflicts detected for {', '.join(c.platform for c in conflicts)}."
        elif imported:
            msg = f"Successfully imported {', '.join(imported)} credentials from .env into encrypted storage."
        else:
            msg = "No social credentials found in .env to import."

        return EnvImportResultResponse(
            imported_platforms=imported,
            conflicts=conflicts,
            skipped_platforms=skipped,
            message=msg,
        )

    # -------------------------------------------------------------------------
    # Test / Validate Platform Configuration
    # -------------------------------------------------------------------------

    def test_platform_configuration(self, owner_key: str, platform: str) -> PlatformValidationResponse:
        self._require_enabled()
        if platform not in SUPPORTED_CONFIG_PLATFORMS:
            raise ValidationError(f"Unsupported platform '{platform}'.")

        key_ready = self.config.is_encryption_ready()
        now_iso = datetime.now(timezone.utc).isoformat()
        checks: Dict[str, bool] = {"encryption_key": key_ready}

        # Resolve credentials (DB first, then .env)
        cred = self.repo.get_credential(owner_key, platform)
        if cred:
            client_id = cred.client_id
            has_secret = bool(cred.client_secret_enc)
            is_enabled = cred.is_enabled
            try:
                # Decrypt test
                self.cipher.decrypt(
                    cred.client_secret_enc,
                    account_id=f"app_{platform}",
                    platform=platform,
                )
                checks["secret_decryptable"] = True
            except Exception:
                checks["secret_decryptable"] = False
        else:
            is_enabled = True
            if platform == "youtube":
                client_id = self.config.google_client_id
                has_secret = bool(self.config.google_client_secret)
            else:
                client_id = self.config.meta_app_id
                has_secret = bool(self.config.meta_app_secret)
            checks["secret_decryptable"] = has_secret

        checks["client_id_present"] = bool(client_id)
        checks["client_secret_present"] = has_secret
        checks["platform_enabled"] = is_enabled

        # Format checks
        if platform == "youtube":
            checks["client_id_format"] = bool(client_id and ("apps.googleusercontent.com" in client_id or len(client_id) > 10))
            redirect_uri = self.config.get_redirect_uri("youtube")
        else:
            checks["client_id_format"] = bool(client_id and client_id.isdigit() and len(client_id) >= 10)
            redirect_uri = self.config.get_redirect_uri("facebook")

        checks["redirect_uri_valid"] = bool(redirect_uri and redirect_uri.startswith("http"))

        is_valid = all(checks.values())
        status = "valid" if is_valid else "invalid"
        error_msg = None if is_valid else f"Configuration validation failed for {platform}: missing or malformed fields."

        if cred:
            self.repo.update_validation(
                owner_key,
                platform,
                status=status,
                error=error_msg,
                validated_at=now_iso,
            )

        return PlatformValidationResponse(
            platform=platform,
            status=status,
            message="Configuration is valid and ready for OAuth connection." if is_valid else error_msg or "Validation failed.",
            checks=checks,
            last_validated_at=now_iso,
        )

    # -------------------------------------------------------------------------
    # Setup Guides
    # -------------------------------------------------------------------------

    def get_setup_guides(self) -> List[SetupGuideSection]:
        yt_redirect = self.config.get_redirect_uri("youtube")
        fb_redirect = self.config.get_redirect_uri("facebook")
        ig_redirect = self.config.get_redirect_uri("instagram")

        return [
            SetupGuideSection(
                platform="youtube",
                title="Google Cloud & YouTube Data API v3 Setup Guide",
                portal_name="Google Cloud Console",
                portal_url="https://console.cloud.google.com/",
                redirect_uri=yt_redirect,
                scopes=list(YOUTUBE_SCOPES),
                steps=[
                    SetupGuideStep(
                        step_number=1,
                        title="Create or Select a Google Cloud Project",
                        instructions="Log in to Google Cloud Console, click the project selector at the top, and click 'New Project'. Enter a project name like 'ZEZEdit Publisher'.",
                    ),
                    SetupGuideStep(
                        step_number=2,
                        title="Enable YouTube Data API v3",
                        instructions="Navigate to 'APIs & Services' > 'Library', search for 'YouTube Data API v3', click it, and click 'Enable'.",
                    ),
                    SetupGuideStep(
                        step_number=3,
                        title="Configure OAuth Consent Screen",
                        instructions="Go to 'APIs & Services' > 'OAuth consent screen'. Select 'External' user type, fill in App Name ('ZEZEdit') and your email. Under Scopes, add '.../auth/youtube.upload' and '.../auth/youtube.readonly'. Under 'Test users', add your Google email address.",
                    ),
                    SetupGuideStep(
                        step_number=4,
                        title="Create Web Application Credentials",
                        instructions="Go to 'Credentials' > 'Create Credentials' > 'OAuth client ID'. Select 'Web application' as the Application type. Under 'Authorized redirect URIs', add the exact ZEZEdit redirect URI.",
                        target_field="Authorized redirect URIs",
                        copyable_value=yt_redirect,
                    ),
                    SetupGuideStep(
                        step_number=5,
                        title="Save Client ID and Client Secret in ZEZEdit",
                        instructions="Copy the generated Client ID and Client Secret from Google Cloud Console into the ZEZEdit Google / YouTube form and click Save.",
                        target_field="Client ID & Secret",
                    ),
                ],
                common_errors=[
                    {
                        "error": "redirect_uri_mismatch",
                        "solution": f"Ensure the redirect URI in Google Cloud Console exactly matches '{yt_redirect}' with no trailing slash.",
                    },
                    {
                        "error": "access_denied / 403: App not verified",
                        "solution": "While in Testing mode, your Google account must be explicitly listed under 'Test users' on the OAuth consent screen.",
                    },
                ],
            ),
            SetupGuideSection(
                platform="meta",
                title="Meta for Developers (Instagram & Facebook) Setup Guide",
                portal_name="Meta for Developers",
                portal_url="https://developers.facebook.com/",
                redirect_uri=fb_redirect,
                scopes=list(set(FACEBOOK_SCOPES + INSTAGRAM_META_SCOPES)),
                steps=[
                    SetupGuideStep(
                        step_number=1,
                        title="Create a Meta Developer App",
                        instructions="Log in to Meta for Developers, go to 'My Apps', and click 'Create App'. Choose 'Business' app type.",
                    ),
                    SetupGuideStep(
                        step_number=2,
                        title="Add Facebook Login for Business & Instagram Graph API",
                        instructions="In your app dashboard, add 'Facebook Login for Business' and 'Instagram Graph API' products.",
                    ),
                    SetupGuideStep(
                        step_number=3,
                        title="Configure OAuth Redirect URIs",
                        instructions="Under Facebook Login > Settings, add both the Facebook and Instagram redirect URIs to 'Valid OAuth Redirect URIs'.",
                        target_field="Valid OAuth Redirect URIs",
                        copyable_value=f"{fb_redirect}\n{ig_redirect}",
                    ),
                    SetupGuideStep(
                        step_number=4,
                        title="Copy App ID and App Secret",
                        instructions="Go to 'App settings' > 'Basic'. Copy your App ID and click 'Show' to copy your App Secret. Paste them into ZEZEdit Meta configuration.",
                        target_field="App ID & Secret",
                    ),
                ],
                common_errors=[
                    {
                        "error": "Personal Instagram account unsupported",
                        "solution": "Meta's Content Publishing API requires an Instagram Professional (Business or Creator) account linked to a Facebook Page.",
                    },
                    {
                        "error": "HTTPS Public Base URL Required",
                        "solution": "Instagram Reels container ingestion requires a public HTTPS origin (e.g. Cloudflare Tunnel or domain) for ZEZEDIT_SOCIAL_PUBLIC_BASE_URL.",
                    },
                ],
            ),
        ]

    # -------------------------------------------------------------------------
    # OAuth Credential Resolution Engine (DB Precedence)
    # -------------------------------------------------------------------------

    def resolve_oauth_credentials(
        self,
        owner_key: str,
        platform: str,
        redirect_uri: Optional[str] = None,
    ) -> PlatformOAuthCredentials:
        """Resolve active OAuth credentials for platform, adhering to DB > .env precedence."""
        self._require_enabled()
        key_bytes = self.config.get_master_key_bytes()
        validated_redirect = self.config.validate_redirect_uri(platform, redirect_uri)

        db_platform = "meta" if platform in ("instagram", "facebook") else "youtube"
        db_cred = self.repo.get_credential(owner_key, db_platform)

        if db_cred:
            if not db_cred.is_enabled:
                raise AppError(
                    code="SOCIAL_PLATFORM_DISABLED",
                    message=f"Integration for '{platform}' is currently disabled in the Social Platform Configuration Center.",
                    status_code=403,
                    details={"platform": platform},
                )
            client_id = db_cred.client_id
            client_secret = self.cipher.decrypt(
                db_cred.client_secret_enc,
                account_id=f"app_{db_platform}",
                platform=db_platform,
                key_bytes=key_bytes,
            )
            auth_mode = "google" if platform == "youtube" else "facebook_business"
            return PlatformOAuthCredentials(
                platform=platform,
                client_id=client_id,
                client_secret=client_secret,
                redirect_uri=validated_redirect,
                auth_mode=auth_mode,
            )

        # Fallback to .env configuration
        return self.config.require_platform_oauth(platform, redirect_uri=validated_redirect)
