-- 078_create_home_feed_chip_catalog.sql
-- Purpose: Maintain a unique catalog of visible Home feed chip names across runs.
-- Stores only distinct chip labels as TEXT; subsequent runs insert-only new chips.

CREATE TABLE IF NOT EXISTS home_feed_chip_catalog (
  chip TEXT PRIMARY KEY,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Ensure case-insensitive uniqueness as well (so 'AI' and 'ai' are treated the same)
CREATE UNIQUE INDEX IF NOT EXISTS ux_home_feed_chip_catalog_chip_ci
  ON home_feed_chip_catalog ((LOWER(chip)));

