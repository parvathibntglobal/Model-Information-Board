BEGIN;

ALTER TABLE recommendations
    ADD COLUMN IF NOT EXISTS feed_type TEXT DEFAULT 'UNKNOWN';

UPDATE recommendations
SET feed_type = UPPER(COALESCE(feed_type, surface, 'UNKNOWN'));

ALTER TABLE recommendations
    ALTER COLUMN feed_type SET NOT NULL;

ALTER TABLE videos
    ADD COLUMN IF NOT EXISTS feed_type TEXT DEFAULT 'SUBSCRIPTION';

UPDATE videos
SET feed_type = UPPER(COALESCE(feed_type, 'SUBSCRIPTION'));

ALTER TABLE videos
    ALTER COLUMN feed_type SET NOT NULL;

COMMIT;