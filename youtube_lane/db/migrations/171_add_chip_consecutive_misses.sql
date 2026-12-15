-- Migration 171: Add consecutive_misses + miss_threshold to chip_collection_config.
--
-- Why: a single transient YouTube layout glitch (chip not in the filter bar at the
-- moment we queried it) currently auto-disables the chip permanently via
-- _handle_chip_missing. Verified empirically on 2026-05-05: same chip flipped
-- between chip_missing and success across two runs 8 minutes apart. We now require
-- N consecutive misses before flipping enabled=false; any success resets the
-- counter.

BEGIN;

ALTER TABLE chip_collection_config
  ADD COLUMN IF NOT EXISTS consecutive_misses INTEGER NOT NULL DEFAULT 0
    CHECK (consecutive_misses >= 0),
  ADD COLUMN IF NOT EXISTS miss_threshold     INTEGER NOT NULL DEFAULT 3
    CHECK (miss_threshold >= 1);

COMMENT ON COLUMN chip_collection_config.consecutive_misses IS
  'Count of consecutive chip_missing outcomes since the last success. '
  'Reset to 0 by _update_run_success; incremented by _handle_chip_missing.';

COMMENT ON COLUMN chip_collection_config.miss_threshold IS
  'When consecutive_misses reaches this value, the chip is auto-disabled. '
  'Default 3 — protects against single transient YouTube layout glitches.';

COMMIT;
