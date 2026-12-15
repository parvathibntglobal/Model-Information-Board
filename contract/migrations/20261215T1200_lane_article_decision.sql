-- APPROVING THE YOUTUBE LANE'S ARTICLES FROM THE DEPLOYED ADMIN
-- (PROPOSED 2026-12-15, anooj, feat/lane-article-approvals; for Parvathi's review).
--
-- #756 copied the lane's admin to the board, read only: a person could read the
-- articles on the deployed Admin but approve them only on the lane's machine, on
-- the command line (youtube_lane/port/article_review.py). anooj, 2026-12-15:
-- approving belongs in the deployed Admin.
--
-- The deployed board still never reaches the lane (CLAUDE.md, sixth exception).
-- A person's Approve or Reject is stored HERE; `scripts/sync_lane_admin.py`, on
-- the lane's machine, reads the open decisions at its next copy, applies each
-- through article_review.py (the team's own admin route, as on the command line),
-- and records the outcome on the same row. Until then the page says the decision
-- waits for the lane.
--
--   decision_id     row id
--   article_id      the lane's video_articles.article_id
--   decision        approve | reject
--   decided_by      the name the person typed; required, as for every Admin decision
--   note            optional, the person's words
--   decided_at      when the button was pressed
--   applied_at      when the lane applied it; NULL while it waits
--   applied_status  the lane's article status after applying (completed | failed)
--   apply_error     why the lane could not apply it; the row stays closed and the
--                   page shows the error, so a person decides again
--
-- AT MOST ONE OPEN DECISION AN ARTICLE: a person who changes their mind before the
-- lane applies it replaces the open row (the partial unique index); an applied row
-- is history and is never changed again.
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR adding it, immediately
-- after the merge, announced the same day (CLAUDE.md, Conventions). Run twice, it
-- changes nothing. No transaction control here: the runner owns it.

CREATE TABLE IF NOT EXISTS lane_article_decision (
    decision_id     bigserial PRIMARY KEY,
    article_id      integer NOT NULL CHECK (article_id > 0),
    decision        text NOT NULL CHECK (decision IN ('approve', 'reject')),
    decided_by      text NOT NULL CHECK (length(btrim(decided_by)) > 0),
    note            text,
    decided_at      timestamptz NOT NULL DEFAULT now(),
    applied_at      timestamptz,
    applied_status  text,
    apply_error     text,
    CHECK (applied_at IS NOT NULL OR (applied_status IS NULL AND apply_error IS NULL)),
    CHECK (applied_at IS NULL OR applied_status IS NOT NULL OR apply_error IS NOT NULL)
);

CREATE UNIQUE INDEX IF NOT EXISTS lane_article_decision_open_uq
    ON lane_article_decision (article_id) WHERE applied_at IS NULL;

CREATE INDEX IF NOT EXISTS lane_article_decision_article_idx
    ON lane_article_decision (article_id, decided_at DESC);
