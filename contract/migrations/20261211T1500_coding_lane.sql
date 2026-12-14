-- THE AI CODING ECOSYSTEM LANE (PROPOSED 2026-12-11, anooj): posts about how
-- coding agents (Claude Code, Copilot, Codex, Cursor...) are instructed and set
-- up, read in full with their line breaks, for long-form content for Kite Pulse's
-- audience. A SEPARATE LANE: written only by scripts/run_coding_lane.py
-- (collect/coding_lane/), and nothing in the evidence pipeline reads these
-- tables. No language model is involved (rule 2).
--
-- WHAT A ROW HOLDS: one post the topic matcher filed (contract/coding_lane.yaml),
-- with the signals code computed for it. A post the matcher did not file, or one
-- outside the window, is NOT stored: it is counted in its run's `queries`.
-- Signals are recorded, not weighted (rule 8): no points are fitted yet.
--
-- WHO RUNS THIS MIGRATION: on the shared database, the person who merges the PR
-- that adds it, with `python -m collect.cli db migrate`, straight after merge,
-- announced the same day (the daily workflow .github/workflows/coding-lane.yml
-- stops before its first request on a database without these tables, and says
-- so). On a local database (coding_lane_dev on :5433), anooj, with
-- `scripts/run_coding_lane.py --init`.
--
-- No transaction control here: the runner owns the transaction.

CREATE TABLE coding_run (
  id               text PRIMARY KEY,
  started_at       timestamptz NOT NULL,
  finished_at      timestamptz,
  -- running | ok | error
  status           text NOT NULL,
  -- contract/coding_lane.yaml topic key the run filed posts under.
  topic            text NOT NULL,
  platforms        text[] NOT NULL,
  pipeline_version text NOT NULL,
  -- Requests per platform, and provider quota as read from response headers.
  requests         jsonb NOT NULL DEFAULT '{}',
  quota            jsonb NOT NULL DEFAULT '{}',
  -- One entry per query: key, platform, query, requests, got, outside_window,
  -- not_filed, kept, status (ok | capped | rate_limited | error | skipped), detail.
  queries          jsonb NOT NULL DEFAULT '[]',
  detail           text,
  CONSTRAINT coding_run_status_ck CHECK (status IN ('running', 'ok', 'error'))
);

CREATE TABLE coding_item (
  -- '<platform>:<external_id>'.
  id               text PRIMARY KEY,
  -- reddit | x | hackernews | devto | github | bluesky | arxiv | feeds | forum
  platform         text NOT NULL,
  external_id      text NOT NULL,
  url              text NOT NULL,
  title            text NOT NULL DEFAULT '',
  -- THE POST'S TEXT WITH ITS LINE BREAKS, cut at run.body_max_chars (flag
  -- `body_cut`).
  body             text NOT NULL DEFAULT '',
  -- post | article (dev.to body_markdown) | description (dev.to, not fetched)
  body_source      text NOT NULL,
  -- When it was posted. NULL when the platform does not say (rule 6).
  created_at       timestamptz,
  -- The platform's own stable author id; never shown.
  author_id        text,
  engagement       jsonb NOT NULL DEFAULT '{}',
  -- The article or page a post links to.
  link             text,
  topic            text NOT NULL,
  query_keys       text[] NOT NULL DEFAULT '{}',
  -- body_cut | article_not_fetched | over_fetch_cap
  flags            text[] NOT NULL DEFAULT '{}',
  -- Coding platforms the post names (contract platforms, ambiguity checked).
  coding_platforms text[] NOT NULL DEFAULT '{}',
  -- The topic terms it carries: strong, and general terms that need a platform.
  strong_terms     text[] NOT NULL DEFAULT '{}',
  general_terms    text[] NOT NULL DEFAULT '{}',
  -- rules.SIGNALS that fired. Recorded, never weighted yet (rule 8).
  signals          text[] NOT NULL DEFAULT '{}',
  words            integer NOT NULL,
  pipeline_version text NOT NULL,
  first_seen_at    timestamptz NOT NULL DEFAULT now(),
  last_seen_at     timestamptz NOT NULL DEFAULT now(),
  first_run_id     text NOT NULL REFERENCES coding_run(id),
  last_run_id      text NOT NULL REFERENCES coding_run(id),
  CONSTRAINT coding_item_body_source_ck
    CHECK (body_source IN ('post', 'article', 'description'))
);

CREATE INDEX coding_item_created_idx ON coding_item (created_at);
CREATE INDEX coding_item_topic_idx ON coding_item (topic);
