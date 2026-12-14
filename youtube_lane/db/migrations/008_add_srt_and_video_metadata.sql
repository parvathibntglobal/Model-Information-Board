-- Migration 008: Add SRT path and optional metadata fields to videos

BEGIN;

-- 1) Add SRT path to videos (path to diarized SRT file)
ALTER TABLE videos
    ADD COLUMN IF NOT EXISTS srt_path TEXT;

-- 2) Optional metadata fields mirroring external app payloads
--    These are separate from existing "language" and "category" columns.
ALTER TABLE videos
    ADD COLUMN IF NOT EXISTS default_video_language TEXT;

ALTER TABLE videos
    ADD COLUMN IF NOT EXISTS default_video_language_code TEXT;

ALTER TABLE videos
    ADD COLUMN IF NOT EXISTS expires_in_seconds INTEGER;

ALTER TABLE videos
    ADD COLUMN IF NOT EXISTS pm_reg TEXT;

COMMIT;