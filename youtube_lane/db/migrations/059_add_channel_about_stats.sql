-- Migration: 059_add_channel_about_stats.sql
-- Adds videos_count, total_views, joined_date to channels so we can persist scraped About details
BEGIN;

ALTER TABLE channels
    ADD COLUMN IF NOT EXISTS videos_count INT,
    ADD COLUMN IF NOT EXISTS total_views BIGINT,
    ADD COLUMN IF NOT EXISTS joined_date DATE;

-- Optional helpful indexes
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_indexes WHERE tablename = 'channels' AND indexname = 'idx_channels_total_views'
    ) THEN
        CREATE INDEX idx_channels_total_views ON channels (total_views);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_indexes WHERE tablename = 'channels' AND indexname = 'idx_channels_videos_count'
    ) THEN
        CREATE INDEX idx_channels_videos_count ON channels (videos_count);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_indexes WHERE tablename = 'channels' AND indexname = 'idx_channels_joined_date'
    ) THEN
        CREATE INDEX idx_channels_joined_date ON channels (joined_date);
    END IF;
END $$;

COMMIT;