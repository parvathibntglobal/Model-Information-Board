-- Add AI_FILTERED to video_status enum for AI-tag filtered runs
-- Safe to re-run; guarded by existence check

BEGIN;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1
    FROM pg_type t
    JOIN pg_enum e ON t.oid = e.enumtypid
    WHERE t.typname = 'video_status'
      AND e.enumlabel = 'AI_FILTERED'
  ) THEN
    -- Place before REJECTED to keep ingestion/selection-adjacent statuses near each other
    ALTER TYPE video_status ADD VALUE 'AI_FILTERED' BEFORE 'REJECTED';
  END IF;
END
$$;

COMMIT;