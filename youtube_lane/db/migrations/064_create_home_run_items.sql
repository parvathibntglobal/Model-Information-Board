-- Migration 064: Analytics mapping table for Home runs + LLM relevance score on videos
-- Notes:
--  - Logs all collected items per run in home_run_items (no duplication in existing tables)
--  - Stores LLM relevance score on the canonical videos row (not in the log/mapping table)
--  - Status and skip_reason continue to live on videos (existing schema)

BEGIN;

-- 1) Mapping table: one row per (run_id, yt_video_id)
--    Used for analytics: repeated counts per run, runs-per-video coverage, etc.
CREATE TABLE IF NOT EXISTS home_run_items (
  id               BIGSERIAL PRIMARY KEY,
  run_id           UUID                NOT NULL,         -- ingestion job/run id
  yt_video_id      TEXT                NOT NULL,         -- YouTube video id
  surface          TEXT                NOT NULL DEFAULT 'HOME',
  rank_position    INTEGER             NULL,             -- position in the run
  is_short         BOOLEAN             NOT NULL DEFAULT FALSE,
  collected_at     TIMESTAMPTZ         NOT NULL DEFAULT NOW(),
  context          JSONB               NULL              -- optional minimal metadata/debug
);

-- Prevent duplicates within the same run
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1
    FROM   pg_constraint
    WHERE  conname = 'home_run_items_run_vid_uk'
  ) THEN
    ALTER TABLE home_run_items
      ADD CONSTRAINT home_run_items_run_vid_uk UNIQUE (run_id, yt_video_id);
  END IF;
END$$;

-- Indexes to support analytics queries
CREATE INDEX IF NOT EXISTS ix_home_run_items_vid ON home_run_items (yt_video_id);
CREATE INDEX IF NOT EXISTS ix_home_run_items_run ON home_run_items (run_id);
CREATE INDEX IF NOT EXISTS ix_home_run_items_collected_at ON home_run_items (collected_at DESC);

-- Optional, if you frequently filter by surface:
-- CREATE INDEX IF NOT EXISTS ix_home_run_items_surface ON home_run_items (surface);

-- 2) Add LLM relevance score to videos (canonical location)
--    Score scale: 0..1 float (NUMERIC); populated by selection agent when decisions are applied.
ALTER TABLE videos
  ADD COLUMN IF NOT EXISTS relevance_score NUMERIC NULL;

-- Optional index for dashboards/analytics
CREATE INDEX IF NOT EXISTS ix_videos_relevance_score ON videos (relevance_score);

COMMIT;