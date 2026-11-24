-- Migration: 0028_timeline_audio_mixing_and_ripple_p3_1.sql
-- Description: Timeline Multi-Track Audio Mixing, Ducking, Linked Clips, and Audio Waveform Cache (P3.1)

-- 1. Extend timeline_tracks with audio mixing, pan, solo, and ducking configuration
ALTER TABLE timeline_tracks ADD COLUMN volume REAL NOT NULL DEFAULT 1.0;
ALTER TABLE timeline_tracks ADD COLUMN pan REAL NOT NULL DEFAULT 0.0;
ALTER TABLE timeline_tracks ADD COLUMN is_solo BOOLEAN NOT NULL DEFAULT 0;
ALTER TABLE timeline_tracks ADD COLUMN ducking_enabled BOOLEAN NOT NULL DEFAULT 0;
ALTER TABLE timeline_tracks ADD COLUMN ducking_target_db REAL NOT NULL DEFAULT -12.0;
ALTER TABLE timeline_tracks ADD COLUMN ducking_source_track_id TEXT REFERENCES timeline_tracks(id) ON DELETE SET NULL;

-- 2. Extend timeline_clips with linked clip pairing and audio stream mapping
ALTER TABLE timeline_clips ADD COLUMN linked_clip_id TEXT REFERENCES timeline_clips(id) ON DELETE SET NULL;
ALTER TABLE timeline_clips ADD COLUMN audio_stream_index INTEGER NOT NULL DEFAULT 0;

-- 3. Create persistent audio waveform peak cache table
CREATE TABLE IF NOT EXISTS audio_waveform_cache (
    id TEXT PRIMARY KEY,
    media_asset_id TEXT NOT NULL REFERENCES media_assets(id) ON DELETE CASCADE,
    source_signature TEXT NOT NULL,
    channels INTEGER NOT NULL DEFAULT 1,
    sample_rate INTEGER NOT NULL DEFAULT 100,
    duration_seconds REAL NOT NULL,
    peaks_blob BLOB NOT NULL,
    cache_version TEXT NOT NULL DEFAULT '1.0',
    created_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_waveform_media_sig ON audio_waveform_cache(media_asset_id, source_signature);
CREATE INDEX IF NOT EXISTS idx_timeline_tracks_ducking_source ON timeline_tracks(ducking_source_track_id);
CREATE INDEX IF NOT EXISTS idx_timeline_clips_linked ON timeline_clips(linked_clip_id);
