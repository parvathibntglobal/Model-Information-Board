-- Migration 179: topic articles written from the browser feeds' posts.
--
-- LANE RULE (youtube_lane, anooj 2026-12-14). Not in the team's repo; numbered
-- after 178. "Just like we are making articles for a single youtube video, we
-- have to make article combining topics from the other 5 platforms."
--
-- One row per article on one topic, combining SELECTED posts from X, Reddit,
-- Substack, daily.dev and GitHub collected in the window (default 7 days),
-- with at least 3 posts from at least 2 platforms behind it.
-- src/agents/topic_articles.py writes it; port/topic_articles.py runs it.
--
-- status uses video_articles' words and meaning in the lane:
--   pending    written, waiting for a person
--   completed  approved: readers may see it
--   failed     rejected: kept, never shown
--
-- The posts' own text is NOT stored here. It stays in the feeds' session
-- files outside every repository; a source row names the post by platform,
-- id and session so it can be found again, with its link.

CREATE TABLE IF NOT EXISTS topic_articles (
    id              BIGSERIAL PRIMARY KEY,
    topic           TEXT        NOT NULL,
    title           TEXT        NOT NULL,
    summary         TEXT        NOT NULL DEFAULT '',
    body            TEXT        NOT NULL,
    key_takeaways   JSONB       NOT NULL DEFAULT '[]'::jsonb,
    tags            JSONB       NOT NULL DEFAULT '[]'::jsonb,
    platforms       TEXT[]      NOT NULL,
    post_count      INTEGER     NOT NULL CHECK (post_count >= 1),
    window_start    DATE        NOT NULL,
    window_end      DATE        NOT NULL,
    grouping_run    TEXT        NOT NULL,
    model           TEXT        NOT NULL,
    quotes_checked  INTEGER     NOT NULL DEFAULT 0,
    status          TEXT        NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'completed', 'failed')),
    review_note     TEXT,
    reviewed_at     TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_topic_articles_status ON topic_articles (status, created_at DESC);

CREATE TABLE IF NOT EXISTS topic_article_sources (
    article_id   BIGINT  NOT NULL REFERENCES topic_articles (id) ON DELETE CASCADE,
    platform     TEXT    NOT NULL,
    post_id      TEXT    NOT NULL,
    session_id   TEXT    NOT NULL,
    url          TEXT,
    author       TEXT,
    community    TEXT,
    posted       TEXT,
    cited        BOOLEAN NOT NULL DEFAULT false,
    PRIMARY KEY (article_id, platform, post_id)
);
