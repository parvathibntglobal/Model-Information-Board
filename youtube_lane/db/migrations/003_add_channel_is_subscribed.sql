-- Add is_subscribed column to channels table
BEGIN;
ALTER TABLE channels
    ADD COLUMN IF NOT EXISTS is_subscribed BOOLEAN DEFAULT FALSE NOT NULL;
COMMIT;