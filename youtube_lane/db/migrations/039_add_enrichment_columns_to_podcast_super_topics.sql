-- Migration 039: Add enrichment columns to podcast_super_topics table
-- Adds combined_summary (TEXT), tags (JSONB), personas (JSONB) for super-topic enrichment.
-- Idempotent ALTERs with defaults.

BEGIN;

ALTER TABLE podcast_super_topics
ADD COLUMN IF NOT EXISTS combined_summary TEXT;

ALTER TABLE podcast_super_topics
ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

ALTER TABLE podcast_super_topics
ADD COLUMN IF NOT EXISTS tags JSONB DEFAULT '[]'::JSONB;

ALTER TABLE podcast_super_topics
ADD COLUMN IF NOT EXISTS personas JSONB DEFAULT '[]'::JSONB;

COMMIT;
