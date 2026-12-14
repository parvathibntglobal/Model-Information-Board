-- Migration 044: Drop tags and personas columns from podcast_super_topics table
-- Removes enrichment columns no longer needed: tags (JSONB), personas (JSONB).
-- Keeps combined_summary as it's still used.

BEGIN;

-- Drop tags column
ALTER TABLE podcast_super_topics
DROP COLUMN IF EXISTS tags;

-- Drop personas column
ALTER TABLE podcast_super_topics
DROP COLUMN IF EXISTS personas;

COMMIT;