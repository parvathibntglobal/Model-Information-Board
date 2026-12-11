-- Migration 047: Add video_id column to video_topic_segments and backfill
BEGIN;

-- Add column
ALTER TABLE video_topic_segments
ADD COLUMN IF NOT EXISTS video_id VARCHAR(11);

-- Backfill from topics
UPDATE video_topic_segments vts
SET video_id = t.yt_video_id
FROM topics t
WHERE vts.topic_id = t.topic_id
  AND (vts.video_id IS NULL OR vts.video_id = '');

-- Add FK constraint if not exists
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'fk_vts_video'
    ) THEN
        ALTER TABLE video_topic_segments
        ADD CONSTRAINT fk_vts_video
        FOREIGN KEY (video_id)
        REFERENCES videos (yt_video_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE;
    END IF;
END$$;

-- Index
CREATE INDEX IF NOT EXISTS idx_vts_video_id ON video_topic_segments (video_id);

-- Optionally enforce NOT NULL if possible
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM video_topic_segments WHERE video_id IS NULL OR video_id = '') THEN
        BEGIN
            ALTER TABLE video_topic_segments ALTER COLUMN video_id SET NOT NULL;
        EXCEPTION WHEN others THEN
            -- ignore if cannot set NOT NULL yet
            NULL;
        END;
    END IF;
END$$;

COMMIT;