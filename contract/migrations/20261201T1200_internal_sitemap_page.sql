-- THE PRIVATE SITEMAP'S CHANGE LOG (2026-12-01, anooj; PROPOSED with the
-- feat/internal-sitemap PR, for Parvathi's review - contract/ gets two eyes).
--
-- The team's rule: every page on the site is listed in a private sitemap with
-- an "updated on" date, so their agent can review what changed. No content
-- table records an edit time (no trigger maintains an updated_at anywhere, and
-- model_version.updated_at moves on every registry poll), so the sitemap keeps
-- its own: one row per page, holding a fingerprint of what the page shows and
-- of its code, and when each last changed. Writer and reader:
-- judge/internal_sitemap.py (`record`, `removed`), called by
-- GET /api/internal-sitemap. Argument: docs/proposals/internal-sitemap.md.
--
-- A date here is when a read of the sitemap FIRST SAW a change - never earlier
-- than the change, as late as the time between two reads.
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR that carries it,
-- immediately after the merge, announced the same day (CLAUDE.md, Conventions).
-- Until it runs the sitemap still answers, with the content's own recorded
-- dates only, and says so in its header comment.
-- No transaction control here: the runner owns the transaction.

CREATE TABLE internal_sitemap_page (
    path                text PRIMARY KEY,
    family              text NOT NULL,
    content_fingerprint text NOT NULL,
    code_fingerprint    text,
    recorded_at         timestamptz,
    first_listed_at     timestamptz NOT NULL DEFAULT now(),
    content_changed_at  timestamptz NOT NULL,
    code_changed_at     timestamptz,
    last_listed_at      timestamptz NOT NULL DEFAULT now()
);
