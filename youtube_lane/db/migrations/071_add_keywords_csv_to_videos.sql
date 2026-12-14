-- Migration: 071_add_keywords_csv_to_videos.sql
-- Adds a normalized CSV keywords field to videos for RapidAPI enrichment.
-- This works with the dynamic updater added in [HomeRecommendationsCollector._enrich_with_rapidapi_metadata()](src/home_recommendations_collector.py:481).

BEGIN;

ALTER TABLE public.videos
  ADD COLUMN IF NOT EXISTS keywords_csv TEXT;

COMMENT ON COLUMN public.videos.keywords_csv IS 'Comma-separated keywords derived from RapidAPI payload (normalized, de-duped, hashtags stripped)';

-- Optional: enable fast substring queries with pg_trgm (requires extension). Uncomment if desired.
-- CREATE EXTENSION IF NOT EXISTS pg_trgm;
-- CREATE INDEX IF NOT EXISTS idx_videos_keywords_csv_trgm ON public.videos USING gin (keywords_csv gin_trgm_ops);

COMMIT;