-- Migration 006: Create transcripts table for diarization/transcription segments

BEGIN;

-- Ensure uuid extension is present (safe if already created in base schema)
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- 1) Create transcripts table
CREATE TABLE IF NOT EXISTS transcripts (
    transcript_id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    yt_video_id TEXT NOT NULL,
    segment_id INTEGER NOT NULL,
    start_time DOUBLE PRECISION NOT NULL,
    end_time DOUBLE PRECISION NOT NULL,
    speaker TEXT,
    transcription TEXT,
    audio_file_path TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT fk_transcripts_video
        FOREIGN KEY (yt_video_id)
        REFERENCES videos (yt_video_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE
);

-- 2) Enforce uniqueness of segment numbering per video
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM   pg_constraint
        WHERE  conname = 'uq_transcripts_video_segment'
    ) THEN
        ALTER TABLE transcripts
        ADD CONSTRAINT uq_transcripts_video_segment
        UNIQUE (yt_video_id, segment_id);
    END IF;
END
$$;

-- 3) Helpful indexes
CREATE INDEX IF NOT EXISTS idx_transcripts_video ON transcripts (yt_video_id);
CREATE INDEX IF NOT EXISTS idx_transcripts_speaker ON transcripts (speaker);

COMMIT;