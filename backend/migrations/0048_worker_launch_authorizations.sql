-- Migration 0048: Stage H.6B.4.2D Persistent Single-Use Worker Launch Authorizations
-- Additive-only migration; provides atomic cross-process anti-replay and launch-integrity tracking.

CREATE TABLE IF NOT EXISTS worker_launch_authorizations (
    capability_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    app_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    worker_provider_id TEXT NOT NULL,
    registry_provider_id TEXT NOT NULL,
    registry_id TEXT NOT NULL,
    model_id TEXT NOT NULL,
    approved_storage_root TEXT NOT NULL,
    approved_model_dir TEXT NOT NULL,
    expected_fingerprint TEXT NOT NULL CHECK (
        length(expected_fingerprint) = 64
        AND expected_fingerprint NOT GLOB '*[^0-9a-fA-F]*'
    ),
    expected_fingerprint_version TEXT NOT NULL,
    request_digest TEXT NOT NULL CHECK (
        length(request_digest) = 64
        AND request_digest NOT GLOB '*[^0-9a-fA-F]*'
    ),
    status TEXT NOT NULL DEFAULT 'issued' CHECK (
        status IN ('issued', 'consumed', 'revoked', 'expired')
    ),
    issued_at_epoch REAL NOT NULL,
    expires_at_epoch REAL NOT NULL,
    consumed_at_epoch REAL,
    revoked_at_epoch REAL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_worker_launch_auth_job_status
    ON worker_launch_authorizations(job_id, status);
