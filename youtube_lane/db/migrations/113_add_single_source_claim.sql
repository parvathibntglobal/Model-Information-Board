-- Migration 113: Add source-diversity columns to topics
-- Addresses:
--   T3-10 — dual-source requirement flag (Audit §8)
--   T4-6  — source diversity tracking per topic
-- single_source_claim: TRUE when only one channel produced this topic title.
-- source_channel_count: total distinct channels that have produced this topic title.
-- Both refreshed weekly by refresh_source_diversity_flags() in keyword_performance_cron.

BEGIN;

ALTER TABLE topics
  ADD COLUMN IF NOT EXISTS single_source_claim BOOLEAN NOT NULL DEFAULT TRUE,
  ADD COLUMN IF NOT EXISTS source_channel_count INTEGER NOT NULL DEFAULT 1;

-- Partial index for fast lookup of uncorroborated topics
CREATE INDEX IF NOT EXISTS idx_topics_single_source
  ON topics (single_source_claim)
  WHERE single_source_claim = TRUE;

COMMENT ON COLUMN topics.single_source_claim IS
  'TRUE when this topic title has only been observed in videos from a single channel. '
  'Set to FALSE by refresh_source_diversity_flags() in keyword_performance_cron '
  'when the same topic title appears in videos from 2+ distinct channels. '
  'Single-source topics should carry lower confidence in synthesis queries (Audit §8, T3-10).';

COMMENT ON COLUMN topics.source_channel_count IS
  'Number of distinct channels that have produced a topic with this exact title. '
  'Refreshed weekly. source_channel_count <= 2 is considered low-diversity (T4-6).';

COMMIT;
