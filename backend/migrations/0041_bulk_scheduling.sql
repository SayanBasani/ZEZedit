-- Migration 0041: Phase 5 Bulk Publishing Batches & Persistent Scheduled Publications (BP-01 to BP-10)
-- Additive-only migration; preserves all existing social accounts, publish requests, jobs, and publications.

CREATE TABLE IF NOT EXISTS publication_batches (
    id TEXT PRIMARY KEY,
    owner_key TEXT NOT NULL DEFAULT 'default',
    name TEXT NOT NULL DEFAULT '',
    idempotency_key TEXT NOT NULL,
    schedule_mode TEXT NOT NULL DEFAULT 'immediate',
    interval_minutes INTEGER,
    timezone TEXT NOT NULL DEFAULT 'UTC',
    start_at_utc TEXT,
    status TEXT NOT NULL DEFAULT 'queued',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(owner_key, idempotency_key)
);

CREATE INDEX IF NOT EXISTS idx_publication_batches_owner_created
    ON publication_batches(owner_key, created_at DESC);

CREATE TABLE IF NOT EXISTS scheduled_publications (
    id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL REFERENCES publication_batches(id) ON DELETE CASCADE,
    owner_key TEXT NOT NULL DEFAULT 'default',
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    export_id TEXT NOT NULL REFERENCES exports(id) ON DELETE CASCADE,
    account_id TEXT NOT NULL REFERENCES social_accounts(id) ON DELETE CASCADE,
    platform TEXT NOT NULL,
    order_index INTEGER NOT NULL DEFAULT 0,
    schedule_mode TEXT NOT NULL DEFAULT 'immediate',
    scheduled_at_utc TEXT NOT NULL,
    timezone TEXT NOT NULL DEFAULT 'UTC',
    privacy_status TEXT NOT NULL DEFAULT 'private',
    metadata_snapshot_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'scheduled',
    attempt_count INTEGER NOT NULL DEFAULT 0,
    publish_request_id TEXT,
    publish_job_id TEXT,
    remote_media_id TEXT,
    published_url TEXT,
    last_error_code TEXT,
    last_error_message TEXT,
    worker_claim_token TEXT,
    claimed_at TEXT,
    started_at TEXT,
    completed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_scheduled_publications_due
    ON scheduled_publications(owner_key, status, scheduled_at_utc ASC);

CREATE INDEX IF NOT EXISTS idx_scheduled_publications_batch_order
    ON scheduled_publications(batch_id, order_index ASC);
