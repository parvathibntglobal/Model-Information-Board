-- A PERSON'S DECISIONS ON THE BROWSER SOURCES, FROM THE DEPLOYED ADMIN
-- (PROPOSED 2026-12-15, anooj, feat/browser-sources-admin; for Parvathi's review).
--
-- Admin -> Browser sources opens on "To do": everything that waits on a person,
-- the six platforms with equal weight. An article's Approve / Reject already has
-- its own table (lane_article_decision, #759). This one holds every other kind of
-- decision, one kind at a time as each is built:
--
--   post_verdict   a feed post (X, Reddit, GitHub, daily.dev, Substack, Medium) is
--                  useful | not_useful: the verdict collect/browser_feeds/verdicts.py
--                  records, which measures selection.
--   account        a feed account to follow | unfollow. The lane records it
--                  (collect/browser_feeds/accounts.py); a PERSON follows it in the
--                  signed-in browser, and the page says "by hand" until the
--                  feed's seed list names it.
--
-- The deployed board still never reaches the lane or the feeds (CLAUDE.md, sixth
-- exception). The decision is stored HERE; `scripts/sync_lane_admin.py`, on the
-- lane's machine, reads the open ones at its next copy, applies each through the
-- feeds' own code (verdicts.record, via "board") and closes the row with the
-- outcome. Until then the page says the decision waits for the lane.
--
--   decision_id     row id
--   kind            what is decided; the CHECK lists only the kinds built
--   platform        the feed the item belongs to
--   target          which item: for post_verdict, "<session_id>|<post_id>" (a session
--                   id holds no "|"; the post id is everything after the first one);
--                   for account, the account as the feed folds it (@handle, r/name)
--   decision        for post_verdict: useful | not_useful; for account: follow | unfollow
--   decided_by      the name the person typed; required, as for every Admin decision
--   note            optional, the person's words
--   decided_at      when the button was pressed
--   applied_at      when the lane applied it; NULL while it waits
--   applied_status  what the lane recorded (for post_verdict, the verdict written; for
--                   account, "to follow by hand" / "to unfollow by hand")
--   apply_error     why the lane could not apply it; the row stays closed and the
--                   page shows the error, so a person decides again
--
-- AT MOST ONE OPEN DECISION AN ITEM: deciding again before the lane applies it
-- replaces the open row (the partial unique index); an applied row is history and
-- is never changed again.
--
-- A NEW KIND (keywords to accept, say) widens the kind CHECKs in a migration of
-- its own, with the code that applies it; the CHECK is what stops a
-- kind the lane cannot apply from being stored and left waiting for ever.
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR adding it, immediately
-- after the merge, announced the same day (CLAUDE.md, Conventions). Run twice, it
-- changes nothing. No transaction control here: the runner owns it.

CREATE TABLE IF NOT EXISTS lane_decision (
    decision_id     bigserial PRIMARY KEY,
    kind            text NOT NULL CHECK (kind IN ('post_verdict', 'account')),
    platform        text NOT NULL
                    CHECK (platform IN ('x', 'reddit', 'github', 'dailydev', 'substack', 'medium')),
    target          text NOT NULL CHECK (length(btrim(target)) > 0),
    decision        text NOT NULL,
    decided_by      text NOT NULL CHECK (length(btrim(decided_by)) > 0),
    note            text,
    decided_at      timestamptz NOT NULL DEFAULT now(),
    applied_at      timestamptz,
    applied_status  text,
    apply_error     text,
    CHECK (kind <> 'post_verdict' OR decision IN ('useful', 'not_useful')),
    CHECK (kind <> 'post_verdict' OR position('|' IN target) > 1),
    CHECK (kind <> 'account' OR decision IN ('follow', 'unfollow')),
    CHECK (kind <> 'account' OR position('|' IN target) = 0),
    CHECK (applied_at IS NOT NULL OR (applied_status IS NULL AND apply_error IS NULL)),
    CHECK (applied_at IS NULL OR applied_status IS NOT NULL OR apply_error IS NOT NULL)
);

CREATE UNIQUE INDEX IF NOT EXISTS lane_decision_open_uq
    ON lane_decision (kind, platform, target) WHERE applied_at IS NULL;

CREATE INDEX IF NOT EXISTS lane_decision_target_idx
    ON lane_decision (kind, platform, target, decided_at DESC);
