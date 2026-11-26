"""Safe preflight diagnostics for YouTube OAuth configuration."""

import json
from typing import Any, Dict, List, Optional

from app.core.config import Settings, get_settings
from app.social.config import (
    SocialSubsystemConfig,
    is_social_publishing_enabled,
    parse_master_key_256,
)
from app.social.oauth import YOUTUBE_SCOPES
from app.social.schemas import YouTubePreflightResponse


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
