-- 026_add_podcast_url_to_collections.sql: Add podcast_url field to collections
-- Purpose: Store the generated podcast audio file URL/path at the collection level.

BEGIN;

ALTER TABLE IF EXISTS collections
    ADD COLUMN IF NOT EXISTS podcast_url TEXT;

COMMIT;