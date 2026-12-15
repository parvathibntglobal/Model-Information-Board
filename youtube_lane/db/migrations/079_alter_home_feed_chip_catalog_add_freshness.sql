-- 079_alter_home_feed_chip_catalog_add_freshness.sql
-- Purpose: Add freshness metadata to home_feed_chip_catalog so we can know which chips
--          were present in the last run and when each chip label was last seen.

-- Add columns if they do not exist
ALTER TABLE IF EXISTS home_feed_chip_catalog
  ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS present_in_last_run BOOLEAN NOT NULL DEFAULT FALSE;

-- Optional: help queries filter current/last-run chips quickly
CREATE INDEX IF NOT EXISTS ix_home_feed_chip_catalog_present_last_run
  ON home_feed_chip_catalog (present_in_last_run);

-- Note:
-- - Code will set last_seen_at = NOW() for chips seen in each run
-- - Code will set present_in_last_run = TRUE for chips seen in the latest run,
--   and reset previous TRUE rows to FALSE at the start of each update batch
-- - We intentionally keep last_seen_at nullable to avoid backfilling legacy rows

