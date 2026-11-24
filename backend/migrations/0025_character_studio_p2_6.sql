-- Migration 0025: Character Extraction Studio & Persistent Character Library Enhancements (P2.6)
-- Adds stored_file_id and source_hash to character_extraction_jobs for P1.8 deduplication alignment
-- Creates indexes for fast lookups by stored_file, media_asset, and confirmed character profiles

-- Add stored_file_id to character_extraction_jobs
ALTER TABLE character_extraction_jobs ADD COLUMN stored_file_id TEXT REFERENCES stored_media_files(id) ON DELETE SET NULL;

-- Add source_hash to character_extraction_jobs
ALTER TABLE character_extraction_jobs ADD COLUMN source_hash TEXT DEFAULT NULL;

-- Fast index for deduplication and canonical stored media file tracking
CREATE INDEX IF NOT EXISTS idx_char_jobs_stored_file ON character_extraction_jobs (stored_file_id);

-- Fast index for media asset character jobs lookup
CREATE INDEX IF NOT EXISTS idx_char_jobs_media_asset ON character_extraction_jobs (media_asset_id);

-- Fast index for confirmed character profile candidate tracking
CREATE INDEX IF NOT EXISTS idx_char_cands_confirmed ON character_candidates (confirmed_character_id);

-- Fast index for persistent library profiles sorting
CREATE INDEX IF NOT EXISTS idx_char_profiles_updated ON character_profiles (updated_at DESC);
