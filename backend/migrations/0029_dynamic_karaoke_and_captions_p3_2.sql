-- Migration 0029: Dynamic Karaoke & Animated Captions Style Presets
-- Forward-only, non-destructive migration

CREATE TABLE IF NOT EXISTS caption_style_presets (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    font_family TEXT NOT NULL DEFAULT 'Inter',
    font_size INTEGER NOT NULL DEFAULT 48,
    font_weight TEXT NOT NULL DEFAULT 'bold',
    color TEXT NOT NULL DEFAULT '#FFFFFF',
    highlight_color TEXT NOT NULL DEFAULT '#FFD700',
    outline_color TEXT NOT NULL DEFAULT '#000000',
    outline_width REAL NOT NULL DEFAULT 2.0,
    shadow_color TEXT NOT NULL DEFAULT '#000000',
    shadow_depth REAL NOT NULL DEFAULT 1.5,
    alignment TEXT NOT NULL DEFAULT 'center',
    margin_v INTEGER NOT NULL DEFAULT 150,
    animation_preset TEXT NOT NULL DEFAULT 'karaoke_highlight',
    is_system_preset BOOLEAN NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Seed authoritative system presets
INSERT OR IGNORE INTO caption_style_presets (
    id, name, font_family, font_size, font_weight, color, highlight_color,
    outline_color, outline_width, shadow_color, shadow_depth, alignment,
    margin_v, animation_preset, is_system_preset, created_at, updated_at
) VALUES 
('preset_tiktok_gold', 'TikTok Gold', 'Inter', 52, 'bold', '#FFFFFF', '#FFD700', '#000000', 3.0, '#000000', 2.0, 'center', 160, 'karaoke_highlight', 1, datetime('now'), datetime('now')),
('preset_clean_white', 'Clean White', 'Segoe UI', 44, 'regular', '#FFFFFF', '#FFFFFF', '#000000', 1.5, '#000000', 1.0, 'center', 120, 'none', 1, datetime('now'), datetime('now')),
('preset_cyber_neon', 'Cyber Neon', 'Arial', 48, 'bold', '#E0E0E0', '#00FFFF', '#000000', 2.5, '#FF00FF', 2.0, 'center', 150, 'bounce', 1, datetime('now'), datetime('now')),
('preset_bouncy_pop', 'Bouncy Pop', 'Impact', 56, 'bold', '#FFFFFF', '#FF3366', '#000000', 4.0, '#000000', 2.5, 'center', 180, 'pop', 1, datetime('now'), datetime('now'));
