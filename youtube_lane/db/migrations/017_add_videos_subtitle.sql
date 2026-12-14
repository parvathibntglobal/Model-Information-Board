-- Migration: add 'subtitle' TEXT column to 'videos' table
-- Allows storing aggregated subtitle/merged text per video

BEGIN;

ALTER TABLE videos
    ADD COLUMN IF NOT EXISTS subtitle TEXT;

COMMIT;