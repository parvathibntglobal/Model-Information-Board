BEGIN;

-- Add a dedicated column to store LLM-provided selection reasons.
-- This enables persistence of select_reason coming from the home selection agent.
ALTER TABLE public.videos
    ADD COLUMN IF NOT EXISTS reason TEXT;

COMMENT ON COLUMN public.videos.reason IS 'LLM-provided reason for selecting a video (select_reason).';

COMMIT;