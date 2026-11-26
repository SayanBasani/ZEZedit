"""Configuration and key-loading boundary for the isolated Social Publishing subsystem."""

import base64
import binascii
from dataclasses import dataclass
from typing import List, Optional

from app.core.config import Settings
from app.core.errors import AppError, ValidationError


class SocialSubsystemDisabledError(AppError):
    """Raised when social publishing operations are attempted while the feature flag is disabled."""

    def __init__(
        self,
        message: str = "Social publishing subsystem is disabled (ZEZEDIT_SOCIAL_PUBLISHING_ENABLED=false).",
    ) -> None:
        super().__init__(code="SOCIAL_PUBLISHING_DISABLED", message=message, status_code=404)


class SocialEncryptionConfigError(AppError):
    """Raised when social credential encryption is attempted without a valid 256-bit key."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code=code, message=message, status_code=503)


class SocialOAuthConfigError(AppError):
    """Raised when application-level OAuth client credentials are not configured."""

    def __init__(self, platform: str, missing_fields: List[str]) -> None:
        super().__init__(
            code="SOCIAL_OAUTH_CONFIGURATION_MISSING",
            message=(
                f"Application OAuth credentials for '{platform}' are incomplete. "
                f"Missing: {', '.join(missing_fields)}. Configure them once in environment settings."
            ),
            status_code=503,
            details={"platform": platform, "missing_fields": missing_fields},
        )


def is_social_publishing_enabled(settings: Optional[Settings]) -> bool:
    """Return True only when ZEZEDIT_SOCIAL_PUBLISHING_ENABLED is explicitly enabled."""
    if settings is None:
        return False
    return bool(getattr(settings, "social_publishing_enabled", False))


def parse_master_key_256(raw_key: str) -> bytes:
    """Parse and validate a 256-bit (32-byte) encryption key from ZEZEDIT_SOCIAL_ENCRYPTION_KEY."""
    cleaned = (raw_key or "").strip()
    if not cleaned:
        raise SocialEncryptionConfigError(
            code="SOCIAL_ENCRYPTION_KEY_MISSING",
            message=(
                "ZEZEDIT_SOCIAL_ENCRYPTION_KEY is not configured. "
                "Set a 256-bit (32-byte) base64 or 64-char hex key before storing or using social credentials."
            ),
        )

    if len(cleaned) == 64:
        try:
            key_bytes = bytes.fromhex(cleaned)
            if len(key_bytes) == 32:
                return key_bytes
        except ValueError:
            pass

    padded = cleaned + ("=" * ((4 - len(cleaned) % 4) % 4))
    for decoder in (base64.urlsafe_b64decode, base64.b64decode):
        try:
            key_bytes = decoder(padded.encode("ascii"))
            if len(key_bytes) == 32:
                return key_bytes
        except (binascii.Error, ValueError):
            continue

    raise SocialEncryptionConfigError(
        code="SOCIAL_ENCRYPTION_KEY_INVALID",
        message=(
            "ZEZEDIT_SOCIAL_ENCRYPTION_KEY must decode to exactly 32 bytes (256 bits) "
            "as base64/urlsafe-base64 or 64-character hex."
        ),
    )


@dataclass(frozen=True)
class PlatformOAuthCredentials:
    """Validated application-level OAuth credentials for a single platform (never serialized to API)."""

    platform: str
    client_id: str
    client_secret: str
    redirect_uri: str
    auth_mode: str  # "google" | "instagram_login" | "facebook_business"


@dataclass(frozen=True)
class SocialSubsystemConfig:
    """Isolated runtime configuration view for the social publishing subsystem."""

    enabled: bool
    raw_encryption_key: str
    public_base_url: str = "http://127.0.0.1:8000"
    frontend_base_url: str = "http://127.0.0.1:5173"
    google_client_id: str = ""
    google_client_secret: str = ""
    meta_app_id: str = ""
    meta_app_secret: str = ""
    instagram_app_id: str = ""
    instagram_app_secret: str = ""

    @classmethod
    def from_settings(cls, settings: Settings) -> "SocialSubsystemConfig":
        return cls(
            enabled=is_social_publishing_enabled(settings),
            raw_encryption_key=(getattr(settings, "social_encryption_key", "") or "").strip(),
            public_base_url=(getattr(settings, "social_public_base_url", "") or "http://127.0.0.1:8000").strip().rstrip("/"),
            frontend_base_url=(getattr(settings, "social_frontend_base_url", "") or "http://127.0.0.1:5173").strip().rstrip("/"),
            google_client_id=(getattr(settings, "social_google_client_id", "") or "").strip(),
            google_client_secret=(getattr(settings, "social_google_client_secret", "") or "").strip(),
            meta_app_id=(getattr(settings, "social_meta_app_id", "") or "").strip(),
            meta_app_secret=(getattr(settings, "social_meta_app_secret", "") or "").strip(),
            instagram_app_id=(getattr(settings, "social_instagram_app_id", "") or "").strip(),
            instagram_app_secret=(getattr(settings, "social_instagram_app_secret", "") or "").strip(),
        )

    def get_master_key_bytes(self) -> bytes:
        """Validate and return the 256-bit encryption key, failing closed if absent."""
        return parse_master_key_256(self.raw_encryption_key)

    def is_encryption_ready(self) -> bool:
        try:
            self.get_master_key_bytes()
            return True
        except SocialEncryptionConfigError:
            return False

    def get_redirect_uri(self, platform: str) -> str:
        return f"{self.public_base_url}/api/v1/social/oauth/callback/{platform}"

    def validate_redirect_uri(self, platform: str, redirect_uri: Optional[str]) -> str:
        expected = self.get_redirect_uri(platform)
        if redirect_uri is not None and redirect_uri.strip() != expected:
            raise ValidationError(
                f"Redirect URI mismatch for '{platform}'. Expected configured callback URL '{expected}'."
            )
        return expected

    def get_platform_missing_fields(self, platform: str) -> List[str]:
        missing: List[str] = []
        if not self.is_encryption_ready():
            missing.append("ZEZEDIT_SOCIAL_ENCRYPTION_KEY")

        if platform == "youtube":
            if not self.google_client_id:
                missing.append("ZEZEDIT_SOCIAL_GOOGLE_CLIENT_ID")
            if not self.google_client_secret:
                missing.append("ZEZEDIT_SOCIAL_GOOGLE_CLIENT_SECRET")
        elif platform == "instagram":
            has_ig = bool(self.instagram_app_id and self.instagram_app_secret)
            has_meta = bool(self.meta_app_id and self.meta_app_secret)
            if not has_ig and not has_meta:
                if not self.instagram_app_id and not self.meta_app_id:
                    missing.append("ZEZEDIT_SOCIAL_INSTAGRAM_APP_ID or ZEZEDIT_SOCIAL_META_APP_ID")
                if not self.instagram_app_secret and not self.meta_app_secret:
                    missing.append("ZEZEDIT_SOCIAL_INSTAGRAM_APP_SECRET or ZEZEDIT_SOCIAL_META_APP_SECRET")
        elif platform == "facebook":
            if not self.meta_app_id:
                missing.append("ZEZEDIT_SOCIAL_META_APP_ID")
            if not self.meta_app_secret:
                missing.append("ZEZEDIT_SOCIAL_META_APP_SECRET")
        else:
            raise ValidationError(f"Unsupported platform '{platform}'.")
        return missing

    def require_platform_oauth(self, platform: str, redirect_uri: Optional[str] = None) -> PlatformOAuthCredentials:
        """Validate encryption key, OAuth client credentials, and redirect URI before starting OAuth."""
        self.get_master_key_bytes()
        validated_redirect = self.validate_redirect_uri(platform, redirect_uri)
        missing = self.get_platform_missing_fields(platform)
        if missing:
            raise SocialOAuthConfigError(platform=platform, missing_fields=missing)

        if platform == "youtube":
            return PlatformOAuthCredentials(
                platform="youtube",
                client_id=self.google_client_id,
                client_secret=self.google_client_secret,
                redirect_uri=validated_redirect,
                auth_mode="google",
            )
        if platform == "instagram":
            if self.instagram_app_id and self.instagram_app_secret:
                return PlatformOAuthCredentials(
                    platform="instagram",
                    client_id=self.instagram_app_id,
                    client_secret=self.instagram_app_secret,
                    redirect_uri=validated_redirect,
                    auth_mode="instagram_login",
                )
            return PlatformOAuthCredentials(
                platform="instagram",
                client_id=self.meta_app_id,
                client_secret=self.meta_app_secret,
                redirect_uri=validated_redirect,
                auth_mode="facebook_business",
            )
        return PlatformOAuthCredentials(
            platform="facebook",
            client_id=self.meta_app_id,
            client_secret=self.meta_app_secret,
            redirect_uri=validated_redirect,
            auth_mode="facebook_business",
        )
