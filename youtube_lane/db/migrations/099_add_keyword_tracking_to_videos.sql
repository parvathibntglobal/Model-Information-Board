-- Migration 099: Add keyword tracking columns to videos
-- Addresses: A5 (matched_keywords), A6 (keyword_relevance_score)

BEGIN;

ALTER TABLE videos
  ADD COLUMN IF NOT EXISTS matched_keywords JSONB,
  ADD COLUMN IF NOT EXISTS keyword_relevance_score NUMERIC(3,1);

-- GIN index enables fast JSONB containment queries (@>) used for target_daily_count enforcement
CREATE INDEX IF NOT EXISTS idx_videos_matched_keywords_gin
  ON videos USING gin (matched_keywords)
  WHERE matched_keywords IS NOT NULL;

COMMENT ON COLUMN videos.matched_keywords IS
  'JSONB array of keyword match entries that caused this video to be collected, '
  'e.g. [{"term": "LLM training data", "weight": 3.0, "priority": "primary"}]. '
  'Accumulated across multiple runs (merged, not overwritten).';

COMMENT ON COLUMN videos.keyword_relevance_score IS
  'LLM-assigned relevance score (1–10) tied to the keyword that retrieved this video. '
  'Enables per-keyword yield analytics.';

COMMIT;
