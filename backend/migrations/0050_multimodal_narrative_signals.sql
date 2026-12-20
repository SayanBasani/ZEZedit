-- Migration 0050: Multimodal Narrative Signals, Contact Strips, Characters & Scene Graph
-- Additive-only migration; preserves all existing video_analysis and audio_analysis tables.

CREATE TABLE IF NOT EXISTS scene_narrative_metadata (
    id TEXT PRIMARY KEY,
    analysis_run_id TEXT NOT NULL REFERENCES analysis_runs(id) ON DELETE CASCADE,
    media_asset_id TEXT NOT NULL REFERENCES media_assets(id) ON DELETE CASCADE,
    scene_id TEXT REFERENCES video_scenes(id) ON DELETE CASCADE,
    scene_index INTEGER NOT NULL,
    start_time REAL NOT NULL,
    end_time REAL NOT NULL,
    strip_path TEXT,
    motion_score REAL NOT NULL DEFAULT 0.0,
    camera_shot TEXT NOT NULL DEFAULT 'medium',
    character_count INTEGER NOT NULL DEFAULT 0,
    interaction_mode TEXT NOT NULL DEFAULT 'scenery',
    character_ids_json TEXT NOT NULL DEFAULT '[]',
    signals_json TEXT NOT NULL DEFAULT '{}',
    prosody_json TEXT NOT NULL DEFAULT '{}',
    summary_text TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_scene_narrative_run
    ON scene_narrative_metadata(analysis_run_id, scene_index);

CREATE INDEX IF NOT EXISTS idx_scene_narrative_asset
    ON scene_narrative_metadata(media_asset_id, start_time);

CREATE TABLE IF NOT EXISTS narrative_characters (
    id TEXT PRIMARY KEY,
    analysis_run_id TEXT NOT NULL REFERENCES analysis_runs(id) ON DELETE CASCADE,
    media_asset_id TEXT NOT NULL REFERENCES media_assets(id) ON DELETE CASCADE,
    character_key TEXT NOT NULL,
    appearance_count INTEGER NOT NULL DEFAULT 1,
    dominant_speaker TEXT,
    descriptor_json TEXT NOT NULL DEFAULT '{}',
    thumbnail_path TEXT,
    first_seen_time REAL NOT NULL DEFAULT 0.0,
    last_seen_time REAL NOT NULL DEFAULT 0.0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_narrative_characters_run
    ON narrative_characters(analysis_run_id, character_key);

CREATE TABLE IF NOT EXISTS narrative_scene_edges (
    id TEXT PRIMARY KEY,
    analysis_run_id TEXT NOT NULL REFERENCES analysis_runs(id) ON DELETE CASCADE,
    media_asset_id TEXT NOT NULL REFERENCES media_assets(id) ON DELETE CASCADE,
    source_scene_index INTEGER NOT NULL,
    target_scene_index INTEGER NOT NULL,
    character_continuity REAL NOT NULL DEFAULT 0.0,
    causal_topic_score REAL NOT NULL DEFAULT 0.0,
    emotion_arc_score REAL NOT NULL DEFAULT 0.0,
    total_coherence REAL NOT NULL DEFAULT 0.0,
    is_coherent INTEGER NOT NULL DEFAULT 0,
    relation_reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_narrative_edges_run
    ON narrative_scene_edges(analysis_run_id, source_scene_index, target_scene_index);
