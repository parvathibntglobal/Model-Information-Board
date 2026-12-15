-- 088_add_comments_to_videos.sql
-- Adds comments_json column to store fetched comments from RapidAPI

BEGIN;

ALTER TABLE videos 
ADD COLUMN IF NOT EXISTS comments_json JSONB DEFAULT NULL;

COMMIT;