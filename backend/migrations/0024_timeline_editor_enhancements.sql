-- Migration 0024: Interactive Timeline & Clip Sequencing Editor Enhancements
-- Adds candidate_id to timeline_clips for direct highlight candidate traceability
-- Adds timeline_id to exports for linking rendered multi-clip sequence outputs

-- Add candidate_id to timeline_clips
ALTER TABLE timeline_clips ADD COLUMN candidate_id TEXT DEFAULT NULL;

-- Create index for fast lookups by candidate
CREATE INDEX IF NOT EXISTS idx_timeline_clips_candidate ON timeline_clips(candidate_id);

-- Add timeline_id to exports
ALTER TABLE exports ADD COLUMN timeline_id TEXT DEFAULT NULL;

-- Create index for export lookups by timeline
CREATE INDEX IF NOT EXISTS idx_exports_timeline_id ON exports(timeline_id);
