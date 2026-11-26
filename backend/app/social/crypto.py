"""Authenticated AES-256-GCM credential encryption isolated to the Social Publishing subsystem.

Security properties:
- Uses reviewed `cryptography.hazmat.primitives.ciphers.aead.AESGCM` (AES-256-GCM).
- Uses a fresh cryptographically secure 96-bit nonce (`os.urandom(12)`) per encryption.
- Binds `account_id` and `platform` as Associated Authenticated Data (AAD) to prevent ciphertext swapping.
- Fails closed when `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` is missing or invalid.
- Rejects plaintext values and deprecated `enc_v1:` legacy tokens without silent pass-through.
- Never logs keys, nonces, or plaintext credentials.
"""

import base64
import binascii
import os
from typing import Optional

from app.core.errors import AppError
from app.social.config import SocialSubsystemConfig

ENC_V2_PREFIX = "enc_v2:"
ENC_V1_PREFIX = "enc_v1:"
NONCE_BYTES = 12  # 96-bit NIST recommended nonce for AES-GCM


class LegacyCredentialError(AppError):
    """Raised when an account holds a legacy `enc_v1:` token that requires explicit reconnection."""

    def __init__(self, message: str = "Legacy enc_v1 credentials cannot be safely migrated and require reconnection.") -> None:
        super().__init__(code="SOCIAL_LEGACY_CREDENTIAL_RECONNECT_REQUIRED", message=message, status_code=409)


class InvalidCredentialFormatError(AppError):
    """Raised when stored credential data is plaintext or malformed."""

    def __init__(self, message: str = "Credential format is invalid or unencrypted; reconnection required.") -> None:
        super().__init__(code="SOCIAL_INVALID_CREDENTIAL_FORMAT", message=message, status_code=400)


class CredentialDecryptionError(AppError):
    """Raised when AES-256-GCM authentication or decryption fails."""

    def __init__(self, message: str = "Credential authentication failed; key mismatch or tampered ciphertext.") -> None:
        super().__init__(code="SOCIAL_CREDENTIAL_DECRYPTION_FAILED", message=message, status_code=401)


def _build_aad(account_id: str, platform: str) -> bytes:
    """Construct canonical Associated Authenticated Data binding ciphertext to account and platform."""
    if not account_id or not platform:
        raise ValueError("account_id and platform are required for AAD binding.")
    return f"zezedit-social-v2|{account_id.strip()}|{platform.strip().lower()}".encode("utf-8")


class SocialCredentialCipher:
    """AES-256-GCM credential cipher scoped strictly to the social subsystem."""

    def __init__(self, config: SocialSubsystemConfig) -> None:
        self._config = config

    def encrypt(
        self,
        plaintext: str,
        *,
        account_id: str,
        platform: str,
        key_bytes: Optional[bytes] = None,
    ) -> str:
        """Encrypt a non-empty secret token with AES-256-GCM and AAD binding."""
        if not plaintext:
            raise InvalidCredentialFormatError("Cannot encrypt an empty credential.")

        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        master_key = key_bytes if key_bytes is not None else self._config.get_master_key_bytes()
        nonce = os.urandom(NONCE_BYTES)
        aad = _build_aad(account_id, platform)

        aesgcm = AESGCM(master_key)
        ct_and_tag = aesgcm.encrypt(nonce, plaintext.encode("utf-8"), aad)
        encoded = base64.urlsafe_b64encode(nonce + ct_and_tag).decode("ascii")
        return f"{ENC_V2_PREFIX}{encoded}"

    def decrypt(
        self,
        stored_value: str,
        *,
        account_id: str,
        platform: str,
        key_bytes: Optional[bytes] = None,
    ) -> str:
        """Decrypt an `enc_v2:` AES-256-GCM credential, rejecting legacy `enc_v1:` and plaintext."""
        if not stored_value:
            raise InvalidCredentialFormatError("Stored credential is empty.")

        if stored_value.startswith(ENC_V1_PREFIX):
            raise LegacyCredentialError()

        if not stored_value.startswith(ENC_V2_PREFIX):
            raise InvalidCredentialFormatError(
                "Stored credential does not use enc_v2 format; plaintext tokens are rejected."
            )

        from cryptography.exceptions import InvalidTag
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        master_key = key_bytes if key_bytes is not None else self._config.get_master_key_bytes()
        raw_b64 = stored_value[len(ENC_V2_PREFIX):]
        try:
            payload = base64.urlsafe_b64decode(raw_b64.encode("ascii"))
        except (binascii.Error, ValueError) as exc:
            raise InvalidCredentialFormatError(f"Malformed base64 credential payload: {exc}") from exc

        # Minimum AES-GCM payload: 12-byte nonce + 16-byte tag + >=1 byte ciphertext
        if len(payload) < NONCE_BYTES + 16 + 1:
            raise InvalidCredentialFormatError("Encrypted credential payload is truncated.")

        nonce = payload[:NONCE_BYTES]
        ct_and_tag = payload[NONCE_BYTES:]
        aad = _build_aad(account_id, platform)

        aesgcm = AESGCM(master_key)
        try:
            plaintext_bytes = aesgcm.decrypt(nonce, ct_and_tag, aad)
            return plaintext_bytes.decode("utf-8")
        except (InvalidTag, UnicodeDecodeError) as exc:
            raise CredentialDecryptionError() from exc

    @staticmethod
    def inspect_format(stored_value: Optional[str]) -> str:
        """Inspect stored credential prefix without attempting decryption."""
        if not stored_value:
            return "empty"
        if stored_value.startswith(ENC_V2_PREFIX):
            return "enc_v2"
        if stored_value.startswith(ENC_V1_PREFIX):
            return "enc_v1"
        return "unrecognized"
