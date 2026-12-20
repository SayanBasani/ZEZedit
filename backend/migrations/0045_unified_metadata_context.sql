-- Migration 0045: Phase 10 Unified Shared Metadata Context
-- Additive-only migration; preserves all existing tables and social_metadata_drafts.

CREATE TABLE IF NOT EXISTS shared_metadata_contexts (
    id TEXT PRIMARY KEY,
    owner_key TEXT NOT NULL DEFAULT 'default',
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    export_id TEXT NOT NULL,
    shared_json TEXT NOT NULL DEFAULT '{}',
    lineage_info_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(owner_key, export_id)
);

CREATE INDEX IF NOT EXISTS idx_shared_metadata_project
    ON shared_metadata_contexts(project_id, export_id);
