-- Migration 0042: Phase 7 ZEZ Stylizer Jobs Persistence
-- Additive-only migration; preserves all existing projects, media, exports, and social tables.

CREATE TABLE IF NOT EXISTS stylizer_jobs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    source_asset_id TEXT NOT NULL REFERENCES media_assets(id) ON DELETE CASCADE,
    output_asset_id TEXT,
    output_export_id TEXT,
    provider_id TEXT NOT NULL,
    model_id TEXT NOT NULL,
    model_version TEXT NOT NULL DEFAULT '1.0',
    mode TEXT NOT NULL DEFAULT 'preview',
    style_id TEXT,
    prompt TEXT NOT NULL,
    style_strength REAL NOT NULL DEFAULT 0.65,
    reference_asset_ids_json TEXT NOT NULL DEFAULT '[]',
    config_json TEXT NOT NULL DEFAULT '{}',
    input_metadata_json TEXT NOT NULL DEFAULT '{}',
    processing_plan_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'queued',
    progress_pct REAL NOT NULL DEFAULT 0.0,
    current_stage TEXT NOT NULL DEFAULT 'queued',
    idempotency_key TEXT,
    error_code TEXT,
    error_message TEXT,
    temp_workspace_key TEXT,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    started_at TEXT,
    completed_at TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE(project_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS idx_stylizer_jobs_project_created
    ON stylizer_jobs(project_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_stylizer_jobs_status
    ON stylizer_jobs(status, updated_at DESC);
