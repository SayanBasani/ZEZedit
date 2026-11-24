-- Migration 0026: Multi-Target Export Batching & Pipeline Modernization (P2.7)
-- Adds export_batches table for multi-aspect rendering and batch progress tracking
-- Adds batch_id and stream_topology_json to exports table with performance indexes

CREATE TABLE IF NOT EXISTS export_batches (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    timeline_id TEXT REFERENCES timelines(id) ON DELETE SET NULL,
    candidate_id TEXT REFERENCES shorts_candidates(id) ON DELETE SET NULL,
    source_revision INTEGER,
    title TEXT NOT NULL,
    requested_targets_json TEXT NOT NULL,
    total_targets INTEGER NOT NULL DEFAULT 0,
    completed_targets INTEGER NOT NULL DEFAULT 0,
    failed_targets INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'queued',
    progress_pct REAL NOT NULL DEFAULT 0.0,
    error_message TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT
);

-- Add batch reference to exports table
ALTER TABLE exports ADD COLUMN batch_id TEXT REFERENCES export_batches(id) ON DELETE SET NULL;

-- Add stream topology details column to exports table
ALTER TABLE exports ADD COLUMN stream_topology_json TEXT;

-- Fast index for batch item lookups
CREATE INDEX IF NOT EXISTS idx_exports_batch_id ON exports (batch_id);

-- Fast indexes for batch queries
CREATE INDEX IF NOT EXISTS idx_export_batches_project_id ON export_batches (project_id);
CREATE INDEX IF NOT EXISTS idx_export_batches_timeline_id ON export_batches (timeline_id);
CREATE INDEX IF NOT EXISTS idx_export_batches_candidate_id ON export_batches (candidate_id);
CREATE INDEX IF NOT EXISTS idx_export_batches_status ON export_batches (status);
