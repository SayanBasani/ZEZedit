-- Migration 0046: Stage C.2 Shared AI Model Manager Persistent Registry & Task Assignments
-- Additive-only migration; preserves all existing tables, Ollama inventory, and Shorts Generator settings.

CREATE TABLE IF NOT EXISTS model_registry (
    id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL,
    model_id TEXT NOT NULL,
    version TEXT NOT NULL DEFAULT 'latest',
    display_name TEXT NOT NULL,
    runtime_id TEXT NOT NULL,
    family TEXT,
    parameter_count TEXT,
    quantization TEXT,
    size_bytes INTEGER,
    digest TEXT,
    license_name TEXT,
    source_url TEXT,
    sha256_expected TEXT,
    sha256_verified INTEGER NOT NULL DEFAULT 0,
    install_status TEXT NOT NULL DEFAULT 'discovered',
    verification_status TEXT NOT NULL DEFAULT 'unverified',
    storage_path TEXT,
    source TEXT NOT NULL DEFAULT 'manual_registration',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(provider_id, model_id, version)
);

CREATE INDEX IF NOT EXISTS idx_model_registry_provider_status
    ON model_registry(provider_id, install_status);

CREATE INDEX IF NOT EXISTS idx_model_registry_model_id
    ON model_registry(model_id);

CREATE TABLE IF NOT EXISTS model_capabilities (
    id TEXT PRIMARY KEY,
    registry_id TEXT NOT NULL REFERENCES model_registry(id) ON DELETE CASCADE,
    task_id TEXT NOT NULL,
    supported INTEGER NOT NULL DEFAULT 1,
    verification_status TEXT NOT NULL DEFAULT 'unverified',
    discovery_evidence TEXT NOT NULL DEFAULT 'none',
    evidence_note TEXT,
    constraints_json TEXT NOT NULL DEFAULT '{}',
    tested_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(registry_id, task_id)
);

CREATE INDEX IF NOT EXISTS idx_model_capabilities_task_status
    ON model_capabilities(task_id, verification_status);

CREATE TABLE IF NOT EXISTS model_task_assignments (
    task_id TEXT PRIMARY KEY,
    registry_id TEXT REFERENCES model_registry(id) ON DELETE SET NULL,
    provider_id TEXT NOT NULL,
    model_id TEXT NOT NULL,
    runtime_id TEXT NOT NULL,
    is_protected INTEGER NOT NULL DEFAULT 0,
    config_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'assigned',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_model_task_assignments_registry
    ON model_task_assignments(registry_id);

CREATE TABLE IF NOT EXISTS model_assignment_history (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    previous_registry_id TEXT,
    previous_provider_id TEXT,
    previous_model_id TEXT,
    new_registry_id TEXT,
    new_provider_id TEXT,
    new_model_id TEXT,
    action TEXT NOT NULL,
    reason TEXT,
    changed_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_model_assignment_history_task_changed
    ON model_assignment_history(task_id, changed_at DESC);

CREATE TABLE IF NOT EXISTS model_benchmarks (
    id TEXT PRIMARY KEY,
    registry_id TEXT NOT NULL REFERENCES model_registry(id) ON DELETE CASCADE,
    task_id TEXT NOT NULL,
    hardware_summary TEXT,
    load_time_ms REAL,
    inference_time_ms REAL,
    tokens_per_sec REAL,
    frames_per_sec REAL,
    peak_ram_mb REAL,
    peak_vram_mb REAL,
    output_valid INTEGER NOT NULL DEFAULT 0,
    error_message TEXT,
    tested_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_model_benchmarks_registry_task
    ON model_benchmarks(registry_id, task_id, tested_at DESC);
