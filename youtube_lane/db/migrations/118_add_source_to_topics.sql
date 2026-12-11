-- Migration 118: Add source column to topics table
-- Tracks where a topic originated from (youtube, ai_pis, etc.)

ALTER TABLE topics
    ADD COLUMN IF NOT EXISTS source VARCHAR(30) DEFAULT 'youtube';

COMMENT ON COLUMN topics.source IS
    'Origin of the topic: youtube (from video transcription), ai_pis (from super-topic consolidation)';

-- Backfill existing rows
UPDATE topics SET source = 'youtube' WHERE source IS NULL;

-- Index for filtering by source
CREATE INDEX IF NOT EXISTS idx_topics_source ON topics (source);
