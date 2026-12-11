-- Migration 048: Create video_speaker_mappings table for per-video speaker name mappings

BEGIN;

CREATE TABLE IF NOT EXISTS video_speaker_mappings (
    id SERIAL PRIMARY KEY,
    yt_video_id TEXT NOT NULL,
    original_speaker TEXT NOT NULL,
    mapped_name TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT fk_video_speaker_mappings_video
        FOREIGN KEY (yt_video_id)
        REFERENCES videos (yt_video_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,
    UNIQUE (yt_video_id, original_speaker)
);

CREATE INDEX idx_video_speaker_mappings_video ON video_speaker_mappings (yt_video_id);
CREATE INDEX idx_video_speaker_mappings_original ON video_speaker_mappings (original_speaker);

COMMIT;