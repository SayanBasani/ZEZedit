-- Migration 0055: Persistent Custom Presenter Profiles (ZE-13.2)
-- Additive-only migration; preserves all existing tables and historical migrations.

CREATE TABLE IF NOT EXISTS presenter_profiles (
    id TEXT PRIMARY KEY,
    project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'synthetic_2d',
    provider_id TEXT NOT NULL DEFAULT 'synthetic_2d',
    preset_id TEXT,
    identity_prompt TEXT,
    reference_image_path TEXT,
    reference_image_sha256 TEXT,
    expression_pack_json TEXT NOT NULL DEFAULT '{}',
    default_layout TEXT NOT NULL DEFAULT 'pip_br',
    linked_voice_profile_id TEXT REFERENCES voice_profiles(id) ON DELETE SET NULL,
    consent_confirmed INTEGER NOT NULL DEFAULT 0,
    consent_timestamp TEXT,
    is_locked INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_presenter_profiles_project
    ON presenter_profiles(project_id, updated_at DESC);

CREATE INDEX IF NOT EXISTS idx_presenter_profiles_source
    ON presenter_profiles(source_type, updated_at DESC);
