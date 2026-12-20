-- Migration 0044: Phase 9 Production Pipeline Orchestration & Canonical Asset Lineage
-- Additive-only migration; preserves all existing projects, media, exports, social, stylizer, and voice_studio tables.

CREATE TABLE IF NOT EXISTS production_pipelines (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    source_asset_id TEXT NOT NULL REFERENCES media_assets(id) ON DELETE CASCADE,
    pipeline_order TEXT NOT NULL,
    include_stylizer INTEGER NOT NULL DEFAULT 0,
    include_voice_studio INTEGER NOT NULL DEFAULT 0,
    stylizer_job_id TEXT,
    voice_job_id TEXT,
    stylizer_output_asset_id TEXT,
    voice_output_asset_id TEXT,
    final_asset_id TEXT,
    final_export_id TEXT,
    stylizer_config_json TEXT NOT NULL DEFAULT '{}',
    voice_config_json TEXT NOT NULL DEFAULT '{}',
    processing_plan_json TEXT NOT NULL DEFAULT '{}',
    av_sync_report_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'queued',
    current_stage TEXT NOT NULL DEFAULT 'queued',
    progress_pct REAL NOT NULL DEFAULT 0.0,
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

CREATE INDEX IF NOT EXISTS idx_production_pipelines_project_created
    ON production_pipelines(project_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_production_pipelines_status
    ON production_pipelines(status, updated_at DESC);

CREATE TABLE IF NOT EXISTS asset_lineage (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    source_asset_id TEXT NOT NULL REFERENCES media_assets(id) ON DELETE CASCADE,
    parent_asset_id TEXT,
    derived_asset_id TEXT NOT NULL,
    derived_export_id TEXT,
    pipeline_id TEXT,
    stylizer_job_id TEXT,
    voice_job_id TEXT,
    role TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_asset_lineage_source
    ON asset_lineage(source_asset_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_asset_lineage_derived
    ON asset_lineage(derived_asset_id);

CREATE INDEX IF NOT EXISTS idx_asset_lineage_pipeline
    ON asset_lineage(pipeline_id);
