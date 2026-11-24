-- Migration 0031: Speed Ramping, Transform Keyframing & Motion Graphics (P3.4)
-- Safe, forward-only schema update for Milestone P3.4

-- 1. Add motion_props column to timeline_clips for spatial keyframes and speed curves
ALTER TABLE timeline_clips ADD COLUMN motion_props TEXT NOT NULL DEFAULT '{}';

-- 2. Create motion_graphics_presets table for reusable titles, lower-thirds and banners
CREATE TABLE IF NOT EXISTS motion_graphics_presets (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'lower_third', -- 'lower_third', 'title', 'banner', 'callout'
    template_data_json TEXT NOT NULL DEFAULT '{}',
    animation_type TEXT NOT NULL DEFAULT 'slide', -- 'slide', 'fade', 'pop', 'wipe'
    duration_seconds REAL NOT NULL DEFAULT 4.0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_mg_presets_category ON motion_graphics_presets(category);

-- 3. Seed default motion graphics templates
INSERT OR IGNORE INTO motion_graphics_presets (
    id, name, category, template_data_json, animation_type, duration_seconds, created_at, updated_at
) VALUES (
    'mg_preset_lower_third_minimal',
    'Minimal Clean Lower Third',
    'lower_third',
    '{"title": "ZEZEdit Creator", "subtitle": "Video Production", "primary_color": "#FFFFFF", "accent_color": "#3B82F6", "bg_color": "#111827", "bg_opacity": 0.85, "font_family": "Inter", "font_size": 36, "margin_left": 80, "margin_bottom": 120}',
    'slide',
    4.0,
    CURRENT_TIMESTAMP,
    CURRENT_TIMESTAMP
);

INSERT OR IGNORE INTO motion_graphics_presets (
    id, name, category, template_data_json, animation_type, duration_seconds, created_at, updated_at
) VALUES (
    'mg_preset_lower_third_gradient',
    'Cyber Neon Lower Third',
    'lower_third',
    '{"title": "SPEAKER NAME", "subtitle": "Lead Editor", "primary_color": "#00F5FF", "accent_color": "#FF007F", "bg_color": "#050515", "bg_opacity": 0.90, "font_family": "Inter", "font_size": 38, "margin_left": 80, "margin_bottom": 120}',
    'slide',
    4.5,
    CURRENT_TIMESTAMP,
    CURRENT_TIMESTAMP
);

INSERT OR IGNORE INTO motion_graphics_presets (
    id, name, category, template_data_json, animation_type, duration_seconds, created_at, updated_at
) VALUES (
    'mg_preset_title_bold_center',
    'Cinematic Bold Title',
    'title',
    '{"title": "CHAPTER TITLE", "subtitle": "A Short Film Story", "primary_color": "#F3F4F6", "accent_color": "#F59E0B", "bg_color": "#000000", "bg_opacity": 0.50, "font_family": "Inter", "font_size": 64, "margin_left": 0, "margin_bottom": 0}',
    'fade',
    3.5,
    CURRENT_TIMESTAMP,
    CURRENT_TIMESTAMP
);

INSERT OR IGNORE INTO motion_graphics_presets (
    id, name, category, template_data_json, animation_type, duration_seconds, created_at, updated_at
) VALUES (
    'mg_preset_banner_breaking',
    'Highlight Ribbon Banner',
    'banner',
    '{"title": "BREAKING UPDATE", "subtitle": "Live On Timeline", "primary_color": "#FFFFFF", "accent_color": "#EF4444", "bg_color": "#991B1B", "bg_opacity": 0.95, "font_family": "Inter", "font_size": 32, "margin_left": 40, "margin_bottom": 80}',
    'pop',
    5.0,
    CURRENT_TIMESTAMP,
    CURRENT_TIMESTAMP
);
