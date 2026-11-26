-- Migration 0037: Social Platform Application Credentials & Configuration Management
-- Stores encrypted OAuth application developer credentials (Client ID, Client Secret)
-- configured via the website Configuration Center.
-- Credentials are encrypted with AES-256-GCM using ZEZEDIT_SOCIAL_ENCRYPTION_KEY with AAD.

CREATE TABLE IF NOT EXISTS social_platform_app_credentials (
    id TEXT PRIMARY KEY,
    owner_key TEXT NOT NULL DEFAULT 'default',
    platform TEXT NOT NULL,
    client_id TEXT NOT NULL,
    client_secret_enc TEXT NOT NULL,
    is_enabled INTEGER NOT NULL DEFAULT 1,
    config_source TEXT NOT NULL DEFAULT 'database',
    last_validated_at TEXT,
    validation_status TEXT NOT NULL DEFAULT 'not_validated',
    validation_error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(owner_key, platform)
);

CREATE INDEX IF NOT EXISTS idx_social_platform_app_credentials_owner_platform
    ON social_platform_app_credentials(owner_key, platform);
