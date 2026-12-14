-- Migration 037: Add summary column to podcast_super_topics table
-- This adds a TEXT column for super-topic summaries from LLM consolidation output.
-- Idempotent ALTER.

BEGIN;

ALTER TABLE podcast_super_topics
ADD COLUMN IF NOT EXISTS summary TEXT;

COMMIT;