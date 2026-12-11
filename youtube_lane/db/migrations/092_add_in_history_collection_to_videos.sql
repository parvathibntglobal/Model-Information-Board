-- Add a flag to indicate a video was included in any CHANNEL_HISTORY collection run
-- Safe for repeated application

ALTER TABLE videos
ADD COLUMN IF NOT EXISTS in_history_collection BOOLEAN DEFAULT FALSE;

-- Partial index to speed up filtering by this flag
CREATE INDEX IF NOT EXISTS idx_videos_in_history_collection
  ON videos (in_history_collection)
  WHERE in_history_collection IS TRUE;

