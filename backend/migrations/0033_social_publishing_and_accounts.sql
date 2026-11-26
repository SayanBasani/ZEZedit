-- Migration 0033: Social Publishing and Account Management
-- Supports official API publishing (YouTube, Instagram, Facebook) and manual fallback publication tracking.

CREATE TABLE IF NOT EXISTS social_accounts (
    id TEXT PRIMARY KEY,
    platform TEXT NOT NULL,
    account_name TEXT NOT NULL,
    account_id TEXT,
    access_token_enc TEXT NOT NULL,
    refresh_token_enc TEXT,
    token_expires_at TEXT,
    metadata_json TEXT DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_social_accounts_platform ON social_accounts(platform);

CREATE TABLE IF NOT EXISTS social_publications (
    id TEXT PRIMARY KEY,
    export_id TEXT NOT NULL REFERENCES exports(id) ON DELETE CASCADE,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    platform TEXT NOT NULL,
    external_post_id TEXT,
    post_url TEXT,
    title TEXT,
    caption TEXT,
    status TEXT NOT NULL DEFAULT 'published',
    error_message TEXT,
    published_at TEXT NOT NULL,
    metadata_json TEXT DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_social_publications_export_id ON social_publications(export_id);
CREATE INDEX IF NOT EXISTS idx_social_publications_project_id ON social_publications(project_id);
