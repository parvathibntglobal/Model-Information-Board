-- AI IN INDUSTRIES BLOGS (2026-12-01, Parvathi; feat/industry-blogs; PROPOSED
-- with that branch's PR). One row per industry story shown under
-- Blogs -> AI in industries, one industry (a contract/industry_ai.yaml domain)
-- per story. The stories are written by hand for now (Claude Code, from the
-- Industry AI posts in this database) and stored with
-- `scripts/industry_blogs.py ingest`, which checks each one
-- (judge/industry_blogs.py validate) and stores it `pending`. A person approves,
-- rejects or moves it back in Admin -> AI in industries blogs; only `approved`
-- stories reach the public pages. The agent that will write them later is
-- planned, not built.
--
-- `doc` is the story in the form the page renders: header fields, the cover,
-- the table of contents and the article body (judge/industry_blogs.py names
-- every key and refuses a story missing one).
--
-- Inserts are ON CONFLICT (slug) DO NOTHING: storing never overwrites a story
-- that is already stored, whatever its state.
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR that carries it,
-- immediately after the merge, announced the same day (CLAUDE.md, Conventions).
-- No transaction control here: the runner owns the transaction.

CREATE TABLE industry_blog_post (
    slug           text PRIMARY KEY,
    domain         text NOT NULL,
    status         text NOT NULL,
    doc            jsonb NOT NULL,
    writer         text NOT NULL,
    stored_at      timestamptz NOT NULL DEFAULT now(),
    decided_by     text,
    decided_at     timestamptz,
    decision_note  text,
    CONSTRAINT industry_blog_post_status_ck CHECK (status IN ('pending', 'approved', 'rejected')),
    CONSTRAINT industry_blog_post_decided_ck CHECK ((status IN ('approved', 'rejected')) = (decided_at IS NOT NULL))
);

CREATE INDEX industry_blog_post_domain_idx ON industry_blog_post (domain, status);
