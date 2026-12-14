-- 063_add_target_daily_count_to_relevance_keywords.sql
-- Adds a per-keyword target count for daily keyword-based selection.

BEGIN;

-- 1) Add target_daily_count column (per-keyword selection target)
ALTER TABLE relevance_keywords
    ADD COLUMN IF NOT EXISTS target_daily_count INTEGER NOT NULL DEFAULT 5;

-- 2) Optional helpful index for admin listing/filtering (not strictly required)
CREATE INDEX IF NOT EXISTS idx_relevance_keywords_target_daily_count
  ON relevance_keywords (target_daily_count);

COMMIT;