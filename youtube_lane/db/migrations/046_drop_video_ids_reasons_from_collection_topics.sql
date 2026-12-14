-- Drop unused video-related columns from collection_topics after removing videoIds/videoReasons from topic planning
ALTER TABLE collection_topics
DROP COLUMN IF EXISTS video_ids,
DROP COLUMN IF EXISTS video_reasons;