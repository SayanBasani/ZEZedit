-- Migration 0053: Music Tracks Registry & Full-Track Beat/Section Analysis Cache (ZE-3.1, ZE-3.2)
-- Additive-only migration linking reusable audio/music assets without duplicating media tables.

CREATE TABLE IF NOT EXISTS music_tracks (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    media_asset_id TEXT NOT NULL REFERENCES media_assets(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    artist TEXT,
    source_type TEXT NOT NULL DEFAULT 'upload',
    source_url TEXT,
    attribution_text TEXT,
    rights_note TEXT NOT NULL DEFAULT 'User-supplied audio; clearance not automatically verified.',
    duration_seconds REAL NOT NULL DEFAULT 0.0,
    sample_rate INTEGER,
    channels INTEGER,
    codec TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_music_tracks_project
    ON music_tracks(project_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_music_tracks_media
    ON music_tracks(media_asset_id);

CREATE TABLE IF NOT EXISTS music_analyses (
    id TEXT PRIMARY KEY,
    music_track_id TEXT NOT NULL REFERENCES music_tracks(id) ON DELETE CASCADE,
    media_asset_id TEXT NOT NULL REFERENCES media_assets(id) ON DELETE CASCADE,
    source_signature TEXT NOT NULL,
    bpm REAL NOT NULL DEFAULT 120.0,
    beat_count INTEGER NOT NULL DEFAULT 0,
    beats_json TEXT NOT NULL DEFAULT '[]',
    downbeats_json TEXT NOT NULL DEFAULT '[]',
    drops_json TEXT NOT NULL DEFAULT '[]',
    energy_curve_json TEXT NOT NULL DEFAULT '[]',
    sections_json TEXT NOT NULL DEFAULT '[]',
    recommendations_json TEXT NOT NULL DEFAULT '{}',
    analysis_version TEXT NOT NULL DEFAULT '1.0.0',
    created_at TEXT NOT NULL,
    UNIQUE(music_track_id, source_signature, analysis_version)
);

CREATE INDEX IF NOT EXISTS idx_music_analyses_track
    ON music_analyses(music_track_id, created_at DESC);
