-- Migration 0047: Stage C.4 Model Manager Download Jobs & Installation Manifests
-- Additive-only migration; preserves all C.1-C.3 tables and existing user tables.

CREATE TABLE IF NOT EXISTS model_download_jobs (
    id TEXT PRIMARY KEY,
    registry_id TEXT NOT NULL REFERENCES model_registry(id) ON DELETE CASCADE,
    provider_id TEXT NOT NULL,
    model_id TEXT NOT NULL,
    version TEXT NOT NULL DEFAULT 'latest',
    status TEXT NOT NULL DEFAULT 'queued',
    bytes_downloaded INTEGER NOT NULL DEFAULT 0,
    total_bytes INTEGER,
    progress_pct REAL,
    staging_dir TEXT,
    catalog_dir TEXT,
    manifest_path TEXT,
    sha256_expected TEXT,
    sha256_actual TEXT,
    worker_pid INTEGER,
    error_code TEXT,
    error_message TEXT,
    logs_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    started_at TEXT,
    completed_at TEXT,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_model_download_jobs_registry_status
    ON model_download_jobs(registry_id, status);

CREATE INDEX IF NOT EXISTS idx_model_download_jobs_status_updated
    ON model_download_jobs(status, updated_at DESC);

CREATE TABLE IF NOT EXISTS model_installation_manifests (
    id TEXT PRIMARY KEY,
    registry_id TEXT NOT NULL UNIQUE REFERENCES model_registry(id) ON DELETE CASCADE,
    provider_id TEXT NOT NULL,
    ownership_kind TEXT NOT NULL,
    catalog_rel_path TEXT,
    manifest_rel_path TEXT,
    size_bytes INTEGER,
    files_json TEXT NOT NULL DEFAULT '[]',
    sha256_verified INTEGER NOT NULL DEFAULT 0,
    installed_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_model_install_manifests_catalog
    ON model_installation_manifests(catalog_rel_path);
