-- THE YOUTUBE LANE'S APPROVED VIDEO ARTICLES, COPIED FOR THE PUBLIC PAGE
-- (PROPOSED 2026-12-14, anooj, feat/yt-video-articles-public; for Parvathi's review).
--
-- The lane runs on one machine with its own database and is never reached by the
-- deployed board (tests/test_yt_lane_never_reaches_the_deployed_board.py). A person
-- approves each caption article in the lane; `scripts/sync_yt_video_articles.py`, run
-- by a person on that machine, then copies the APPROVED ones here, and Blogs -> Videos
-- (judge/video_articles.py, /video-articles) shows them. Nothing here is written by
-- the board itself, and nothing flows back to the lane.
--
-- One row per lane article (`article_id` is the lane's video_articles.article_id).
-- A row is WITHDRAWN (`withdrawn_at` set), never deleted, so an address that was
-- public answers "withdrawn" rather than vanishing without a word; the public reads
-- skip withdrawn rows. `withdrawn_reason` says why, and is set exactly when
-- `withdrawn_at` is:
--   lane          the lane no longer approves it
--   superseded    a newer approved article about the same video replaced it
--   not_eligible  its video is no longer one the sync publishes (only videos
--                 found through RapidAPI, #749 review point 3)
--   person        a person withdrew it here (`--withdraw`), e.g. on a creator's
--                 request, with a short reason in `withdrawn_note`; a later sync
--                 never brings such a row back
-- The first three are the sync's, and the next sync brings the row back if the
-- lane offers it again (approved again, the newest again, its video eligible
-- again). Only `person` holds against every sync.
--
-- `yt_channel_id` links the byline to the channel; NULL when the lane has none.
--
-- `categories` is NULL when the lane's category classifier left no answer, and []
-- only when it answered with none (rule 6). `topics` is [] when the lane mapped the
-- video to no system topic.
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR adding it, immediately
-- after the merge, announced the same day (CLAUDE.md, Conventions). Run twice, it
-- changes nothing. No transaction control here: the runner owns it.

CREATE TABLE IF NOT EXISTS yt_video_article (
    article_id          integer PRIMARY KEY,
    yt_video_id         text NOT NULL CHECK (yt_video_id ~ '^[A-Za-z0-9_-]{11}$'),
    title               text NOT NULL CHECK (title <> ''),
    summary             text,
    body                text NOT NULL CHECK (body <> ''),
    key_takeaways       jsonb NOT NULL CHECK (jsonb_typeof(key_takeaways) = 'array'),
    tags                jsonb NOT NULL CHECK (jsonb_typeof(tags) = 'array'),
    categories          jsonb CHECK (categories IS NULL OR jsonb_typeof(categories) = 'array'),
    topics              jsonb NOT NULL CHECK (jsonb_typeof(topics) = 'array'),
    channel_name        text,
    yt_channel_id       text CHECK (yt_channel_id IS NULL OR yt_channel_id ~ '^[A-Za-z0-9_-]+$'),
    thumbnail_url       text,
    video_published_at  timestamptz,
    lane_updated_at     timestamptz NOT NULL,
    first_published_at  timestamptz NOT NULL DEFAULT now(),
    synced_at           timestamptz NOT NULL DEFAULT now(),
    withdrawn_at        timestamptz,
    withdrawn_reason    text CHECK (withdrawn_reason IN ('lane', 'superseded', 'not_eligible', 'person')),
    withdrawn_note      text,
    CHECK ((withdrawn_at IS NULL) = (withdrawn_reason IS NULL)),
    CHECK ((withdrawn_reason IS NOT DISTINCT FROM 'person') = (btrim(coalesce(withdrawn_note, '')) <> ''))
);

CREATE INDEX IF NOT EXISTS yt_video_article_shown
    ON yt_video_article (video_published_at DESC NULLS LAST)
    WHERE withdrawn_at IS NULL;
