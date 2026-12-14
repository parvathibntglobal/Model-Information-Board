-- Migration 167: Create chip_collection_config + chip_rotation_runs tables for the
-- parameterized chip rotation system. Replaces hardcoded AI-filtered and New-to-You
-- collectors with a single config-driven rotation.

BEGIN;

-- ----------------------------------------------------------------------------
-- Table 1: chip_collection_config
--   Drives which chips the rotation job picks and how often.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS chip_collection_config (
  chip_label       TEXT        PRIMARY KEY,
  feed_type        TEXT        NOT NULL,
  video_tag        TEXT        NOT NULL,
  daily_runs       INTEGER     NOT NULL DEFAULT 1 CHECK (daily_runs >= 0),
  enabled          BOOLEAN     NOT NULL DEFAULT TRUE,
  last_run_at      TIMESTAMPTZ,
  last_run_status  TEXT,
  total_runs       INTEGER     NOT NULL DEFAULT 0,
  notes            TEXT,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Case-insensitive uniqueness for chip_label (PK is case-sensitive on its own).
CREATE UNIQUE INDEX IF NOT EXISTS ux_chip_collection_config_label_ci
  ON chip_collection_config (LOWER(chip_label));

-- Case-insensitive uniqueness for feed_type — each feed/surface constant must be unique.
CREATE UNIQUE INDEX IF NOT EXISTS ux_chip_collection_config_feed_type_ci
  ON chip_collection_config (LOWER(feed_type));

-- Partial index for the rotation job's most common query: enabled chips only.
CREATE INDEX IF NOT EXISTS idx_chip_collection_config_enabled
  ON chip_collection_config (enabled)
  WHERE enabled = TRUE;

COMMENT ON TABLE chip_collection_config IS
  'Config-driven chip rotation. Each row represents a YouTube filter-bar chip '
  '(e.g. "AI", "New to you") that the rotation job picks up to run a collection '
  'pass against. Replaces the previously hardcoded AI-filtered and New-to-You collectors.';

COMMENT ON COLUMN chip_collection_config.chip_label IS
  'Human-readable chip label as it appears on YouTube''s filter bar (e.g. "AI", "New to you").';

COMMENT ON COLUMN chip_collection_config.feed_type IS
  'FEED_TYPE/SURFACE constant used by the collector (e.g. AI_FILTERED, NEW_TO_YOU).';

COMMENT ON COLUMN chip_collection_config.video_tag IS
  'Tag applied to videos newly inserted from this surface (e.g. AI_FILTERED_FEED).';

COMMENT ON COLUMN chip_collection_config.daily_runs IS
  'How many times per day the rotation should run this chip. 0 effectively pauses it.';

COMMENT ON COLUMN chip_collection_config.enabled IS
  'When FALSE the rotation skips this chip regardless of daily_runs.';

COMMENT ON COLUMN chip_collection_config.last_run_at IS
  'Timestamp of the most recent rotation pick for this chip (any status).';

COMMENT ON COLUMN chip_collection_config.last_run_status IS
  'Outcome of last rotation pick: success | failed | skipped | blocked. No CHECK — kept open.';

COMMENT ON COLUMN chip_collection_config.total_runs IS
  'Lifetime count of rotation picks for this chip across all statuses.';

-- Seed today's cadence so behavior is preserved at deploy time.
INSERT INTO chip_collection_config (chip_label, feed_type, video_tag, daily_runs, enabled) VALUES
  ('AI',          'AI_FILTERED', 'AI_FILTERED_FEED', 6, TRUE),
  ('New to you',  'NEW_TO_YOU',  'NEW_TO_YOU_FEED',  2, TRUE)
ON CONFLICT (chip_label) DO NOTHING;


-- ----------------------------------------------------------------------------
-- Table 2: chip_rotation_runs
--   Log of every rotation pick — one row per attempted run. Powers daily
--   bucket counts, observability, and retry/backoff decisions.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS chip_rotation_runs (
  id               BIGSERIAL   PRIMARY KEY,
  chip_label       TEXT        NOT NULL
                                REFERENCES chip_collection_config(chip_label)
                                ON UPDATE CASCADE ON DELETE CASCADE,
  scheduled_at     TIMESTAMPTZ NOT NULL,
  started_at       TIMESTAMPTZ,
  finished_at      TIMESTAMPTZ,
  status           TEXT        NOT NULL DEFAULT 'pending',
  error            TEXT,
  videos_collected INTEGER     DEFAULT 0,
  notes            TEXT
);

-- Recent runs per chip (for "what happened last for chip X?" lookups).
CREATE INDEX IF NOT EXISTS idx_chip_rotation_runs_chip
  ON chip_rotation_runs (chip_label, scheduled_at DESC);

-- Filter by status across all chips (e.g. find all failed runs today).
CREATE INDEX IF NOT EXISTS idx_chip_rotation_runs_status
  ON chip_rotation_runs (status, scheduled_at DESC);

-- Helps day-bucket COUNT queries that drive "have we hit daily_runs yet?" decisions.
CREATE INDEX IF NOT EXISTS idx_chip_rotation_runs_today
  ON chip_rotation_runs (scheduled_at);

COMMENT ON TABLE chip_rotation_runs IS
  'Per-run audit log for the chip rotation job. One row per attempted pick. '
  'Used for daily-bucket counts, observability, and post-mortem debugging.';

COMMENT ON COLUMN chip_rotation_runs.chip_label IS
  'FK into chip_collection_config — cascades on label rename and on delete.';

COMMENT ON COLUMN chip_rotation_runs.scheduled_at IS
  'When the rotation decided to pick this chip (the "logical" run timestamp).';

COMMENT ON COLUMN chip_rotation_runs.started_at IS
  'When the collector actually began executing — NULL until the run starts.';

COMMENT ON COLUMN chip_rotation_runs.finished_at IS
  'When the collector finished (success or failure). NULL while running.';

COMMENT ON COLUMN chip_rotation_runs.status IS
  'Lifecycle: pending | running | success | failed | skipped | blocked.';

COMMENT ON COLUMN chip_rotation_runs.error IS
  'Error message / traceback excerpt if status = failed.';

COMMENT ON COLUMN chip_rotation_runs.videos_collected IS
  'Count of videos newly inserted by this run (0 if none / failed).';

COMMIT;
