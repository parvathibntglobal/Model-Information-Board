-- Migration: 089_add_ai_classification_to_videos.sql
-- Adds AI classification fields to videos table for channel history collection and analysis
-- Per docs/ai_video_sampling_channel_classification_logic.md Section 5

BEGIN;

-- Add AI classification columns to videos table
ALTER TABLE videos 
    ADD COLUMN IF NOT EXISTS is_ai_related BOOLEAN,
    ADD COLUMN IF NOT EXISTS ai_classified_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS ai_classification_source TEXT; -- 'keyword' | 'llm'

-- Add comments for clarity
COMMENT ON COLUMN videos.is_ai_related IS 'Boolean flag indicating if video is classified as AI-related content';
COMMENT ON COLUMN videos.ai_classified_at IS 'Timestamp when AI classification was performed';
COMMENT ON COLUMN videos.ai_classification_source IS 'Source of AI classification: keyword (heuristic) or llm (agent-based)';

-- Add index for AI classification queries
CREATE INDEX IF NOT EXISTS idx_videos_ai_classification ON videos (is_ai_related) WHERE is_ai_related IS NOT NULL;

-- Add partial index for AI-related videos with view counts (for metrics)
CREATE INDEX IF NOT EXISTS idx_videos_ai_related_views ON videos (yt_channel_id, view_count) WHERE is_ai_related = true;

COMMIT;