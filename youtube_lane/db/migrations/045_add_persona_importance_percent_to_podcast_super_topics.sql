-- Migration 045: Add persona_importance_percent column to podcast_super_topics
-- Adds smallint 0-100 for persona importance; idempotent.

BEGIN;

ALTER TABLE podcast_super_topics
ADD COLUMN IF NOT EXISTS persona_importance_percent SMALLINT CHECK (persona_importance_percent BETWEEN 0 AND 100);

COMMENT ON COLUMN podcast_super_topics.persona_importance_percent IS 'Importance of this super-topic for the given persona, as a percentage from 0 to 100, based on current trends and topic priority.';

COMMIT;