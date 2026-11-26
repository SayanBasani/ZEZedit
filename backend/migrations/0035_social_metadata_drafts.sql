-- Migration 0035: Social Metadata Drafts
-- Isolated persistence for AI-generated and user-edited platform metadata drafts.
-- Deleting a draft never deletes the project, source media, or export record.

CREATE TABLE IF NOT EXISTS social_metadata_drafts (
    id TEXT PRIMARY KEY,
    owner_key TEXT NOT NULL DEFAULT 'default',
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    export_id TEXT NOT NULL REFERENCES exports(id) ON DELETE CASCADE,
    platform TEXT NOT NULL,
    recommended_json TEXT NOT NULL,
    alternatives_json TEXT NOT NULL DEFAULT '[]',
    current_json TEXT NOT NULL,
    active_variant_id TEXT NOT NULL DEFAULT 'recommended',
    is_user_edited INTEGER NOT NULL DEFAULT 0,
    provider_name TEXT,
    model_name TEXT,
    generation_mode TEXT NOT NULL DEFAULT 'deterministic_fallback',
    evidence_json TEXT NOT NULL DEFAULT '{}',
    validation_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(owner_key, export_id, platform)
);

CREATE INDEX IF NOT EXISTS idx_social_metadata_drafts_export
    ON social_metadata_drafts(owner_key, export_id);
