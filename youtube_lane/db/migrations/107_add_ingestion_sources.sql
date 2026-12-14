-- Migration 107: Add ingestion_sources JSONB to videos
-- Addresses: T2-4 — record all surfaces that found the same video
-- Audit §12: tracks which collectors (home_feed, keyword_search, subscription, rapidapi, etc.)
-- independently discovered a given video to detect echo-chamber effects.

BEGIN;

ALTER TABLE videos
  ADD COLUMN IF NOT EXISTS ingestion_sources JSONB;

-- GIN index for querying videos found by a specific source
CREATE INDEX IF NOT EXISTS idx_videos_ingestion_sources
  ON videos USING GIN (ingestion_sources)
  WHERE ingestion_sources IS NOT NULL;

COMMENT ON COLUMN videos.ingestion_sources IS
  'Array of source objects describing each surface that independently discovered this video. '
  'Example: [{"source": "keyword_search", "term": "diffusion models", "ts": "2026-03-03T10:00:00Z"}, '
  '{"source": "home_feed", "run_id": "abc123", "ts": "2026-03-03T12:30:00Z"}]. '
  'Used for source-diversity analytics and echo-chamber detection (Audit §12, T4-7).';

COMMIT;
