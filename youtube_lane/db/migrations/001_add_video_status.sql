-- Migration 001: Add video_status enum, status column, lookup table and seed values

BEGIN;

-- 1. Create enum type for video status
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'video_status') THEN
        CREATE TYPE video_status AS ENUM (
            'NEW',
            'SELECTED',
            'SKIPPED',
            'METADATA_FETCHED',
            'DOWNLOADED',
            'DIARIZED',
            'TRANSCRIBED',
            'COMPLETED',
            'FAILED'
        );
    END IF;
END
$$;

-- 2. Add status column to videos table
ALTER TABLE videos
    ADD COLUMN IF NOT EXISTS status video_status NOT NULL DEFAULT 'NEW';

-- 3. Create lookup table for video statuses
CREATE TABLE IF NOT EXISTS video_statuses (
    status video_status PRIMARY KEY,
    description TEXT NOT NULL
);

-- 4. Seed all status values
INSERT INTO video_statuses (status, description)
SELECT val AS status,
       CASE val
           WHEN 'NEW' THEN 'Video is newly collected'
           WHEN 'SELECTED' THEN 'Video selected for processing'
           WHEN 'SKIPPED' THEN 'Video skipped based on selection logic'
           WHEN 'METADATA_FETCHED' THEN 'Metadata fetched'
           WHEN 'DOWNLOADED' THEN 'Video downloaded'
           WHEN 'DIARIZED' THEN 'Audio diarization completed'
           WHEN 'TRANSCRIBED' THEN 'Transcription completed'
           WHEN 'COMPLETED' THEN 'Processing complete'
           WHEN 'FAILED' THEN 'Processing failed'
           ELSE initcap(replace(val::text, '_', ' '))
       END AS description
FROM unnest(enum_range(NULL::video_status)) AS val
ON CONFLICT (status) DO NOTHING;

-- 5. Add foreign key constraint from videos.status to video_statuses.status
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.table_constraints
        WHERE constraint_name = 'fk_videos_status'
          AND table_name = 'videos'
    ) THEN
        ALTER TABLE videos
            ADD CONSTRAINT fk_videos_status
            FOREIGN KEY (status)
            REFERENCES video_statuses (status)
            ON UPDATE CASCADE
            ON DELETE RESTRICT;
    END IF;
END
$$;

COMMIT;