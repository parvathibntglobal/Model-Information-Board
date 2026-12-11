-- 158_add_multi_signal_scoring.sql
-- Adds multi-signal importance scoring columns to the videos table.
-- These columns support the composite importance scorer that combines
-- AI relevance, virality, user interests, breaking news, channel trust,
-- sentiment, and content velocity into a single importance score.

BEGIN;

-- Core scoring columns
ALTER TABLE videos ADD COLUMN IF NOT EXISTS importance_score NUMERIC;
ALTER TABLE videos ADD COLUMN IF NOT EXISTS virality_score NUMERIC;
ALTER TABLE videos ADD COLUMN IF NOT EXISTS user_interest_score NUMERIC;
ALTER TABLE videos ADD COLUMN IF NOT EXISTS importance_breakdown JSONB;

-- Index for transcription queue priority ordering
CREATE INDEX IF NOT EXISTS idx_videos_importance_score
    ON videos(importance_score DESC NULLS LAST)
    WHERE status IN ('SELECTED', 'AI_FILTERED');

-- Index for quick lookup of unscored videos
CREATE INDEX IF NOT EXISTS idx_videos_importance_null
    ON videos(created_at DESC)
    WHERE importance_score IS NULL AND status IN ('NEW', 'SELECTED', 'AI_FILTERED', 'SKIPPED');

COMMIT;
