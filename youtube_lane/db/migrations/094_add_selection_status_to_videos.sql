-- Migration 094: Add selection_status to videos to preserve AI selection decision
-- Purpose: Keep the original SELECTED/SKIPPED/AI_FILTERED decision even as the
--          main status field advances through pipeline stages (DOWNLOADED, etc.).

-- 1) Add the column if it does not exist (reuse existing enum type video_status)
ALTER TABLE public.videos
    ADD COLUMN IF NOT EXISTS selection_status video_status NULL;

-- 2) Backfill from current status for rows where status reflects a selection decision
UPDATE public.videos
SET selection_status = status
WHERE selection_status IS NULL
  AND status IN ('SELECTED','SKIPPED','AI_FILTERED');

-- 3) Optional: document intent
COMMENT ON COLUMN public.videos.selection_status IS
    'Initial AI selection decision (SELECTED/SKIPPED/AI_FILTERED). Not overwritten by later pipeline stages.';

