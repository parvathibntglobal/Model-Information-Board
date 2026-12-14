-- Migration 165: Covering index for first-seen lookups on home_run_items
-- Context:
--   GET /api/v1/runs uses DISTINCT ON (yt_video_id) ORDER BY collected_at ASC
--   to determine whether a video is "new" or "existing" in a given run.
--   Without a composite index, Postgres scans ix_home_run_items_vid then sorts.
--   This covering index turns the DISTINCT ON into an index-only scan.

CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_home_run_items_vid_collected_run
    ON home_run_items (yt_video_id, collected_at ASC, run_id);
