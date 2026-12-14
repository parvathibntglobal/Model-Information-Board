BEGIN;

-- Add a column to store the LLM-provided sentence explaining WHY the relevance_score was assigned.
-- This stores the per-video "rationale" returned by the home selection LLM.
ALTER TABLE public.videos
    ADD COLUMN IF NOT EXISTS relevance_rationale TEXT;

COMMENT ON COLUMN public.videos.relevance_rationale IS 'LLM-provided one-sentence rationale justifying the relevance_score for AI relevance.';

COMMIT;