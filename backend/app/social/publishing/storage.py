"""Secure local video file resolution and scoped temporary HTTPS media delivery."""

import hashlib
import hmac
import ipaddress
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator, Optional
from urllib.parse import urlparse

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError, ValidationError
from app.db.connection import sqlite_session
from app.social.config import SocialSubsystemConfig


def resolve_safe_export_file(
    *,
    storage_root: Path,
    output_path: Optional[str],
) -> Path:
    """Validate canonical export path inside storage_root, rejecting traversal and symlinks."""
    if not output_path or not str(output_path).strip():
        raise ValidationError("Export has no output file path.")

    root_resolved = storage_root.resolve()
    raw = Path(output_path)
    candidate = raw if raw.is_absolute() else (root_resolved / raw)

    # Reject symlinks anywhere along the path if it exists
    if candidate.is_symlink():
        raise ValidationError("Symlink export paths are not permitted for security reasons.")

    resolved = candidate.resolve()
    if not resolved.is_relative_to(root_resolved):
        raise ValidationError("Export file path escapes the configured storage root.")

    if not resolved.exists() or not resolved.is_file():
        raise NotFoundError("Rendered video file does not exist on disk.")

    if not os.access(resolved, os.R_OK):
        raise ValidationError("Rendered video file is not readable.")

    return resolved


def stream_file_chunks(file_path: Path, chunk_size: int = 1024 * 1024) -> Iterator[bytes]:
    """Stream video file from disk in bounded chunks (default 1 MB) without loading into RAM."""
    with open(file_path, "rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            yield chunk


def is_public_https_base_url(base_url: str) -> bool:
    """Return True only when base_url is a non-localhost, non-private HTTPS URL reachable by external platforms."""
    parsed = urlparse((base_url or "").strip())
    if parsed.scheme.lower() != "https":
        return False
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        return False
    if host in ("localhost", "0.0.0.0") or host.endswith((".localhost", ".local", ".internal", ".localdomain")):
        return False
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return False
    except ValueError:
        # Hostname (not an IP literal); require at least one dot for a public domain
        if "." not in host:
            return False
    return True


class ScopedMediaDeliveryManager:
    """Issues, validates, and revokes short-lived single-export/single-job media delivery tokens."""

    def __init__(self, settings: Settings, config: SocialSubsystemConfig, db_path: Path) -> None:
        self.settings = settings
        self.config = config
        self.db_path = db_path

    def _hash_token(self, raw_token: str) -> str:
        key = self.config.get_master_key_bytes()
        return hmac.new(key, raw_token.encode("utf-8"), hashlib.sha256).hexdigest()

    def issue_media_url(
        self,
        *,
        owner_key: str,
        export_id: str,
        job_id: str,
        ttl_seconds: int = 1800,
    ) -> tuple[str, str]:
        """Create a signed HTTPS media URL for Meta/Instagram fetch, returning (token_id, url)."""
        base = self.settings.social_public_base_url.rstrip("/")
        if not is_public_https_base_url(base):
            raise AppError(
                code="MISSING_PUBLIC_HTTPS_MEDIA_DELIVERY",
                message=(
                    "Instagram Reels API requires a publicly reachable HTTPS media URL. "
                    "Configure ZEZEDIT_SOCIAL_PUBLIC_BASE_URL to an HTTPS endpoint or use Manual Upload Fallback."
                ),
                status_code=503,
            )

        raw_token = secrets.token_urlsafe(32)
        token_hash = self._hash_token(raw_token)
        token_id = f"mdt_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)
        expires_at = (now + timedelta(seconds=ttl_seconds)).isoformat()

        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO social_media_delivery_tokens (
                    id, token_hash, owner_key, export_id, job_id,
                    expires_at, max_fetches, fetch_count, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 5, 0, ?)
                """,
                (token_id, token_hash, owner_key, export_id, job_id, expires_at, now.isoformat()),
            )
        return token_id, f"{base}/api/v1/social/media-delivery/{raw_token}"

    def validate_and_consume(self, raw_token: str) -> Path:
        """Validate token signature/expiry/revocation and return safe canonical video path."""
        if not raw_token or len(raw_token) < 16:
            raise AppError(code="INVALID_MEDIA_TOKEN", message="Invalid media delivery token.", status_code=403)
        token_hash = self._hash_token(raw_token)
        now = datetime.now(timezone.utc)

        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT t.*, e.output_path
                FROM social_media_delivery_tokens t
                JOIN exports e ON e.id = t.export_id
                WHERE t.token_hash = ?
                """,
                (token_hash,),
            ).fetchone()
            if not row:
                raise AppError(code="INVALID_MEDIA_TOKEN", message="Media delivery token not found.", status_code=403)
            if row["revoked_at"]:
                raise AppError(code="REVOKED_MEDIA_TOKEN", message="Media delivery token has been revoked.", status_code=403)
            exp = datetime.fromisoformat(row["expires_at"])
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if now > exp:
                raise AppError(code="EXPIRED_MEDIA_TOKEN", message="Media delivery token has expired.", status_code=410)
            if row["fetch_count"] >= row["max_fetches"]:
                raise AppError(code="MEDIA_TOKEN_LIMIT_EXCEEDED", message="Media delivery fetch limit exceeded.", status_code=403)

            cur = conn.execute(
                """
                UPDATE social_media_delivery_tokens
                SET fetch_count = fetch_count + 1
                WHERE id = ? AND revoked_at IS NULL AND fetch_count < max_fetches
                """,
                (row["id"],),
            )
            if cur.rowcount != 1:
                raise AppError(
                    code="MEDIA_TOKEN_LIMIT_EXCEEDED",
                    message="Media delivery fetch limit exceeded or token revoked.",
                    status_code=403,
                )
            output_path = row["output_path"]

        return resolve_safe_export_file(
            storage_root=self.settings.storage_root,
            output_path=output_path,
        )

    def revoke_for_job(self, job_id: str) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with sqlite_session(self.db_path) as conn:
            conn.execute(
                "UPDATE social_media_delivery_tokens SET revoked_at = ? WHERE job_id = ? AND revoked_at IS NULL",
                (now_iso, job_id),
            )
