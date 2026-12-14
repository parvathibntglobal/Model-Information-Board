BEGIN;

-- Add a boolean flag to track whether a channel has been handled in the suggestions queue
ALTER TABLE channels
ADD COLUMN IF NOT EXISTS is_suggested BOOLEAN NOT NULL DEFAULT FALSE;

-- Helpful indexes for common filters
CREATE INDEX IF NOT EXISTS idx_channels_is_suggested ON channels (is_suggested);
CREATE INDEX IF NOT EXISTS idx_channels_suggest_subscribed ON channels (is_suggested, is_subscribed);

COMMIT;