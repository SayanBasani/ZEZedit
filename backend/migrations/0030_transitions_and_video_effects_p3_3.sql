-- Migration 0030: Video Effects, Color Grading & Transitions (P3.3)
-- Safe, idempotent, forward-only migration

ALTER TABLE timeline_clips ADD COLUMN video_props TEXT NOT NULL DEFAULT '{}';

CREATE TABLE IF NOT EXISTS timeline_transitions (
    id TEXT PRIMARY KEY,
    timeline_id TEXT NOT NULL REFERENCES timelines(id) ON DELETE CASCADE,
    track_id TEXT NOT NULL REFERENCES timeline_tracks(id) ON DELETE CASCADE,
    from_clip_id TEXT NOT NULL REFERENCES timeline_clips(id) ON DELETE CASCADE,
    to_clip_id TEXT NOT NULL REFERENCES timeline_clips(id) ON DELETE CASCADE,
    transition_type TEXT NOT NULL DEFAULT 'fade',
    duration_seconds REAL NOT NULL DEFAULT 0.5,
    alignment TEXT NOT NULL DEFAULT 'center',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(timeline_id, track_id, from_clip_id, to_clip_id),
    CHECK(from_clip_id != to_clip_id),
    CHECK(duration_seconds > 0.0)
);

CREATE INDEX IF NOT EXISTS idx_transitions_timeline ON timeline_transitions(timeline_id);
CREATE INDEX IF NOT EXISTS idx_transitions_track ON timeline_transitions(track_id);
CREATE INDEX IF NOT EXISTS idx_transitions_from_clip ON timeline_transitions(from_clip_id);
CREATE INDEX IF NOT EXISTS idx_transitions_to_clip ON timeline_transitions(to_clip_id);
