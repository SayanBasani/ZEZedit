-- Migration 0039: Duplicate Video Upload Detection and User-Controlled Re-uploading
-- Adds streaming SHA-256 fingerprint tracking and explicit re-upload override flag

ALTER TABLE exports ADD COLUMN sha256 TEXT;
CREATE INDEX IF NOT EXISTS idx_exports_sha256 ON exports(sha256);

ALTER TABLE social_publications ADD COLUMN sha256 TEXT;
CREATE INDEX IF NOT EXISTS idx_social_publications_sha256 ON social_publications(sha256);

ALTER TABLE social_publish_jobs ADD COLUMN sha256 TEXT;
CREATE INDEX IF NOT EXISTS idx_social_publish_jobs_sha256 ON social_publish_jobs(sha256);

ALTER TABLE social_publish_requests ADD COLUMN allow_reupload INTEGER NOT NULL DEFAULT 0;
