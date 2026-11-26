# ZEZEdit 2.0 — Social Credential Security Specification

This document describes the authenticated encryption design, external key management, legacy credential handling, and operational key-rotation / recovery procedures for the isolated Social Publishing subsystem (`backend/app/social/crypto.py` & `backend/app/social/config.py`).

---

## 1. Encryption Design (`enc_v2:`)

All newly stored OAuth access tokens and refresh tokens in `social_accounts` use **AES-256-GCM** via the reviewed Python `cryptography` library (`cryptography.hazmat.primitives.ciphers.aead.AESGCM`).

- **Algorithm:** AES-256-GCM (AEAD — Authenticated Encryption with Associated Data).
- **Key Size:** 256 bits (32 bytes).
- **Nonce:** Fresh cryptographically random 96-bit (`12` bytes via `os.urandom(12)`) generated for every single encryption operation.
- **Associated Authenticated Data (AAD):** `zezedit-social-v2|{account_id}|{platform}` (UTF-8), cryptographically binding each ciphertext to its specific `social_accounts.id` row and platform to prevent cross-account or cross-platform ciphertext substitution.
- **Storage Format:**
  `enc_v2:<urlsafe_base64(nonce_12_bytes || ciphertext || gcm_tag_16_bytes)>`

### Strict Fail-Closed Guarantees
- **No Hardcoded Secret:** If `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` is empty or invalid, `SocialSubsystemConfig.get_master_key_bytes()` fails closed with `SOCIAL_ENCRYPTION_KEY_MISSING` / `SOCIAL_ENCRYPTION_KEY_INVALID` (`HTTP 503`).
- **No Plaintext Pass-Through:** `SocialCredentialCipher.decrypt()` strictly rejects plaintext values, empty strings, truncated payloads, modified GCM tags, and mismatched AAD.
- **Zero Secret Leakage:** Access tokens, refresh tokens, OAuth authorization codes, and `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` are never returned in API responses, never exposed in `/api/v1/health`, and never written to application logs.

---

## 2. External Key Configuration

Configure `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` in the environment or `.env` file (outside SQLite):

```powershell
# Example: generate a 256-bit URL-safe base64 key in Python
python -c "import os, base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
```

Accepted formats:
- 32-byte URL-safe or standard base64 string (43–44 characters).
- 64-character hexadecimal string (32 bytes).

---

## 3. Legacy Credential Handling (`enc_v1:` & Unrecognized Formats)

Stage 0 identified that `enc_v1:` relied on a hardcoded fallback key and a custom HMAC-SHA256 XOR stream cipher.
- `SocialCredentialCipher.decrypt()` refuses to decrypt `enc_v1:` tokens (`LegacyCredentialError`).
- `SocialService` inspects stored token prefixes without erasing rows:
  - Accounts holding `enc_v1:` or unrecognized/plaintext values are flagged with `requires_reconnection = True` and `connection_status = "requires_reconnection"`.
  - Non-sensitive account metadata (`id`, `platform`, `account_name`, `account_id`, `created_at`) is preserved so the user can see which accounts need reconnection.
  - These accounts are **never** treated as connected and **cannot** be used for publishing until explicitly reconnected under AES-256-GCM.

---

## 4. Key Backup, Rotation & Recovery Limitations

1. **Backup:** Back up `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` in a secure password manager or OS secret store independently of `storage/db/zezedit.db`. Loss of the key makes stored `enc_v2:` tokens permanently unrecoverable.
2. **Rotation:** If `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` is rotated without re-encrypting existing rows, existing `enc_v2:` accounts will fail GCM tag verification and transition to `connection_status = "requires_reconnection"`. Users must reconnect those accounts (or re-encrypt tokens offline using the old key → new key before switching).
3. **Revocation & Deletion:** Disconnecting an account (`DELETE /api/v1/social/accounts/{account_id}`) deletes the `social_accounts` row while preserving non-sensitive audit history in `social_publications`.
