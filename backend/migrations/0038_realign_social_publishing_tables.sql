-- Migration 0038: Realign social publishing parent/child jobs and media tokens to canonical Stage 6 schema
-- Existing empty prototype tables are realigned to match repository and coordinator expectations.
-- Preserves all accounts, publications, oauth sessions, credentials, and projects.

DROP TABLE IF EXISTS social_media_delivery_tokens;
DROP TABLE IF EXISTS social_publish_jobs;
DROP TABLE IF EXISTS social_publish_requests;

CREATE TABLE social_publish_requests (
    id TEXT PRIMARY KEY,
    owner_key TEXT NOT NULL DEFAULT 'default',
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    export_id TEXT NOT NULL REFERENCES exports(id) ON DELETE CASCADE,
    idempotency_key TEXT NOT NULL,
    selected_account_ids_json TEXT NOT NULL DEFAULT '[]',
    metadata_versions_json TEXT NOT NULL DEFAULT '{}',
    review_versions_json TEXT NOT NULL DEFAULT '{}',
    privacy_settings_json TEXT NOT NULL DEFAULT '{}',
    confirmed_by_user INTEGER NOT NULL DEFAULT 1,
    confirmed_at TEXT NOT NULL,
    overall_status TEXT NOT NULL DEFAULT 'queued',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT,
    UNIQUE(owner_key, idempotency_key)
);

CREATE INDEX IF NOT EXISTS idx_social_publish_requests_export
    ON social_publish_requests(owner_key, export_id, created_at DESC);

CREATE TABLE social_publish_jobs (
    id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL REFERENCES social_publish_requests(id) ON DELETE CASCADE,
    owner_key TEXT NOT NULL DEFAULT 'default',
    account_id TEXT NOT NULL REFERENCES social_accounts(id) ON DELETE CASCADE,
    platform TEXT NOT NULL,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    export_id TEXT NOT NULL REFERENCES exports(id) ON DELETE CASCADE,
    metadata_snapshot_json TEXT NOT NULL DEFAULT '{}',
    review_snapshot_json TEXT NOT NULL DEFAULT '{}',
    privacy_status TEXT NOT NULL DEFAULT 'public',
    status TEXT NOT NULL DEFAULT 'queued',
    current_stage TEXT NOT NULL DEFAULT 'queued',
    upload_bytes_sent INTEGER NOT NULL DEFAULT 0,
    upload_total_bytes INTEGER NOT NULL DEFAULT 0,
    upload_progress_pct REAL,
    remote_session_id TEXT,
    remote_media_id TEXT,
    remote_publication_id TEXT,
    published_url TEXT,
    retry_count INTEGER NOT NULL DEFAULT 0,
    retry_strategy TEXT,
    error_category TEXT,
    error_code TEXT,
    error_message TEXT,
    worker_claim_token TEXT,
    claimed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT,
    UNIQUE(request_id, account_id)
);

CREATE INDEX IF NOT EXISTS idx_social_publish_jobs_request
    ON social_publish_jobs(request_id, status);
CREATE INDEX IF NOT EXISTS idx_social_publish_jobs_owner_status
    ON social_publish_jobs(owner_key, status, created_at DESC);

CREATE TABLE social_media_delivery_tokens (
    id TEXT PRIMARY KEY,
    token_hash TEXT NOT NULL UNIQUE,
    owner_key TEXT NOT NULL,
    export_id TEXT NOT NULL REFERENCES exports(id) ON DELETE CASCADE,
    job_id TEXT NOT NULL REFERENCES social_publish_jobs(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL,
    revoked_at TEXT,
    max_fetches INTEGER NOT NULL DEFAULT 5,
    fetch_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_social_media_delivery_tokens_job
    ON social_media_delivery_tokens(job_id);
