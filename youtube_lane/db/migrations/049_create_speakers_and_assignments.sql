-- Migration 049: Create global speakers table and video speaker assignments
-- Replaces previous per-video mappings with global profiles

BEGIN;

-- Drop old table if exists (cleanup from 048)
DROP TABLE IF EXISTS video_speaker_mappings;

-- Global speakers table
CREATE TABLE IF NOT EXISTS speakers (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    description TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Per-video assignments: map original diarization label to global speaker
CREATE TABLE IF NOT EXISTS video_speaker_assignments (
    id SERIAL PRIMARY KEY,
    yt_video_id TEXT NOT NULL,
    original_speaker TEXT NOT NULL,
    speaker_id INTEGER NOT NULL REFERENCES speakers(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT fk_video_speaker_assignments_video
        FOREIGN KEY (yt_video_id)
        REFERENCES videos (yt_video_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,
    UNIQUE (yt_video_id, original_speaker)
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_video_speaker_assignments_video ON video_speaker_assignments (yt_video_id);
CREATE INDEX IF NOT EXISTS idx_video_speaker_assignments_original ON video_speaker_assignments (original_speaker);
CREATE INDEX IF NOT EXISTS idx_video_speaker_assignments_speaker ON video_speaker_assignments (speaker_id);

COMMIT;