-- DAILY.DEV ON THE LATEST DISCUSSIONS PAGE (PROPOSED 2026-12-21, anooj,
-- feat/discussions-dailydev; for Parvathi's review, not in force until the PR
-- adding it merges).
--
-- A daily.dev post a feed SELECTED becomes a candidate like a Substack post or
-- a GitHub repository: what the page shows comes from daily.dev's own Public
-- API (GET /public/v1/posts/{id}), never from the browser read
-- (collect/browser_feeds/discussions.py, `Sources.dailydev`). Three CHECKs of
-- 20261221T1600 name the platforms or the time sources, so they widen:
--
--   platform         + 'dailydev', in feed_discussion and feed_discussion_session
--   posted_at_from   + 'dailydev_api'   the post's createdAt, from daily.dev's API
--   the picked rule  a picked daily.dev row needs its title, source name, time
--                    and fetch time, as Substack and GitHub do, but NOT an
--                    author: daily.dev names none for most posts it collects
--                    from a publisher's feed (`author: null` on the post read
--                    2026-12-21), and the page then shows the source alone.
--                    Substack and GitHub still need all four.
--   official_source_url   NEW, nullable: the ORIGINAL article's link, from the
--                    API's `url`. daily.dev's terms (section 18.3(vi), read
--                    2026-12-22) permit showing what the API returns "with
--                    attribution to daily.dev and a link to the original
--                    source", so a picked daily.dev row needs it, and the page
--                    shows it beside "via daily.dev" (#823 review). https only.
--   no standing copy  the same section forbids a "standing copy" of the API's
--                    data, so once a daily.dev row is past the page's window
--                    its title, author, source and original link are blanked
--                    (judge/feed_discussions.py `clear_dailydev_copy`). A
--                    picked row may then hold all four blank, with its fetch
--                    time kept: blanked, never half-filled.
--
-- The other CHECKs of 20261221T1600 are unchanged. Each constraint keeps the
-- name Postgres gave it there (read from the shared database 2026-12-21), so a
-- later migration finds it by the same name.
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR that adds this file,
-- immediately after the merge, announced the same day (CLAUDE.md, Conventions).
-- Until it has run, the sync's daily.dev rows are refused by the CHECK and the
-- whole discussions step says NOT WRITTEN; the rest of the admin copy is
-- unaffected. Run twice, it changes nothing. No transaction control here: the
-- runner owns it.

ALTER TABLE feed_discussion DROP CONSTRAINT IF EXISTS feed_discussion_platform_check;
ALTER TABLE feed_discussion ADD CONSTRAINT feed_discussion_platform_check
    CHECK (platform IN ('x', 'reddit', 'substack', 'github', 'dailydev'));

ALTER TABLE feed_discussion DROP CONSTRAINT IF EXISTS feed_discussion_posted_at_from_check;
ALTER TABLE feed_discussion ADD CONSTRAINT feed_discussion_posted_at_from_check
    CHECK (posted_at_from IN ('x_post_id', 'feed_record', 'rss', 'github_api', 'dailydev_api'));

ALTER TABLE feed_discussion ADD COLUMN IF NOT EXISTS official_source_url text;
ALTER TABLE feed_discussion DROP CONSTRAINT IF EXISTS feed_discussion_official_source_url_check;
ALTER TABLE feed_discussion ADD CONSTRAINT feed_discussion_official_source_url_check
    CHECK (official_source_url IS NULL OR official_source_url LIKE 'https://%');

ALTER TABLE feed_discussion DROP CONSTRAINT IF EXISTS feed_discussion_check2;
ALTER TABLE feed_discussion ADD CONSTRAINT feed_discussion_check2
    CHECK (state <> 'picked' OR (
        posted_at IS NOT NULL
        AND (platform IN ('x', 'reddit')
             OR (platform = 'dailydev' AND official_fetched_at IS NOT NULL
                 AND ((official_title IS NOT NULL AND official_source_name IS NOT NULL
                       AND official_source_url IS NOT NULL)
                      OR (official_title IS NULL AND official_author IS NULL
                          AND official_source_name IS NULL AND official_source_url IS NULL)))
             OR (official_title IS NOT NULL AND official_author IS NOT NULL
                 AND official_source_name IS NOT NULL AND official_fetched_at IS NOT NULL))));

ALTER TABLE feed_discussion_session DROP CONSTRAINT IF EXISTS feed_discussion_session_platform_check;
ALTER TABLE feed_discussion_session ADD CONSTRAINT feed_discussion_session_platform_check
    CHECK (platform IN ('x', 'reddit', 'substack', 'github', 'dailydev'));
