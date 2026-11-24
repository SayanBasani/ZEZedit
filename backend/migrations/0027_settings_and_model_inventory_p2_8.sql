-- Migration 0027: Settings, Model Inventory & System Diagnostics (P2.8)
-- Forward-only, non-destructive migration

CREATE TABLE IF NOT EXISTS ollama_model_inventory (
    id TEXT PRIMARY KEY,
    model_name TEXT NOT NULL,
    tag TEXT NOT NULL DEFAULT 'latest',
    size_bytes INTEGER NOT NULL DEFAULT 0,
    digest TEXT,
    family TEXT,
    parameter_size TEXT,
    quantization_level TEXT,
    modified_at TEXT,
    synced_at TEXT NOT NULL,
    details_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_ollama_models_name ON ollama_model_inventory(model_name);
CREATE INDEX IF NOT EXISTS idx_ollama_models_synced ON ollama_model_inventory(synced_at);

CREATE TABLE IF NOT EXISTS system_diagnostics_snapshots (
    id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    diagnostics_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_system_diag_created ON system_diagnostics_snapshots(created_at);
