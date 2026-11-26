-- Migration 0040: Real-Time Publishing Status Synchronization and Progress Monitoring
-- Adds multi-dimensional status tracking columns across jobs and publication records

ALTER TABLE social_publish_jobs ADD COLUMN remote_processing_status TEXT DEFAULT 'not_submitted';
ALTER TABLE social_publish_jobs ADD COLUMN remote_publication_status TEXT DEFAULT 'not_published';
ALTER TABLE social_publish_jobs ADD COLUMN visibility_status TEXT DEFAULT 'unknown';
ALTER TABLE social_publish_jobs ADD COLUMN last_synced_at TEXT;
ALTER TABLE social_publish_jobs ADD COLUMN sync_error TEXT;

CREATE INDEX IF NOT EXISTS idx_social_publish_jobs_remote_processing ON social_publish_jobs(remote_processing_status);
CREATE INDEX IF NOT EXISTS idx_social_publish_jobs_remote_publication ON social_publish_jobs(remote_publication_status);

ALTER TABLE social_publications ADD COLUMN remote_processing_status TEXT DEFAULT 'not_applicable';
ALTER TABLE social_publications ADD COLUMN remote_publication_status TEXT DEFAULT 'published';
ALTER TABLE social_publications ADD COLUMN visibility_status TEXT DEFAULT 'unknown';
ALTER TABLE social_publications ADD COLUMN last_synced_at TEXT;
ALTER TABLE social_publications ADD COLUMN sync_error TEXT;

CREATE INDEX IF NOT EXISTS idx_social_publications_remote_publication ON social_publications(remote_publication_status);
