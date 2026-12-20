-- Migration 0049: Stage H.6B.4.3 Trusted Offline Model License Reviews & Audit Events
-- Additive-only migration; stores operator-reviewed license provenance outside mutable model metadata.

CREATE TABLE IF NOT EXISTS model_license_reviews (
    id TEXT PRIMARY KEY,
    registry_id TEXT NOT NULL REFERENCES model_registry(id) ON DELETE RESTRICT,
    provider_id TEXT NOT NULL,
    model_id TEXT NOT NULL,
    commit_sha TEXT NOT NULL CHECK (
        length(commit_sha) BETWEEN 7 AND 64
        AND commit_sha NOT GLOB '*[^0-9a-fA-F]*'
    ),
    expected_fingerprint_sha256 TEXT NOT NULL CHECK (
        length(expected_fingerprint_sha256) = 64
        AND expected_fingerprint_sha256 NOT GLOB '*[^0-9a-fA-F]*'
    ),
    upstream_lineage_json TEXT NOT NULL CHECK (
        json_valid(upstream_lineage_json)
        AND json_array_length(upstream_lineage_json) > 0
    ),
    license_spdx TEXT NOT NULL CHECK (length(trim(license_spdx)) > 0),
    intended_use TEXT NOT NULL CHECK (length(trim(intended_use)) > 0),
    restrictions_summary TEXT NOT NULL DEFAULT '',
    evidence_refs_json TEXT NOT NULL CHECK (
        json_valid(evidence_refs_json)
        AND json_array_length(evidence_refs_json) > 0
    ),
    review_status TEXT NOT NULL CHECK (
        review_status IN ('approved', 'revoked', 'rejected', 'expired', 'superseded')
    ),
    review_source TEXT NOT NULL CHECK (review_source = 'operator_cli'),
    reviewer_id TEXT NOT NULL CHECK (length(trim(reviewer_id)) > 0),
    review_notes TEXT NOT NULL CHECK (length(trim(review_notes)) > 0),
    reviewed_at TEXT NOT NULL,
    expires_at TEXT,
    revoked_at TEXT,
    revoked_reason TEXT,
    record_version INTEGER NOT NULL DEFAULT 1 CHECK (record_version >= 1),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_model_license_reviews_one_active
    ON model_license_reviews(provider_id, model_id)
    WHERE review_status = 'approved' AND revoked_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_model_license_reviews_lookup
    ON model_license_reviews(registry_id, provider_id, model_id, commit_sha, review_status);

CREATE TABLE IF NOT EXISTS model_license_review_events (
    id TEXT PRIMARY KEY,
    review_id TEXT NOT NULL REFERENCES model_license_reviews(id) ON DELETE RESTRICT,
    event_type TEXT NOT NULL CHECK (
        event_type IN ('approved', 'revoked', 'rejected', 'expired', 'superseded')
    ),
    previous_status TEXT,
    new_status TEXT NOT NULL CHECK (
        new_status IN ('approved', 'revoked', 'rejected', 'expired', 'superseded')
    ),
    actor_id TEXT NOT NULL CHECK (length(trim(actor_id)) > 0),
    actor_source TEXT NOT NULL CHECK (actor_source = 'operator_cli'),
    rationale TEXT NOT NULL CHECK (length(trim(rationale)) > 0),
    evidence_digest TEXT NOT NULL CHECK (
        length(evidence_digest) = 64
        AND evidence_digest NOT GLOB '*[^0-9a-fA-F]*'
    ),
    details_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(details_json)),
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_model_license_review_events_review
    ON model_license_review_events(review_id, created_at DESC);
