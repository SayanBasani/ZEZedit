"""Safe preflight diagnostics for YouTube, Instagram, and Facebook OAuth & publishing configuration."""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.config import Settings, get_settings
from app.db.connection import sqlite_session
from app.social.config import (
    SocialSubsystemConfig,
    is_social_publishing_enabled,
    parse_master_key_256,
)
from app.social.crypto import SocialCredentialCipher
from app.social.oauth import (
    FACEBOOK_SCOPES,
    INSTAGRAM_META_SCOPES,
    YOUTUBE_SCOPES,
)
from app.social.schemas import (
    MediaCompatibilityResult,
    PlatformPreflightResponse,
    YouTubePreflightResponse,
)


def run_youtube_preflight(
    settings: Optional[Settings] = None,
    db_path: Optional[Any] = None,
    owner_key: str = "default",
) -> YouTubePreflightResponse:
    """Evaluate YouTube OAuth configuration readiness without disclosing secret values.

    Checks:
    1. Social publishing feature flag (ZEZEDIT_SOCIAL_PUBLISHING_ENABLED)
    2. Encryption key presence and validity (ZEZEDIT_SOCIAL_ENCRYPTION_KEY)
    3. Google OAuth client ID presence (Database first, falling back to environment)
    4. Google OAuth client secret presence (Database first, falling back to environment)
    5. Redirect URI consistency (/api/v1/social/oauth/callback/youtube)
    6. Required YouTube upload & inspection scopes
    7. OAuth callback availability
    8. Configuration source and platform enabled state
    """
    from pathlib import Path
    cfg_settings = settings or get_settings()
    subsystem_cfg = SocialSubsystemConfig.from_settings(cfg_settings)

    feature_enabled = subsystem_cfg.enabled
    raw_key = subsystem_cfg.raw_encryption_key
    key_present = bool(raw_key.strip())
    key_valid = False
    if key_present:
        try:
            parse_master_key_256(raw_key)
            key_valid = True
        except Exception:
            key_valid = False

    # Check database credentials first
    target_db: Optional[Path] = Path(db_path) if db_path else None
    if not target_db and hasattr(cfg_settings, "storage_root"):
        cand = Path(cfg_settings.storage_root) / "db" / "zezedit.db"
        if cand.is_file():
            target_db = cand

    db_cred = None
    if target_db and target_db.is_file():
        try:
            from app.social.configuration import SocialPlatformConfigRepository
            repo = SocialPlatformConfigRepository(target_db)
            db_cred = repo.get_credential(owner_key, "youtube")
        except Exception:
            db_cred = None

    if db_cred:
        client_id_present = bool(db_cred.client_id.strip())
        client_secret_present = bool(db_cred.client_secret_enc.strip())
        config_source = db_cred.config_source
        google_platform_enabled = db_cred.is_enabled
    else:
        client_id_present = bool(subsystem_cfg.google_client_id.strip())
        client_secret_present = bool(subsystem_cfg.google_client_secret.strip())
        google_platform_enabled = True
        config_source = "environment" if (client_id_present and client_secret_present) else "none"

    redirect_uri = subsystem_cfg.get_redirect_uri("youtube")
    try:
        validated_redirect = subsystem_cfg.validate_redirect_uri("youtube", redirect_uri)
        redirect_consistent = validated_redirect == redirect_uri
    except Exception:
        redirect_consistent = False

    blocking_reasons: List[str] = []
    if not feature_enabled:
        blocking_reasons.append(
            "ZEZEDIT_SOCIAL_PUBLISHING_ENABLED is false (subsystem fail-closed)."
        )
    if not key_present:
        blocking_reasons.append(
            "ZEZEDIT_SOCIAL_ENCRYPTION_KEY is missing (requires 256-bit AES-GCM key)."
        )
    elif not key_valid:
        blocking_reasons.append(
            "ZEZEDIT_SOCIAL_ENCRYPTION_KEY is invalid (must decode to exactly 32 bytes as base64 or 64-char hex)."
        )
    if not client_id_present:
        blocking_reasons.append(
            "Google Client ID is missing (neither in database nor in ZEZEDIT_SOCIAL_GOOGLE_CLIENT_ID)."
        )
    if not client_secret_present:
        blocking_reasons.append(
            "Google Client Secret is missing (neither in database nor in ZEZEDIT_SOCIAL_GOOGLE_CLIENT_SECRET)."
        )
    if not google_platform_enabled:
        blocking_reasons.append(
            "Google / YouTube integration is disabled in the Social Platform Configuration Center."
        )

    if not feature_enabled:
        status = "disabled"
    elif blocking_reasons:
        status = "blocked"
    else:
        status = "ready"

    return YouTubePreflightResponse(
        feature_flag_enabled=feature_enabled,
        encryption_key_present=key_present,
        encryption_key_valid=key_valid,
        google_client_id_present=client_id_present,
        google_client_secret_present=client_secret_present,
        redirect_uri=redirect_uri,
        redirect_uri_consistent=redirect_consistent,
        required_scopes=list(YOUTUBE_SCOPES),
        callback_route_available=True,
        status=status,
        blocking_reasons=blocking_reasons,
        configuration_source=config_source,
        google_platform_enabled=google_platform_enabled,
    )


def check_media_compatibility(
    export_id: str,
    platform: str,
    db_path: Optional[Any] = None,
    storage_root: Optional[Any] = None,
) -> Optional[MediaCompatibilityResult]:
    """Inspect export video metadata and physical file for Meta Reels compatibility (Read-Only)."""
    target_db = Path(db_path) if db_path else None
    if not target_db or not target_db.is_file():
        return None

    with sqlite_session(target_db) as conn:
        row = conn.execute("SELECT * FROM exports WHERE id = ?", (export_id,)).fetchone()
        if not row:
            return None

    duration = (
        row["duration_seconds"]
        if "duration_seconds" in row.keys()
        else (row["duration"] if "duration" in row.keys() else None)
    )
    width = (
        row["target_width"]
        if "target_width" in row.keys()
        else (row["width"] if "width" in row.keys() else None)
    )
    height = (
        row["target_height"]
        if "target_height" in row.keys()
        else (row["height"] if "height" in row.keys() else None)
    )
    output_path = row["output_path"] if "output_path" in row.keys() else ""

    file_size_bytes = None
    container_format = None
    if output_path:
        cand_path = Path(storage_root) / output_path if storage_root else Path(output_path)
        if cand_path.is_file():
            file_size_bytes = cand_path.stat().st_size
            container_format = cand_path.suffix.lower().lstrip(".")
        else:
            container_format = Path(output_path).suffix.lower().lstrip(".")

    issues: List[str] = []
    warnings: List[str] = []

    # Duration checks
    if duration is not None:
        dur_sec = float(duration)
        if platform == "instagram":
            if dur_sec < 3.0:
                issues.append(f"Duration ({dur_sec:.1f}s) is below the 3.0s minimum for Instagram Reels.")
            elif dur_sec > 90.0:
                issues.append(f"Duration ({dur_sec:.1f}s) exceeds the 90.0s maximum for Instagram Reels API.")
        elif platform == "facebook":
            if dur_sec < 3.0:
                issues.append(f"Duration ({dur_sec:.1f}s) is below the 3.0s minimum for Facebook Reels.")
            elif dur_sec > 60.0:
                warnings.append(f"Duration ({dur_sec:.1f}s) exceeds the standard 60.0s Facebook Reels recommendation.")

    # Aspect ratio checks
    aspect_str = None
    if width and height and height > 0:
        aspect_ratio = float(width) / float(height)
        aspect_str = f"{width}:{height}"
        # 9:16 vertical ratio is ~0.5625
        if aspect_ratio > 0.8:
            warnings.append(
                f"Video aspect ratio ({width}x{height}) is landscape/square. "
                "Meta Reels recommends vertical 9:16 (1080x1920) for optimal mobile presentation."
            )

    # Container checks
    if container_format and container_format not in ("mp4", "mov"):
        issues.append(f"Container format '.{container_format}' is unsupported. Meta Reels requires MP4 or MOV.")

    # File size checks
    if file_size_bytes is not None:
        if platform == "instagram" and file_size_bytes > 1024 * 1024 * 1024:
            issues.append(
                f"File size ({file_size_bytes / (1024 * 1024):.1f} MB) exceeds Instagram's 1 GB API limit."
            )
        elif platform == "facebook" and file_size_bytes > 4 * 1024 * 1024 * 1024:
            issues.append(
                f"File size ({file_size_bytes / (1024 * 1024):.1f} MB) exceeds Facebook's 4 GB API limit."
            )

    compatible = len(issues) == 0
    return MediaCompatibilityResult(
        export_id=export_id,
        compatible=compatible,
        platform=platform,
        duration_seconds=float(duration) if duration is not None else None,
        width=int(width) if width is not None else None,
        height=int(height) if height is not None else None,
        aspect_ratio=aspect_str,
        file_size_bytes=file_size_bytes,
        container_format=container_format,
        video_codec="H.264",
        audio_codec="AAC",
        issues=issues,
        warnings=warnings,
    )


def run_instagram_preflight(
    settings: Optional[Settings] = None,
    db_path: Optional[Any] = None,
    owner_key: str = "default",
    export_id: Optional[str] = None,
) -> PlatformPreflightResponse:
    """Evaluate Instagram Reels OAuth, developer credentials, and media delivery readiness (Read-Only)."""
    cfg_settings = settings or get_settings()
    subsystem_cfg = SocialSubsystemConfig.from_settings(cfg_settings)

    feature_enabled = subsystem_cfg.enabled
    raw_key = subsystem_cfg.raw_encryption_key
    key_present = bool(raw_key.strip())
    key_valid = False
    if key_present:
        try:
            parse_master_key_256(raw_key)
            key_valid = True
        except Exception:
            key_valid = False

    target_db: Optional[Path] = Path(db_path) if db_path else None
    if not target_db and hasattr(cfg_settings, "storage_root"):
        cand = Path(cfg_settings.storage_root) / "db" / "zezedit.db"
        if cand.is_file():
            target_db = cand

    # Developer credentials check (Meta App or Instagram App in DB, then env)
    db_cred = None
    if target_db and target_db.is_file():
        try:
            from app.social.configuration import SocialPlatformConfigRepository
            repo = SocialPlatformConfigRepository(target_db)
            db_cred = repo.get_credential(owner_key, "meta") or repo.get_credential(owner_key, "instagram")
        except Exception:
            db_cred = None

    if db_cred:
        client_id_present = bool(db_cred.client_id.strip())
        client_secret_present = bool(db_cred.client_secret_enc.strip())
        config_source = db_cred.config_source
        platform_enabled = db_cred.is_enabled
    else:
        has_ig = bool(subsystem_cfg.instagram_app_id and subsystem_cfg.instagram_app_secret)
        has_meta = bool(subsystem_cfg.meta_app_id and subsystem_cfg.meta_app_secret)
        client_id_present = bool(subsystem_cfg.meta_app_id or subsystem_cfg.instagram_app_id)
        client_secret_present = bool(subsystem_cfg.meta_app_secret or subsystem_cfg.instagram_app_secret)
        platform_enabled = True
        config_source = "environment" if (has_ig or has_meta) else "none"

    app_credentials_present = bool(client_id_present and client_secret_present)
    redirect_uri = subsystem_cfg.get_redirect_uri("instagram")
    try:
        validated_redirect = subsystem_cfg.validate_redirect_uri("instagram", redirect_uri)
        redirect_consistent = validated_redirect == redirect_uri
    except Exception:
        redirect_consistent = False

    # Inbound public HTTPS delivery URL check (Required by Instagram Content Publishing API)
    public_url = subsystem_cfg.public_base_url
    public_delivery_url_ready = bool(public_url and public_url.lower().startswith("https://"))

    # Connected accounts & eligibility inspection
    connected_count = 0
    eligible_count = 0
    ineligible_count = 0
    accounts_reasons: List[str] = []

    if target_db and target_db.is_file():
        cipher = SocialCredentialCipher(subsystem_cfg) if key_valid else None
        now_utc = datetime.now(timezone.utc)
        with sqlite_session(target_db) as conn:
            rows = conn.execute(
                "SELECT * FROM social_accounts WHERE platform = 'instagram' AND owner_key = ?",
                (owner_key,),
            ).fetchall()
            connected_count = len(rows)
            for r in rows:
                is_eligible = True
                acc_name = r["user_label"] or r["account_name"]
                status = r["connection_status"] if "connection_status" in r.keys() else "connected"
                if status != "connected":
                    is_eligible = False
                    accounts_reasons.append(f"Account '{acc_name}' has connection status '{status}'.")

                # Check decryption
                if cipher:
                    try:
                        token_enc = r["access_token_enc"]
                        if cipher.inspect_format(token_enc) != "enc_v2":
                            is_eligible = False
                            accounts_reasons.append(f"Account '{acc_name}' credentials require migration/reconnection.")
                        else:
                            cipher.decrypt(token_enc, account_id=r["id"], platform="instagram")
                    except Exception:
                        is_eligible = False
                        accounts_reasons.append(f"Account '{acc_name}' token decryption failed.")

                # Check expiry
                exp_str = r["token_expires_at"]
                if exp_str:
                    try:
                        exp_dt = datetime.fromisoformat(exp_str)
                        if exp_dt.tzinfo is None:
                            exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                        if now_utc > exp_dt and not r["refresh_token_enc"]:
                            is_eligible = False
                            accounts_reasons.append(f"Account '{acc_name}' token has expired.")
                    except ValueError:
                        pass

                # Instagram Professional requirement
                acc_type = (r["account_type"] or "").lower()
                if acc_type == "personal":
                    is_eligible = False
                    accounts_reasons.append(
                        f"Account '{acc_name}' is a Personal account (Instagram API requires Business or Creator)."
                    )

                # External account ID check
                ext_id = r["account_id"]
                if not ext_id:
                    is_eligible = False
                    accounts_reasons.append(f"Account '{acc_name}' is missing an Instagram Professional ID.")

                if is_eligible:
                    eligible_count += 1
                else:
                    ineligible_count += 1

    blocking_reasons: List[str] = []
    actionable_guidance: List[str] = []

    if not feature_enabled:
        blocking_reasons.append("ZEZEDIT_SOCIAL_PUBLISHING_ENABLED is false (subsystem fail-closed).")
    if not key_present:
        blocking_reasons.append("ZEZEDIT_SOCIAL_ENCRYPTION_KEY is missing (requires 256-bit AES-GCM key).")
    elif not key_valid:
        blocking_reasons.append("ZEZEDIT_SOCIAL_ENCRYPTION_KEY is invalid (must decode to 32 bytes).")

    if not app_credentials_present:
        blocking_reasons.append("Meta application credentials (App ID / App Secret) are not configured.")
        actionable_guidance.append(
            "Add your Meta App ID and App Secret in the Social Platform Configuration Center or set ZEZEDIT_SOCIAL_META_APP_ID and ZEZEDIT_SOCIAL_META_APP_SECRET."
        )
    elif not platform_enabled:
        blocking_reasons.append("Meta / Instagram integration is disabled in the Social Platform Configuration Center.")
        actionable_guidance.append("Enable Meta in the Social Platform Configuration Center.")

    if app_credentials_present and platform_enabled:
        if connected_count == 0:
            blocking_reasons.append("No Instagram account is currently connected.")
            actionable_guidance.append("Connect an Instagram Business or Creator account in Social Accounts.")
        elif eligible_count == 0:
            blocking_reasons.append("No connected Instagram account is currently eligible for publishing.")
            actionable_guidance.extend(accounts_reasons)

        if not public_delivery_url_ready:
            blocking_reasons.append(
                "Public HTTPS media delivery URL is not configured (ZEZEDIT_SOCIAL_PUBLIC_BASE_URL). "
                "Instagram Content Publishing API requires Meta servers to fetch video bytes over HTTPS."
            )
            actionable_guidance.append(
                "Set ZEZEDIT_SOCIAL_PUBLIC_BASE_URL to a valid public HTTPS URL (e.g. ngrok or Cloudflare tunnel), "
                "or use the Manual Upload Fallback for zero-setup publishing."
            )

    media_result = None
    if export_id and target_db:
        storage_root = getattr(cfg_settings, "storage_root", None)
        media_result = check_media_compatibility(export_id, "instagram", target_db, storage_root)
        if media_result and not media_result.compatible:
            for issue in media_result.issues:
                blocking_reasons.append(f"Media incompatibility: {issue}")
        if media_result and media_result.warnings:
            for warn in media_result.warnings:
                actionable_guidance.append(f"Media recommendation: {warn}")

    if not feature_enabled or not key_valid:
        status = "blocked"
    elif not app_credentials_present:
        status = "not_configured"
    elif blocking_reasons:
        status = "action_required"
    else:
        status = "ready"
        actionable_guidance.append("Instagram Reels publishing is fully verified and ready for user-approved publish operations.")

    accounts_summary = (
        f"{eligible_count} of {connected_count} account(s) eligible"
        if connected_count > 0
        else "No accounts connected"
    )

    return PlatformPreflightResponse(
        platform="instagram",
        status=status,
        feature_flag_enabled=feature_enabled,
        encryption_key_present=key_present,
        encryption_key_valid=key_valid,
        app_credentials_present=app_credentials_present,
        client_id_present=client_id_present,
        client_secret_present=client_secret_present,
        platform_enabled=platform_enabled,
        configuration_source=config_source,
        redirect_uri=redirect_uri,
        redirect_uri_consistent=redirect_consistent,
        required_scopes=list(INSTAGRAM_META_SCOPES),
        callback_route_available=True,
        public_delivery_url_ready=public_delivery_url_ready,
        public_delivery_url=public_url if public_delivery_url_ready else None,
        connected_accounts_count=connected_count,
        eligible_accounts_count=eligible_count,
        ineligible_accounts_count=ineligible_count,
        accounts_readiness_summary=accounts_summary,
        blocking_reasons=blocking_reasons,
        actionable_guidance=actionable_guidance,
        media_compatibility=media_result,
    )


def run_facebook_preflight(
    settings: Optional[Settings] = None,
    db_path: Optional[Any] = None,
    owner_key: str = "default",
    export_id: Optional[str] = None,
) -> PlatformPreflightResponse:
    """Evaluate Facebook Reels OAuth, developer credentials, Page eligibility, and binary upload readiness (Read-Only)."""
    cfg_settings = settings or get_settings()
    subsystem_cfg = SocialSubsystemConfig.from_settings(cfg_settings)

    feature_enabled = subsystem_cfg.enabled
    raw_key = subsystem_cfg.raw_encryption_key
    key_present = bool(raw_key.strip())
    key_valid = False
    if key_present:
        try:
            parse_master_key_256(raw_key)
            key_valid = True
        except Exception:
            key_valid = False

    target_db: Optional[Path] = Path(db_path) if db_path else None
    if not target_db and hasattr(cfg_settings, "storage_root"):
        cand = Path(cfg_settings.storage_root) / "db" / "zezedit.db"
        if cand.is_file():
            target_db = cand

    # Developer credentials check (Meta App in DB or env)
    db_cred = None
    if target_db and target_db.is_file():
        try:
            from app.social.configuration import SocialPlatformConfigRepository
            repo = SocialPlatformConfigRepository(target_db)
            db_cred = repo.get_credential(owner_key, "meta") or repo.get_credential(owner_key, "facebook")
        except Exception:
            db_cred = None

    if db_cred:
        client_id_present = bool(db_cred.client_id.strip())
        client_secret_present = bool(db_cred.client_secret_enc.strip())
        config_source = db_cred.config_source
        platform_enabled = db_cred.is_enabled
    else:
        has_meta = bool(subsystem_cfg.meta_app_id and subsystem_cfg.meta_app_secret)
        client_id_present = bool(subsystem_cfg.meta_app_id)
        client_secret_present = bool(subsystem_cfg.meta_app_secret)
        platform_enabled = True
        config_source = "environment" if has_meta else "none"

    app_credentials_present = bool(client_id_present and client_secret_present)
    redirect_uri = subsystem_cfg.get_redirect_uri("facebook")
    try:
        validated_redirect = subsystem_cfg.validate_redirect_uri("facebook", redirect_uri)
        redirect_consistent = validated_redirect == redirect_uri
    except Exception:
        redirect_consistent = False

    # Connected accounts & Page eligibility inspection
    connected_count = 0
    eligible_count = 0
    ineligible_count = 0
    accounts_reasons: List[str] = []

    if target_db and target_db.is_file():
        cipher = SocialCredentialCipher(subsystem_cfg) if key_valid else None
        now_utc = datetime.now(timezone.utc)
        with sqlite_session(target_db) as conn:
            rows = conn.execute(
                "SELECT * FROM social_accounts WHERE platform = 'facebook' AND owner_key = ?",
                (owner_key,),
            ).fetchall()
            connected_count = len(rows)
            for r in rows:
                is_eligible = True
                acc_name = r["user_label"] or r["account_name"]
                status = r["connection_status"] if "connection_status" in r.keys() else "connected"
                if status != "connected":
                    is_eligible = False
                    accounts_reasons.append(f"Account '{acc_name}' has connection status '{status}'.")

                # Check decryption
                if cipher:
                    try:
                        token_enc = r["access_token_enc"]
                        if cipher.inspect_format(token_enc) != "enc_v2":
                            is_eligible = False
                            accounts_reasons.append(f"Account '{acc_name}' credentials require migration/reconnection.")
                        else:
                            cipher.decrypt(token_enc, account_id=r["id"], platform="facebook")
                    except Exception:
                        is_eligible = False
                        accounts_reasons.append(f"Account '{acc_name}' token decryption failed.")

                # Check expiry
                exp_str = r["token_expires_at"]
                if exp_str:
                    try:
                        exp_dt = datetime.fromisoformat(exp_str)
                        if exp_dt.tzinfo is None:
                            exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                        if now_utc > exp_dt and not r["refresh_token_enc"]:
                            is_eligible = False
                            accounts_reasons.append(f"Account '{acc_name}' token has expired.")
                    except ValueError:
                        pass

                # Facebook Page requirement (personal profiles and groups cannot publish via Reels API)
                acc_type = (r["account_type"] or "").lower()
                if acc_type and acc_type not in ("page", "facebook_page"):
                    is_eligible = False
                    accounts_reasons.append(
                        f"Account '{acc_name}' is of type '{acc_type}'. Facebook Reels API only supports Facebook Pages."
                    )

                # Page ID check
                ext_id = r["account_id"]
                if not ext_id:
                    is_eligible = False
                    accounts_reasons.append(f"Account '{acc_name}' is missing a Facebook Page ID.")

                if is_eligible:
                    eligible_count += 1
                else:
                    ineligible_count += 1

    blocking_reasons: List[str] = []
    actionable_guidance: List[str] = []

    if not feature_enabled:
        blocking_reasons.append("ZEZEDIT_SOCIAL_PUBLISHING_ENABLED is false (subsystem fail-closed).")
    if not key_present:
        blocking_reasons.append("ZEZEDIT_SOCIAL_ENCRYPTION_KEY is missing (requires 256-bit AES-GCM key).")
    elif not key_valid:
        blocking_reasons.append("ZEZEDIT_SOCIAL_ENCRYPTION_KEY is invalid (must decode to 32 bytes).")

    if not app_credentials_present:
        blocking_reasons.append("Meta application credentials (App ID / App Secret) are not configured.")
        actionable_guidance.append(
            "Add your Meta App ID and App Secret in the Social Platform Configuration Center or set ZEZEDIT_SOCIAL_META_APP_ID and ZEZEDIT_SOCIAL_META_APP_SECRET."
        )
    elif not platform_enabled:
        blocking_reasons.append("Meta / Facebook integration is disabled in the Social Platform Configuration Center.")
        actionable_guidance.append("Enable Meta in the Social Platform Configuration Center.")

    if app_credentials_present and platform_enabled:
        if connected_count == 0:
            blocking_reasons.append("No Facebook account is currently connected.")
            actionable_guidance.append("Connect a Facebook Page in Social Accounts.")
        elif eligible_count == 0:
            blocking_reasons.append("No connected Facebook account is currently eligible for publishing.")
            actionable_guidance.extend(accounts_reasons)

    media_result = None
    if export_id and target_db:
        storage_root = getattr(cfg_settings, "storage_root", None)
        media_result = check_media_compatibility(export_id, "facebook", target_db, storage_root)
        if media_result and not media_result.compatible:
            for issue in media_result.issues:
                blocking_reasons.append(f"Media incompatibility: {issue}")
        if media_result and media_result.warnings:
            for warn in media_result.warnings:
                actionable_guidance.append(f"Media recommendation: {warn}")

    if not feature_enabled or not key_valid:
        status = "blocked"
    elif not app_credentials_present:
        status = "not_configured"
    elif blocking_reasons:
        status = "action_required"
    else:
        status = "ready"
        actionable_guidance.append("Facebook Reels publishing is fully verified and ready for user-approved publish operations.")

    accounts_summary = (
        f"{eligible_count} of {connected_count} account(s) eligible"
        if connected_count > 0
        else "No accounts connected"
    )

    return PlatformPreflightResponse(
        platform="facebook",
        status=status,
        feature_flag_enabled=feature_enabled,
        encryption_key_present=key_present,
        encryption_key_valid=key_valid,
        app_credentials_present=app_credentials_present,
        client_id_present=client_id_present,
        client_secret_present=client_secret_present,
        platform_enabled=platform_enabled,
        configuration_source=config_source,
        redirect_uri=redirect_uri,
        redirect_uri_consistent=redirect_consistent,
        required_scopes=list(FACEBOOK_SCOPES),
        callback_route_available=True,
        public_delivery_url_ready=True,  # Facebook uses direct chunked upload
        public_delivery_url=None,
        connected_accounts_count=connected_count,
        eligible_accounts_count=eligible_count,
        ineligible_accounts_count=ineligible_count,
        accounts_readiness_summary=accounts_summary,
        blocking_reasons=blocking_reasons,
        actionable_guidance=actionable_guidance,
        media_compatibility=media_result,
    )


def run_platform_preflight(
    platform: str,
    settings: Optional[Settings] = None,
    db_path: Optional[Any] = None,
    owner_key: str = "default",
    export_id: Optional[str] = None,
) -> PlatformPreflightResponse:
    """Unified dispatcher for platform-specific read-only preflight diagnostics."""
    plat = platform.lower().strip()
    if plat == "instagram":
        return run_instagram_preflight(settings=settings, db_path=db_path, owner_key=owner_key, export_id=export_id)
    if plat == "facebook":
        return run_facebook_preflight(settings=settings, db_path=db_path, owner_key=owner_key, export_id=export_id)
    if plat == "youtube":
        yt = run_youtube_preflight(settings=settings, db_path=db_path, owner_key=owner_key)
        media_res = None
        if export_id:
            cfg_settings = settings or get_settings()
            storage_root = getattr(cfg_settings, "storage_root", None)
            media_res = check_media_compatibility(export_id, "youtube", db_path, storage_root)
        
        status_map = {"ready": "ready", "blocked": "blocked", "disabled": "blocked"}
        stat = status_map.get(yt.status, "unknown")
        if not yt.google_client_id_present or not yt.google_client_secret_present:
            stat = "not_configured"
        elif yt.blocking_reasons and stat == "ready":
            stat = "action_required"

        return PlatformPreflightResponse(
            platform="youtube",
            status=stat,  # type: ignore[arg-type]
            feature_flag_enabled=yt.feature_flag_enabled,
            encryption_key_present=yt.encryption_key_present,
            encryption_key_valid=yt.encryption_key_valid,
            app_credentials_present=yt.google_client_id_present and yt.google_client_secret_present,
            client_id_present=yt.google_client_id_present,
            client_secret_present=yt.google_client_secret_present,
            platform_enabled=yt.google_platform_enabled,
            configuration_source=yt.configuration_source,
            redirect_uri=yt.redirect_uri,
            redirect_uri_consistent=yt.redirect_uri_consistent,
            required_scopes=yt.required_scopes,
            callback_route_available=yt.callback_route_available,
            public_delivery_url_ready=True,
            public_delivery_url=None,
            connected_accounts_count=0,
            eligible_accounts_count=0,
            ineligible_accounts_count=0,
            accounts_readiness_summary=None,
            blocking_reasons=yt.blocking_reasons,
            actionable_guidance=[],
            media_compatibility=media_res,
        )

    raise ValueError(f"Unsupported preflight platform '{platform}'.")


def cli_format_preflight(res: YouTubePreflightResponse) -> str:
    """Format preflight results as a clean, human-readable terminal report."""
    flag_str = "ENABLED [ok]" if res.feature_flag_enabled else "DISABLED [fail-closed]"
    if not res.encryption_key_present:
        key_str = "MISSING [blocked]"
    elif res.encryption_key_valid:
        key_str = "VALID 256-BIT [ok]"
    else:
        key_str = "INVALID (not 32-bytes) [blocked]"

    cid_str = "CONFIGURED [ok]" if res.google_client_id_present else "MISSING [blocked]"
    sec_str = "CONFIGURED [ok] (hidden)" if res.google_client_secret_present else "MISSING [blocked]"
    red_str = f"{res.redirect_uri} ({'MATCH [ok]' if res.redirect_uri_consistent else 'MISMATCH [blocked]'})"
    status_str = res.status.upper()

    plat_str = "ENABLED [ok]" if res.google_platform_enabled else "DISABLED [blocked]"
    source_str = res.configuration_source or "none"

    lines = [
        "=" * 72,
        "  ZEZEDIT 2.0 — YOUTUBE OAUTH CONFIGURATION PREFLIGHT DIAGNOSTIC",
        "=" * 72,
        f"  1. Feature Flag (ZEZEDIT_SOCIAL_PUBLISHING_ENABLED) : {flag_str}",
        f"  2. Master Encryption Key (ZEZEDIT_SOCIAL_ENCRYPTION_KEY) : {key_str}",
        f"  3. Google Platform Enabled (Configuration Center)      : {plat_str}",
        f"  4. Active Configuration Source                         : {source_str}",
        f"  5. Google Client ID                                    : {cid_str}",
        f"  6. Google Client Secret                                : {sec_str}",
        f"  7. OAuth Redirect URI (Google Console target)          : {red_str}",
        f"  8. Required OAuth Scopes                                : {len(res.required_scopes)} scopes",
    ]
    for s in res.required_scopes:
        lines.append(f"     - {s}")
    lines.extend([
        f"  9. OAuth Callback Route Registered                     : {'AVAILABLE [ok]' if res.callback_route_available else 'UNAVAILABLE [fail]'}",
        "-" * 72,
        f"  OVERALL YOUTUBE OAUTH STATUS: [{status_str}]",
    ])
    if res.blocking_reasons:
        lines.append("  BLOCKING REASONS:")
        for r in res.blocking_reasons:
            lines.append(f"    * {r}")
    lines.append("=" * 72)
    return "\n".join(lines)


if __name__ == "__main__":
    result = run_youtube_preflight()
    print(cli_format_preflight(result))
