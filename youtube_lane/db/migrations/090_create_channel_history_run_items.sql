-- Migration: 090_create_channel_history_run_items.sql
-- Creates channel_history_run_items table for tracking channel history collection runs
-- Per docs/ai_video_sampling_channel_classification_logic.md Section 9.4

BEGIN;

-- Create mapping table for channel history collection runs (similar to home_run_items)
CREATE TABLE IF NOT EXISTS channel_history_run_items (
    id BIGSERIAL PRIMARY KEY,
    run_id BIGINT NOT NULL,                                    -- Reference to ingestion_runs.id
    yt_video_id TEXT NOT NULL,                                 -- YouTube video id
    yt_channel_id TEXT NOT NULL,                               -- YouTube channel id
    surface TEXT NOT NULL DEFAULT 'HISTORY_COLLECTION',       -- Surface type for this collection
    rank_position INT,                                         -- Position in the sampled videos for the channel
    collected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),          -- When this video was collected
    context JSONB,                                             -- Optional metadata (sampled_for_ai_classification, etc.)
    
    -- Foreign key constraints
    CONSTRAINT channel_history_run_items_run_fk 
        FOREIGN KEY (run_id) REFERENCES ingestion_runs (id) ON DELETE CASCADE,
    CONSTRAINT channel_history_run_items_video_fk 
        FOREIGN KEY (yt_video_id) REFERENCES videos (yt_video_id) ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT channel_history_run_items_channel_fk 
        FOREIGN KEY (yt_channel_id) REFERENCES channels (yt_channel_id) ON UPDATE CASCADE
);

-- Prevent duplicates within the same run
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1
    FROM   pg_constraint
    WHERE  conname = 'channel_history_run_items_run_vid_uk'
  ) THEN
    ALTER TABLE channel_history_run_items
      ADD CONSTRAINT channel_history_run_items_run_vid_uk UNIQUE (run_id, yt_video_id);
  END IF;
END$$;

-- Indexes for efficient queries
CREATE INDEX IF NOT EXISTS ix_channel_history_run_items_vid ON channel_history_run_items (yt_video_id);
CREATE INDEX IF NOT EXISTS ix_channel_history_run_items_run ON channel_history_run_items (run_id);
CREATE INDEX IF NOT EXISTS ix_channel_history_run_items_channel ON channel_history_run_items (yt_channel_id);
CREATE INDEX IF NOT EXISTS ix_channel_history_run_items_collected_at ON channel_history_run_items (collected_at DESC);
CREATE INDEX IF NOT EXISTS ix_channel_history_run_items_surface ON channel_history_run_items (surface);

-- Comments for documentation
COMMENT ON TABLE channel_history_run_items IS 'Mapping table tracking videos collected during channel history sampling runs for AI classification';
COMMENT ON COLUMN channel_history_run_items.run_id IS 'Reference to the ingestion run that collected this video';
COMMENT ON COLUMN channel_history_run_items.surface IS 'Collection surface type - HISTORY_COLLECTION for channel history sampling';
COMMENT ON COLUMN channel_history_run_items.rank_position IS 'Position/rank within the channel sample (ordered by published_at DESC, view_count DESC)';
COMMENT ON COLUMN channel_history_run_items.context IS 'JSON metadata like sampled_for_ai_classification flag, quota info, etc.';

COMMIT;