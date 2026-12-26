-- Migration 0054: Saved Creative Style Presets (ZE-8.1 Custom Prompt & Reusable Recipes)
-- Additive-only migration; preserves all existing tables and historical migrations.

CREATE TABLE IF NOT EXISTS creative_style_presets (
    id TEXT PRIMARY KEY,
    project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    primary_style_id TEXT NOT NULL,
    modifier_ids_json TEXT NOT NULL DEFAULT '[]',
    prompt_text TEXT,
    config_json TEXT NOT NULL DEFAULT '{}',
    is_favorite INTEGER NOT NULL DEFAULT 0,
    use_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_creative_presets_project
    ON creative_style_presets(project_id, is_favorite DESC, updated_at DESC);

CREATE INDEX IF NOT EXISTS idx_creative_presets_style
    ON creative_style_presets(primary_style_id, updated_at DESC);
