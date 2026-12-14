-- Migration: 016_add_channel_profile_columns.sql
-- Adds handle, thumbnail_url, description, subscribers_text to channels table

BEGIN;

ALTER TABLE channels
    ADD COLUMN IF NOT EXISTS handle TEXT,
    ADD COLUMN IF NOT EXISTS thumbnail_url TEXT,
    ADD COLUMN IF NOT EXISTS description TEXT,
    ADD COLUMN IF NOT EXISTS subscribers_text TEXT;

-- Index for quick handle lookups
CREATE INDEX IF NOT EXISTS idx_channels_handle ON channels (handle);
-- Optional: search by subscribers_text if needed
CREATE INDEX IF NOT EXISTS idx_channels_subscribers_text ON channels (subscribers_text);

COMMIT;