-- Migration 022: Add 'script' column to video_texts

BEGIN;

ALTER TABLE IF EXISTS video_texts
    ADD COLUMN IF NOT EXISTS script TEXT;

COMMIT;