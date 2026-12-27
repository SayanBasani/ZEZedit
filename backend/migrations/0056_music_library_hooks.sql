-- Migration 0056: Music Library Metadata, Multi-Mood DSP Persistence & Hooks (ZE-16.1, ZE-16.2, ZE-16.3)
-- Additive-only migration; preserves all existing music_tracks and music_analyses rows.

ALTER TABLE music_tracks ADD COLUMN is_global INTEGER NOT NULL DEFAULT 1;
ALTER TABLE music_tracks ADD COLUMN description TEXT;
ALTER TABLE music_tracks ADD COLUMN tags_json TEXT NOT NULL DEFAULT '[]';
ALTER TABLE music_tracks ADD COLUMN mood_tags_json TEXT NOT NULL DEFAULT '[]';
ALTER TABLE music_tracks ADD COLUMN genre_hint TEXT;
ALTER TABLE music_tracks ADD COLUMN user_notes TEXT;
ALTER TABLE music_tracks ADD COLUMN updated_at TEXT;

CREATE INDEX IF NOT EXISTS idx_music_tracks_global
    ON music_tracks(is_global, created_at DESC);

ALTER TABLE music_analyses ADD COLUMN audio_profile_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE music_analyses ADD COLUMN mood_scores_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE music_analyses ADD COLUMN hooks_json TEXT NOT NULL DEFAULT '[]';

CREATE TABLE IF NOT EXISTS music_hooks (
    id TEXT PRIMARY KEY,
    music_track_id TEXT NOT NULL REFERENCES music_tracks(id) ON DELETE CASCADE,
    source TEXT NOT NULL DEFAULT 'manual',
    label TEXT NOT NULL DEFAULT 'Hook',
    start_time REAL NOT NULL,
    end_time REAL NOT NULL,
    mood_tag TEXT,
    energy_score REAL,
    prompt_note TEXT,
    is_pinned INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_music_hooks_track
    ON music_hooks(music_track_id, start_time ASC);
