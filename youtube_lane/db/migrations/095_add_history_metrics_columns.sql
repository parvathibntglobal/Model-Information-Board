-- Migration: 095_add_history_metrics_columns.sql
-- Persist precomputed history metrics on channels for admin/dashboard performance

-- Total (all videos in DB for the channel)
ALTER TABLE channels ADD COLUMN IF NOT EXISTS history_total_videos_count INTEGER;
ALTER TABLE channels ADD COLUMN IF NOT EXISTS history_total_positive_count INTEGER;
ALTER TABLE channels ADD COLUMN IF NOT EXISTS history_total_positive_ratio NUMERIC(6,4);
ALTER TABLE channels ADD COLUMN IF NOT EXISTS history_total_ai_count INTEGER;
ALTER TABLE channels ADD COLUMN IF NOT EXISTS history_total_non_ai_count INTEGER;
ALTER TABLE channels ADD COLUMN IF NOT EXISTS history_total_ai_views BIGINT;
ALTER TABLE channels ADD COLUMN IF NOT EXISTS history_total_positive_views BIGINT;

-- History subset (videos included in history collection)
ALTER TABLE channels ADD COLUMN IF NOT EXISTS history_videos_count INTEGER;
ALTER TABLE channels ADD COLUMN IF NOT EXISTS history_positive_count INTEGER;
ALTER TABLE channels ADD COLUMN IF NOT EXISTS history_positive_ratio NUMERIC(6,4);
ALTER TABLE channels ADD COLUMN IF NOT EXISTS history_ai_count INTEGER;
ALTER TABLE channels ADD COLUMN IF NOT EXISTS history_non_ai_count INTEGER;
ALTER TABLE channels ADD COLUMN IF NOT EXISTS history_ai_views BIGINT;
ALTER TABLE channels ADD COLUMN IF NOT EXISTS history_positive_views BIGINT;
ALTER TABLE channels ADD COLUMN IF NOT EXISTS history_ai_ratio NUMERIC(6,4);

COMMENT ON COLUMN channels.history_total_videos_count IS 'Total videos for channel (all sources)';
COMMENT ON COLUMN channels.history_total_positive_count IS 'Count of positive-status videos (excluding NEW, SKIPPED, REJECTED)';
COMMENT ON COLUMN channels.history_total_positive_ratio IS 'Positive / Total ratio for all videos';
COMMENT ON COLUMN channels.history_total_ai_count IS 'AI-related count among all videos (COALESCE(is_ai_related, positive-status))';
COMMENT ON COLUMN channels.history_total_non_ai_count IS 'Non-AI-related count among all videos';
COMMENT ON COLUMN channels.history_total_ai_views IS 'Total view_count across AI-related videos (all videos)';
COMMENT ON COLUMN channels.history_total_positive_views IS 'Total view_count across positive-status videos (all videos)';

COMMENT ON COLUMN channels.history_videos_count IS 'Videos in history subset (in_history_collection or in channel_history_run_items)';
COMMENT ON COLUMN channels.history_positive_count IS 'Positive-status count within history subset';
COMMENT ON COLUMN channels.history_positive_ratio IS 'Positive / History ratio';
COMMENT ON COLUMN channels.history_ai_count IS 'AI-related count within history subset';
COMMENT ON COLUMN channels.history_non_ai_count IS 'Non-AI-related count within history subset';
COMMENT ON COLUMN channels.history_ai_views IS 'Total views across AI-related videos in history subset';
COMMENT ON COLUMN channels.history_positive_views IS 'Total views across positive-status videos in history subset';
COMMENT ON COLUMN channels.history_ai_ratio IS 'AI-related / History ratio';

