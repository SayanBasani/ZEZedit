-- Migration 0043: Phase 8 ZEZ Voice Studio Persistence
-- Additive-only migration; preserves all existing projects, media, exports, social, and stylizer tables.

CREATE TABLE IF NOT EXISTS voice_profiles (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    speaker_label TEXT NOT NULL DEFAULT 'speaker_0',
    owner_authorized INTEGER NOT NULL DEFAULT 0,
    authorization_note TEXT NOT NULL DEFAULT '',
    reference_asset_id TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS voice_studio_jobs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    source_asset_id TEXT NOT NULL REFERENCES media_assets(id) ON DELETE CASCADE,
    output_asset_id TEXT,
    output_export_id TEXT,
    provider_id TEXT NOT NULL,
    model_id TEXT NOT NULL,
    model_version TEXT NOT NULL DEFAULT '1.0',
    mode TEXT NOT NULL DEFAULT 'preview',
    voice_profile_id TEXT,
    selected_speaker_label TEXT NOT NULL DEFAULT 'speaker_0',
    authorization_confirmed INTEGER NOT NULL DEFAULT 0,
    authorization_statement TEXT NOT NULL DEFAULT '',
    audio_metadata_json TEXT NOT NULL DEFAULT '{}',
    processing_plan_json TEXT NOT NULL DEFAULT '{}',
    mix_config_json TEXT NOT NULL DEFAULT '{}',
    validation_report_json TEXT NOT NULL DEFAULT '{}',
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

CREATE INDEX IF NOT EXISTS idx_voice_studio_jobs_project_created
    ON voice_studio_jobs(project_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_voice_studio_jobs_status
    ON voice_studio_jobs(status, updated_at DESC);
