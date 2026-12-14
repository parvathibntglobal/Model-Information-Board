-- Seed AI_FILTERED into lookup table video_statuses and ensure enum value exists
-- Idempotent and safe to re-run

BEGIN;

-- Ensure enum value exists (in case 070 wasn't applied or order differs)
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1
    FROM pg_type t
    JOIN pg_enum e ON t.oid = e.enumtypid
    WHERE t.typname = 'video_status'
      AND e.enumlabel = 'AI_FILTERED'
  ) THEN
    ALTER TYPE video_status ADD VALUE IF NOT EXISTS 'AI_FILTERED';
  END IF;
END
$$;

-- Seed into lookup table for FK (videos.status -> video_statuses.status)
INSERT INTO video_statuses (status, description)
SELECT 'AI_FILTERED'::video_status, 'AI filtered videos from YouTube - pending confirmation'
WHERE NOT EXISTS (SELECT 1 FROM video_statuses WHERE status = 'AI_FILTERED');

COMMIT;