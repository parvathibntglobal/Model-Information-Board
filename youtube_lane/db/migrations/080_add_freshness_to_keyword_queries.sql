-- Migration: Add freshness tracking columns to keyword_queries table
-- Description: Adds last_seen_at and present_in_last_run columns to track
--              keyword queries across monitoring runs, similar to home_feed_chip_catalog

-- Add last_seen_at column to track when each keyword was last seen
ALTER TABLE IF EXISTS keyword_queries
  ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS present_in_last_run BOOLEAN NOT NULL DEFAULT FALSE;

-- Add index for efficient filtering by present_in_last_run
CREATE INDEX IF NOT EXISTS ix_keyword_queries_present_last_run
  ON keyword_queries (present_in_last_run);

-- Add index for efficient sorting by last_seen_at
CREATE INDEX IF NOT EXISTS ix_keyword_queries_last_seen_at
  ON keyword_queries (last_seen_at DESC NULLS LAST);

-- Note:
-- - Code will set last_seen_at = NOW() for keywords seen in each run
-- - Code will set present_in_last_run = TRUE for keywords seen in the latest run,
--   and reset previous TRUE rows to FALSE at the start of each update batch
-- - We intentionally keep last_seen_at nullable to avoid backfilling legacy rows
