-- Migration 167 — Growth tracking for collected videos.
--
-- Goal:
--   Snapshot view/like/comment counts on a recurring schedule so we can compute
--   per-video growth velocity (views_per_hour) and rank momentum.
--
-- Triggered by job:    src/jobs/growth_tracker.py
-- Configured via env:  GROWTH_TRACKER_CRON, GROWTH_HORIZON_DAYS,
--                      GROWTH_TRACKER_MAX_PER_RUN, GROWTH_TRACKER_API
--
-- Idempotent: safe to re-run. Uses IF NOT EXISTS / DO blocks throughout.
--
-- ===========================================================================

BEGIN;

-- 1. Snapshot table -----------------------------------------------------------
CREATE TABLE IF NOT EXISTS video_growth_snapshots (
    id              BIGSERIAL    PRIMARY KEY,
    yt_video_id     TEXT         NOT NULL REFERENCES videos(yt_video_id) ON DELETE CASCADE,
    run_id          BIGINT       REFERENCES ingestion_runs(id) ON DELETE SET NULL,
    captured_at     TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    -- Raw counters at capture time
    view_count      BIGINT,
    like_count      BIGINT,
    comment_count   BIGINT,

    -- Velocity computed against the previous snapshot for this video
    delta_views     BIGINT,
    delta_hours     NUMERIC(10, 4),
    views_per_hour  NUMERIC(14, 2),

    -- Provenance — which API produced these numbers (rapidapi | youtube_data_api)
    source          TEXT,

    UNIQUE (yt_video_id, captured_at)
);

CREATE INDEX IF NOT EXISTS idx_vgs_video_time
    ON video_growth_snapshots (yt_video_id, captured_at DESC);

CREATE INDEX IF NOT EXISTS idx_vgs_recent
    ON video_growth_snapshots (captured_at DESC);

CREATE INDEX IF NOT EXISTS idx_vgs_velocity_recent
    ON video_growth_snapshots (views_per_hour DESC, captured_at DESC)
    WHERE views_per_hour IS NOT NULL;


-- 2. Extend videos table with rollup columns ---------------------------------
ALTER TABLE videos
    ADD COLUMN IF NOT EXISTS latest_views_per_hour     NUMERIC(14, 2),
    ADD COLUMN IF NOT EXISTS latest_growth_captured_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS first_24h_views           BIGINT,
    ADD COLUMN IF NOT EXISTS first_seen_in_collection  TIMESTAMPTZ;

-- Backfill first_seen_in_collection for existing rows from videos.created_at,
-- so the growth tracker can target them on its first run.
UPDATE videos
SET first_seen_in_collection = created_at
WHERE first_seen_in_collection IS NULL
  AND created_at IS NOT NULL;


-- 3. View: top-velocity leaderboard ------------------------------------------
-- Materializing a view keeps the read endpoint trivial.
CREATE OR REPLACE VIEW v_top_velocity AS
SELECT
    v.yt_video_id,
    v.title,
    v.yt_channel_id,
    v.feed_type,
    v.status,
    v.published_at,
    v.first_seen_in_collection,
    v.latest_views_per_hour,
    v.latest_growth_captured_at,
    v.first_24h_views
FROM videos v
WHERE v.latest_views_per_hour IS NOT NULL
  AND v.first_seen_in_collection >= NOW() - INTERVAL '7 days'
ORDER BY v.latest_views_per_hour DESC;


-- 4. Helpful comment for ops audits ------------------------------------------
COMMENT ON TABLE video_growth_snapshots IS
    'Periodic view/like/comment snapshots written by src/jobs/growth_tracker.py. '
    'One row per (video, capture time). views_per_hour is computed against the '
    'previous snapshot for that video.';

COMMIT;
