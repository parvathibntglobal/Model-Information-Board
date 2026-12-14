-- Migration 024: Add generated video fields to video_texts (URL + generation status enum)

BEGIN;

-- Create enum type for video generation lifecycle if it does not exist
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'video_generation_status') THEN
        CREATE TYPE video_generation_status AS ENUM (
            'NOT_STARTED',
            'SELECTING_VIDEOS',
            'SCRIPT_GENERATING',
            'SCRIPT_READY',
            'VIDEO_GENERATING',
            'VIDEO_READY',
            'FAILED'
        );
    END IF;
END
$$;

-- Add columns to video_texts
ALTER TABLE IF EXISTS video_texts
    ADD COLUMN IF NOT EXISTS generated_video_url TEXT,
    ADD COLUMN IF NOT EXISTS video_generation_status video_generation_status NOT NULL DEFAULT 'NOT_STARTED';

COMMIT;