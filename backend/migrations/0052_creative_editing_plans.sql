-- Migration 0052: Creative Editing Plans linking Projects, Media, Cached Analysis, Styles & Editable Timelines
-- Additive-only migration; preserves all existing tables and historical migrations.

CREATE TABLE IF NOT EXISTS creative_editing_plans (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    media_asset_id TEXT NOT NULL REFERENCES media_assets(id) ON DELETE CASCADE,
    analysis_run_id TEXT REFERENCES analysis_runs(id) ON DELETE SET NULL,
    candidate_id TEXT,
    timeline_id TEXT REFERENCES timelines(id) ON DELETE SET NULL,
    title TEXT NOT NULL DEFAULT 'Creative Edit',
    primary_style_id TEXT NOT NULL,
    modifier_ids_json TEXT NOT NULL DEFAULT '[]',
    creative_config_json TEXT NOT NULL DEFAULT '{}',
    music_media_id TEXT REFERENCES media_assets(id) ON DELETE SET NULL,
    music_start_time REAL,
    music_end_time REAL,
    plan_json TEXT NOT NULL DEFAULT '{}',
    total_duration_seconds REAL NOT NULL DEFAULT 0.0,
    status TEXT NOT NULL DEFAULT 'draft',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_creative_plans_project
    ON creative_editing_plans(project_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_creative_plans_media_style
    ON creative_editing_plans(media_asset_id, primary_style_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_creative_plans_timeline
    ON creative_editing_plans(timeline_id);
