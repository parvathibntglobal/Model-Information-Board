-- 025_add_script_to_collections.sql: Add script field to collections
-- Purpose: Store generated podcast script at the collection level.

BEGIN;

ALTER TABLE IF EXISTS collections
    ADD COLUMN IF NOT EXISTS script TEXT;

COMMIT;
BEGIN;

ALTER TABLE IF EXISTS collections
    ADD COLUMN IF NOT EXISTS podcast_url TEXT;

COMMIT;