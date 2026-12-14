-- THE YOUTUBE LANE'S ADMIN, COPIED FOR THE DEPLOYED ADMIN
-- (PROPOSED 2026-12-14, anooj, feat/lane-admin-on-board; for Parvathi's review).
--
-- Admin -> YouTube lane is the shared space for YouTube and the browser feeds:
-- a dashboard, the videos, channels and articles, the shared browser's state, and
-- what each browser feed collected. Every section read the lane's own API through
-- the dev server's proxy, which the deployed board never has (CLAUDE.md, sixth
-- exception), so the deployed Admin could show none of it.
--
-- `scripts/sync_lane_admin.py`, run on the lane's machine by a person and at the end
-- of each hand-run lane job and browser-feed run, calls the lane's own admin reads
-- (youtube_lane/port/lane_admin.py) and stores each section's answer here, one row
-- per section, replaced on every copy. The board's admin routes (/admin/lane/*,
-- judge/lane_admin_copy.py) read this table only, never the lane, and need a
-- signed-in token. Nothing flows back to the lane.
--
--   section    which admin read the payload is: one of the eight below
--   payload    that read's answer, as JSON, unfiltered (the board filters and
--              pages it as the lane's route would)
--   read_at    when the lane's machine read it; the page says "copied from the
--              lane at ..." from this, so an old copy reads as old
--   copied_at  when it was written here
--
-- POST TEXT FROM THE BROWSER FEEDS IS IN `feed_posts` (anooj, 2026-12-14; CLAUDE.md,
-- the fifth exception's condition 6 as proposed with this change): at most 700
-- characters a post, as the lane's admin shows it, and none for a post whose session
-- is older than the feeds' `retention.clear_text_after_days`. The copy blanks it, and
-- so does the board when it serves an older copy.
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR adding it, immediately
-- after the merge, announced the same day (CLAUDE.md, Conventions). Run twice, it
-- changes nothing. No transaction control here: the runner owns it.

CREATE TABLE IF NOT EXISTS lane_admin_copy (
    section    text PRIMARY KEY CHECK (section IN ('overview', 'videos', 'channels',
                                                  'trust_list', 'articles', 'browser',
                                                  'feeds', 'feed_posts')),
    payload    jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    read_at    timestamptz NOT NULL,
    copied_at  timestamptz NOT NULL DEFAULT now()
);
