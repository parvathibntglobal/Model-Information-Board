-- Migration 176: Tiered retry support for the SRT backfill cron.
--
-- Background: the SRT cron currently re-tries every "no srt_path" video in the
-- last 14 days, every hour (24 * 14 = up to 336 attempts per video before it
-- ages out of the lookback). For "no captions ever" videos that's pure waste
-- -- the same /get_transcript call returns "Not Available" every time.
--
-- These two columns let the cron back off attempts on failing videos:
--   - srt_attempt_count: total fetch attempts for this video (incremented
--     even on success so we know what to retry vs let alone).
--   - last_srt_attempt_at: timestamp of the most recent attempt. The cron's
--     candidate query uses this to skip rows whose next-retry-window has not
--     elapsed yet.
--
-- See _select_candidates() in src/jobs/srt_backfill_cron.py for the tiered
-- retry schedule (1h -> 6h -> 24h -> srt_exhausted at 14+ tries).

ALTER TABLE videos
    ADD COLUMN IF NOT EXISTS srt_attempt_count INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS last_srt_attempt_at TIMESTAMPTZ;

-- Index supports the cron's per-tick candidate query: filter on srt_path NULL
-- + (last_srt_attempt_at IS NULL OR < window). The partial index keeps it
-- small (only rows that lack an SRT need consideration).
CREATE INDEX IF NOT EXISTS idx_videos_srt_retry
    ON videos (last_srt_attempt_at, srt_attempt_count)
    WHERE srt_path IS NULL OR srt_path = '';
