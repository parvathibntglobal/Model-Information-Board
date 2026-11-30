-- THE NEWS EDITION (2026-11-30, anooj; feat/data-representation; PROPOSED
-- with that branch's PR). One row per edition the editor-in-chief proposes for
-- the public News page: Claude Code, run by hand, reads the day's material and
-- proposes paragraphs, the order, merges, attached community posts and pairs of
-- opposite views. Code checks every item at ingest (judge/news_edition.py) and
-- a person approves the edition item by item in Admin; only approved, unstruck
-- items reach /ai-news. An LLM may propose, it may never decide (rule 2).
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR that carries it,
-- immediately after the merge, announced the same day (CLAUDE.md, Conventions).
-- No transaction control here: the runner owns the transaction.

CREATE TABLE news_edition (
    id               text PRIMARY KEY,
    edition_date     date NOT NULL,
    created_at       timestamptz NOT NULL DEFAULT now(),
    writer           text NOT NULL,
    window_from      timestamptz NOT NULL,
    window_to        timestamptz NOT NULL,
    status           text NOT NULL,
    edition          jsonb NOT NULL,
    items            jsonb NOT NULL,
    struck           text[] NOT NULL DEFAULT '{}',
    approved_by      text,
    approved_at      timestamptz,
    pipeline_version text NOT NULL,
    CONSTRAINT news_edition_status_ck CHECK (status IN ('proposed', 'approved', 'refused')),
    CONSTRAINT news_edition_approved_ck CHECK ((status = 'approved') = (approved_at IS NOT NULL))
);

CREATE INDEX news_edition_date_idx ON news_edition (edition_date DESC, created_at DESC);
