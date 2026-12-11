-- Migration 042: Add source_id column to podcast_super_topics table
-- Adds source_id (TEXT) to track the originating session_id or collection_id for super-topics.
-- Idempotent ALTER with no default to allow NULL for existing rows if needed.
-- Existing rows can be backfilled manually if required.

BEGIN;

ALTER TABLE podcast_super_topics
ADD COLUMN IF NOT EXISTS source_id TEXT;

COMMIT;