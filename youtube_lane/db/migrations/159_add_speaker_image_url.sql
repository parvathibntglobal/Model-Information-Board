-- 159_add_speaker_image_url.sql
-- Adds image_url column to speakers table for speaker photos/avatars.

BEGIN;
ALTER TABLE speakers ADD COLUMN IF NOT EXISTS image_url TEXT;
COMMIT;
