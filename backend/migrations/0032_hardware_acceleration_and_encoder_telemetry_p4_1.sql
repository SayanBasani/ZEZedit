-- Migration 0032: Hardware Acceleration & Encoder Telemetry Foundation (P4.1 Phase 1)
-- Safe, forward-only schema update for Milestone P4.1

-- 1. Add telemetry and hardware encoder tracking columns to exports table
ALTER TABLE exports ADD COLUMN encoder_requested TEXT DEFAULT NULL;
ALTER TABLE exports ADD COLUMN encoder_used TEXT DEFAULT NULL;
ALTER TABLE exports ADD COLUMN encode_fps REAL DEFAULT NULL;
ALTER TABLE exports ADD COLUMN acceleration_mode TEXT DEFAULT NULL;

-- 2. Create hardware_encoder_probes table for caching verified encoder capabilities
CREATE TABLE IF NOT EXISTS hardware_encoder_probes (
    encoder_name TEXT PRIMARY KEY,
    codec TEXT NOT NULL,                -- 'h264', 'hevc', 'av1'
    family TEXT NOT NULL,               -- 'cpu', 'qsv', 'nvenc', 'amf'
    status TEXT NOT NULL,               -- 'verified', 'failed', 'unsupported', 'not_tested'
    probe_duration_seconds REAL,
    diagnostic_reason TEXT,
    last_checked_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_hw_probes_status ON hardware_encoder_probes(status);
CREATE INDEX IF NOT EXISTS idx_hw_probes_family ON hardware_encoder_probes(family);

-- 3. Seed initial standard encoder candidate entries
INSERT OR IGNORE INTO hardware_encoder_probes (
    encoder_name, codec, family, status, probe_duration_seconds, diagnostic_reason, last_checked_at
) VALUES 
    ('libx264', 'h264', 'cpu', 'not_tested', NULL, 'Baseline CPU software H.264 encoder', CURRENT_TIMESTAMP),
    ('libx265', 'hevc', 'cpu', 'not_tested', NULL, 'Baseline CPU software HEVC encoder', CURRENT_TIMESTAMP),
    ('h264_qsv', 'h264', 'qsv', 'not_tested', NULL, 'Intel QuickSync Video H.264 hardware encoder', CURRENT_TIMESTAMP),
    ('hevc_qsv', 'hevc', 'qsv', 'not_tested', NULL, 'Intel QuickSync Video HEVC hardware encoder', CURRENT_TIMESTAMP),
    ('av1_qsv', 'av1', 'qsv', 'not_tested', NULL, 'Intel QuickSync Video AV1 hardware encoder', CURRENT_TIMESTAMP),
    ('h264_nvenc', 'h264', 'nvenc', 'not_tested', NULL, 'NVIDIA NVENC H.264 hardware encoder', CURRENT_TIMESTAMP),
    ('hevc_nvenc', 'hevc', 'nvenc', 'not_tested', NULL, 'NVIDIA NVENC HEVC hardware encoder', CURRENT_TIMESTAMP),
    ('h264_amf', 'h264', 'amf', 'not_tested', NULL, 'AMD AMF H.264 hardware encoder', CURRENT_TIMESTAMP),
    ('hevc_amf', 'hevc', 'amf', 'not_tested', NULL, 'AMD AMF HEVC hardware encoder', CURRENT_TIMESTAMP);
