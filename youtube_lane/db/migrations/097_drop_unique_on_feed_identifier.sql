-- Migration: Drop UNIQUE constraint on newsboard_runs.feed_identifier
-- Rationale: feed_identifier will be a simple semantic tag (e.g., 'newsletter', 'topicselection')
-- and is no longer required to be unique. The primary key 'id' remains the unique identifier.

-- Drop the implicit unique constraint created by the column-level UNIQUE definition
ALTER TABLE newsboard_runs
  DROP CONSTRAINT IF EXISTS newsboard_runs_feed_identifier_key;

-- Optionally, create a non-unique index for lookup performance by feed_identifier
CREATE INDEX IF NOT EXISTS idx_newsboard_runs_feed_identifier
  ON newsboard_runs (feed_identifier);

