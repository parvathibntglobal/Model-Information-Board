-- THE LATEST DISCUSSIONS PAGE: candidates, picks and the feeds' sessions
-- (PROPOSED 2026-12-21, anooj, feat/public-discussions; for Parvathi's review,
-- stacked on the PR adding contract/feed_discussions.yaml, which must merge
-- first: Parvathi, #811, condition 1).
--
-- The browser feeds choose WHICH posts; a person picks each one in Admin; only
-- the platform's official embed, or a title, author, date and link from the
-- post's official source, reaches /ai-discussions. Argument:
-- docs/proposals/public-latest-discussions.md.
--
-- feed_discussion: one row per post a feed SELECTED that was ever offered.
-- Written by `scripts/sync_lane_admin.py` on the feeds' machine (candidates,
-- with the official fields fetched there), and by the board's Admin (a pick,
-- strike or withdrawal). A row is never deleted, only withdrawn with a reason.
--
--   platform, post_id   the post's identity on its platform
--   url                 its https link, kept for Admin; the public read builds
--                       an embed from post_id and never sends this for X or
--                       Reddit (judge/feed_discussions.py)
--   posted_at           the post's own time, and where it came from:
--   posted_at_from        x_post_id    decoded from the X post id
--                         feed_record  the time the feed's page carried (Reddit)
--                         rss          the RSS item's pubDate (Substack)
--                         github_api   the repository's pushed_at (GitHub)
--   session_id, selected_at   the feed session that selected it
--   importance          the selection's importance: orders candidates IN ADMIN
--                       ONLY, never sent in a public payload (rule 3)
--   official_*          what the official source said; NULL for X and Reddit
--   candidate_reason, candidate_excerpt   the selection's reason and the post's
--                       first 280 characters, for the person picking, in Admin
--                       only; cleared after the browser feeds'
--                       retention.clear_text_after_days (CLEARED BY
--                       judge/feed_discussions.py clear_old_text)
--   state               candidate | picked | struck | withdrawn | no_official_source
--   no_source_reason    why a post has no official source (never offered)
--   decided_by, decided_at, note   the person's last act on it, and why
--
-- feed_discussion_session: one row per feed session of a listed platform, for
-- the page's one line of counts (totals only) and "The feeds last read: ...".
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR adding it,
-- immediately after the merge, announced the same day (CLAUDE.md, Conventions;
-- Parvathi, #811, condition 6). Run twice, it changes nothing. No transaction
-- control here: the runner owns it.

CREATE TABLE IF NOT EXISTS feed_discussion (
    platform            text NOT NULL CHECK (platform IN ('x', 'reddit', 'substack', 'github')),
    post_id             text NOT NULL CHECK (btrim(post_id) <> ''),
    url                 text NOT NULL CHECK (url LIKE 'https://%'),
    posted_at           timestamptz,
    posted_at_from      text CHECK (posted_at_from IN ('x_post_id', 'feed_record', 'rss', 'github_api')),
    session_id          text NOT NULL,
    selected_at         timestamptz NOT NULL,
    importance          double precision,
    official_title      text,
    official_author     text,
    official_source_name text,
    official_fetched_at timestamptz,
    candidate_reason    text,
    candidate_excerpt   text CHECK (char_length(candidate_excerpt) <= 280),
    state               text NOT NULL CHECK (state IN ('candidate', 'picked', 'struck',
                                                       'withdrawn', 'no_official_source')),
    no_source_reason    text,
    decided_by          text,
    decided_at          timestamptz,
    note                text,
    written_at          timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (platform, post_id),
    CHECK ((posted_at IS NULL) = (posted_at_from IS NULL)),
    CHECK ((state = 'no_official_source') = (no_source_reason IS NOT NULL)),
    -- nothing reaches the page without its time and, for Substack and GitHub,
    -- all of its official fields (rule 12: no fallback that succeeds on the
    -- wrong input)
    CHECK (state <> 'picked' OR (
        posted_at IS NOT NULL
        AND (platform IN ('x', 'reddit') OR (
            official_title IS NOT NULL AND official_author IS NOT NULL
            AND official_source_name IS NOT NULL AND official_fetched_at IS NOT NULL)))),
    CHECK (state IN ('candidate', 'no_official_source') OR decided_at IS NOT NULL),
    CHECK (state <> 'withdrawn' OR btrim(coalesce(note, '')) <> '')
);

CREATE INDEX IF NOT EXISTS feed_discussion_state_posted
    ON feed_discussion (state, posted_at DESC);

CREATE TABLE IF NOT EXISTS feed_discussion_session (
    session_id      text PRIMARY KEY,
    platform        text NOT NULL CHECK (platform IN ('x', 'reddit', 'substack', 'github')),
    started_at      timestamptz NOT NULL,
    outcome         text NOT NULL,
    posts_read      integer NOT NULL CHECK (posts_read >= 0),
    posts_selected  integer NOT NULL CHECK (posts_selected >= 0 AND posts_selected <= posts_read),
    written_at      timestamptz NOT NULL DEFAULT now()
);
