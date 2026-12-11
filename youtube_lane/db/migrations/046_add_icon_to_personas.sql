-- Migration 046: Add icon column to personas table

BEGIN;

ALTER TABLE personas ADD COLUMN IF NOT EXISTS icon TEXT;

COMMIT;