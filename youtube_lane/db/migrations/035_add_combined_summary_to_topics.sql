-- Migration 035: Add combined_summary column to topics table
-- This adds a new TEXT column for storing a combined summary from clustering output,
-- alongside detailed_summary. Idempotent ALTER.

BEGIN;

ALTER TABLE topics
ADD COLUMN IF NOT EXISTS combined_summary TEXT;

COMMIT;