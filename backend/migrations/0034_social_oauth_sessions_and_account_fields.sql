-- Migration 0034: Social OAuth Sessions & Account Identity/Permission Metadata
-- Additive migration supporting guided OAuth connection flows, PKCE, multi-channel/Page selection,
-- duplicate prevention, and ownership isolation.

CREATE TABLE IF NOT EXISTS social_oauth_sessions (
    id TEXT PRIMARY KEY,
    owner_key TEXT NOT NULL DEFAULT 'default',
    platform TEXT NOT NULL,
    state TEXT NOT NULL UNIQUE,
    code_verifier_enc TEXT NOT NULL,
    redirect_uri TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'awaiting_authorization',
    discovered_accounts_enc TEXT,
    connected_account_ids_json TEXT DEFAULT '[]',
    error_code TEXT,
    error_message TEXT,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_social_oauth_sessions_state ON social_oauth_sessions(state);
CREATE INDEX IF NOT EXISTS idx_social_oauth_sessions_owner ON social_oauth_sessions(owner_key);

ALTER TABLE social_accounts ADD COLUMN owner_key TEXT NOT NULL DEFAULT 'default';
ALTER TABLE social_accounts ADD COLUMN user_label TEXT;
ALTER TABLE social_accounts ADD COLUMN account_type TEXT;
ALTER TABLE social_accounts ADD COLUMN scopes_json TEXT DEFAULT '[]';
ALTER TABLE social_accounts ADD COLUMN authorized_at TEXT;
ALTER TABLE social_accounts ADD COLUMN last_validated_at TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS idx_social_accounts_unique_identity
    ON social_accounts(owner_key, platform, account_id)
    WHERE account_id IS NOT NULL;
