-- Migration 170: Add auto_select_new flag to chip_collection_config.
-- Decouples the AI_FILTERED-style "auto-select all new videos" behavior from the
-- literal SURFACE='AI_FILTERED' check so any chip can opt into the bulk-stamp flow.

BEGIN;

ALTER TABLE chip_collection_config
  ADD COLUMN IF NOT EXISTS auto_select_new BOOLEAN NOT NULL DEFAULT FALSE;

COMMENT ON COLUMN chip_collection_config.auto_select_new IS
  'When TRUE the chip uses the AI_FILTERED-style auto-select flow: every NEW '
  'video is bulk-stamped SELECTED (status=AI_FILTERED, video_tag applied) '
  'without per-video LLM scoring. When FALSE the chip uses the NEW_TO_YOU-style '
  'deferred LLM flow via run_home_selection_agent. Seeded TRUE for the AI chip '
  'to preserve existing behavior; defaults FALSE for all other chips.';

-- Backfill: the AI chip (and any future row with feed_type='AI_FILTERED') has
-- always used the auto-select path. Mirror that into the new flag so existing
-- rows behave identically after the column is added.
UPDATE chip_collection_config
SET auto_select_new = TRUE
WHERE LOWER(chip_label) = 'ai'
   OR UPPER(feed_type) = 'AI_FILTERED';

COMMIT;
