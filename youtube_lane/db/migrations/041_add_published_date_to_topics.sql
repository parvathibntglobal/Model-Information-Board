-- Migration 041: Add published_at to topics table, populated from videos.published_at

BEGIN;

-- Add the column if it doesn't exist
ALTER TABLE topics 
ADD COLUMN IF NOT EXISTS published_at TIMESTAMPTZ;

-- Populate existing topics with the corresponding video's published_at
UPDATE topics 
SET published_at = v.published_at 
FROM videos v 
WHERE topics.yt_video_id = v.yt_video_id 
  AND topics.published_at IS NULL;

-- Optional: Add index for queries on published_at
CREATE INDEX IF NOT EXISTS idx_topics_published_at ON topics (published_at);

COMMIT;