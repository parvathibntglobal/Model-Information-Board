-- ACCOUNT DISCOVERY (PROPOSED, feat/iai-account-discovery, Parvathi 2026-12-10).
-- Keyword searches find ACCOUNTS for AI Watch; no keyword post is stored (D1). A
-- person approves an account in Admin -> Account discovery before AI Watch reads it.
-- Plan: ai-watch-account-discovery-plan.md §1B. Written by scripts/run_account_discovery.py
-- (the run, sightings, candidates, Jev's answers) and by judge/app.py (the decisions);
-- read by judge/industry_ai/discovery_view.py and by scripts/run_industry_ai.py (the
-- approved sources AI Watch reads).
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR that carries it,
-- immediately after the merge, after 20261210T1000, announced the same day
-- (CLAUDE.md, Conventions). Until then the discovery script refuses to start (its
-- first query names iai_discovery_run) and AI Watch reads no approved source.
-- No transaction control here: the runner owns the transaction.

-- One row per discovery run: what it spent and what it found, the Admin log's index.
CREATE TABLE IF NOT EXISTS iai_discovery_run (
  id               text PRIMARY KEY,
  started_at       timestamptz NOT NULL DEFAULT now(),
  finished_at      timestamptz,
  -- running | finished | failed (a --dry-run writes no row)
  status           text NOT NULL,
  pipeline_version text NOT NULL,
  -- Requests per arm (x, x_explore, bluesky, x_lookup, bluesky_lookup).
  requests         jsonb NOT NULL DEFAULT '{}'::jsonb,
  -- Each query's yield and status, as the keyword agent's run record has them.
  queries          jsonb NOT NULL DEFAULT '[]'::jsonb,
  -- Counts by stage (posts returned, kept, candidates, looked up, labels...).
  counts           jsonb NOT NULL DEFAULT '{}'::jsonb,
  -- Notes, the X quota, the log file's name, an error when it failed.
  detail           jsonb NOT NULL DEFAULT '{}'::jsonb,
  CONSTRAINT iai_discovery_run_status_ck CHECK (status IN
    ('running', 'finished', 'failed'))
);

-- One row per account a search found. INPUTS only: the score is computed where the
-- Admin list is sorted and stored nowhere (rule 3). Labels never hide a row (rule 8).
CREATE TABLE IF NOT EXISTS iai_candidate (
  platform           text NOT NULL,
  -- The provider's permanent id: X rest_id, Bluesky DID. Never the handle.
  account_id         text NOT NULL,
  handle             text,
  -- The discovery domains whose searches found it.
  domains            text[] NOT NULL DEFAULT '{}',
  -- seen | looked_up | approved | rejected | retired
  status             text NOT NULL DEFAULT 'seen',
  -- Stage B and stage C labels (selling, one_product, low_relevance, emerging...).
  labels             text[] NOT NULL DEFAULT '{}',
  -- Stage C's counts per domain and per account (discovery.account_inputs).
  inputs             jsonb,
  -- When the account was made, from the provider's answer; NULL when not given (rule 6).
  account_created_at timestamptz,
  first_seen_run     text NOT NULL,
  first_seen_at      timestamptz NOT NULL DEFAULT now(),
  last_seen_run      text NOT NULL,
  last_seen_at       timestamptz NOT NULL DEFAULT now(),
  looked_up_at       timestamptz,
  lookup_run         text,
  -- ok | failed (a request was made); NULL = not looked up yet. A lookup that made no
  -- request (the cap, a failing provider) leaves the row as it was.
  lookup_status      text,
  -- Up to lookup.max_sample_links links to its own posts, for the person deciding.
  sample_links       text[] NOT NULL DEFAULT '{}',
  PRIMARY KEY (platform, account_id),
  CONSTRAINT iai_candidate_platform_ck CHECK (platform IN ('x', 'bluesky')),
  CONSTRAINT iai_candidate_status_ck CHECK (status IN
    ('seen', 'looked_up', 'approved', 'rejected', 'retired')),
  CONSTRAINT iai_candidate_lookup_ck CHECK (lookup_status IS NULL OR lookup_status IN
    ('ok', 'failed'))
);
CREATE INDEX IF NOT EXISTS iai_candidate_status_idx ON iai_candidate (status);

-- What one run's searches returned for one account in one domain: the repeat test
-- counts weeks across these rows. Kept for retention.sighting_weeks.
CREATE TABLE IF NOT EXISTS iai_candidate_week (
  run_id      text NOT NULL REFERENCES iai_discovery_run(id) ON DELETE CASCADE,
  platform    text NOT NULL,
  account_id  text NOT NULL,
  domain      text NOT NULL,
  -- The Monday of the run's week.
  week        date NOT NULL,
  returned    integer NOT NULL,
  kept        integer NOT NULL,
  priority    integer NOT NULL,
  PRIMARY KEY (run_id, platform, account_id, domain),
  FOREIGN KEY (platform, account_id) REFERENCES iai_candidate(platform, account_id)
    ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS iai_candidate_week_acct_idx
  ON iai_candidate_week (platform, account_id, week);

-- An approved source AI Watch reads, beside the contract's own watch list.
CREATE TABLE IF NOT EXISTS iai_source (
  platform           text NOT NULL,
  account_id         text NOT NULL,
  handle             text NOT NULL,
  domains            text[] NOT NULL DEFAULT '{}',
  -- active | retired
  status             text NOT NULL DEFAULT 'active',
  approved_by        text NOT NULL,
  approved_at        timestamptz NOT NULL DEFAULT now(),
  -- The candidate's inputs and labels when it was approved, for the audit.
  counts_at_approval jsonb,
  PRIMARY KEY (platform, account_id),
  CONSTRAINT iai_source_platform_ck CHECK (platform IN ('x', 'bluesky')),
  CONSTRAINT iai_source_status_ck CHECK (status IN ('active', 'retired'))
);

-- Every decision a person made, never updated or deleted: the audit trail.
CREATE TABLE IF NOT EXISTS iai_source_event (
  id          bigserial PRIMARY KEY,
  platform    text NOT NULL,
  account_id  text NOT NULL,
  -- approve | reject | retire | reconsider
  action      text NOT NULL,
  by_whom     text NOT NULL,
  at          timestamptz NOT NULL DEFAULT now(),
  reason      text,
  CONSTRAINT iai_source_event_action_ck CHECK (action IN
    ('approve', 'reject', 'retire', 'reconsider'))
);
CREATE INDEX IF NOT EXISTS iai_source_event_acct_idx ON iai_source_event (platform, account_id);

-- Jev's answer to "what kind of post is this?" for a looked-up account's kept post.
-- NO TEXT IS STORED (D1): the post id, the answer, and code's type beside it.
-- A label for the person deciding; nothing filters on it (rule 8).
CREATE TABLE IF NOT EXISTS iai_discovery_kind (
  platform    text NOT NULL,
  account_id  text NOT NULL,
  post_id     text NOT NULL,
  run_id      text NOT NULL,
  -- answered | refusal | invalid | failed | over_cap | over_budget | stopped
  state       text NOT NULL,
  kind        text,
  confidence  real,
  model       text,
  detail      text,
  code_type   text,
  read_at     timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (platform, account_id, post_id),
  -- Removed with its candidate (retention), never left behind.
  FOREIGN KEY (platform, account_id) REFERENCES iai_candidate(platform, account_id)
    ON DELETE CASCADE,
  CONSTRAINT iai_discovery_kind_state_ck CHECK (state IN
    ('answered', 'refusal', 'invalid', 'failed', 'over_cap', 'over_budget', 'stopped')),
  CONSTRAINT iai_discovery_kind_kind_ck CHECK ((state = 'answered') = (kind IS NOT NULL))
);

-- Jev's calls for discovery are their own spend stage, outside the extraction cap,
-- under account_discovery.yaml jev.daily_budget_usd.
--
-- ADDED TO THE LIST THE DATABASE HOLDS, NEVER A LIST TYPED HERE (review, 2026-12-10):
-- another branch may add a stage of its own, and a DROP + ADD naming this branch's list
-- would remove it if this ran second. So the current constraint is read and
-- 'iai_discovery' added at its END, as 20261211T1300 and 20261216T1000 add theirs, so
-- a fresh database and contract/tables.sql hold the same list in the same order; run
-- twice, it changes nothing.
DO $$
DECLARE
  def text;
BEGIN
  SELECT pg_get_constraintdef(oid) INTO def FROM pg_constraint
   WHERE conname = 'spend_ledger_stage_ck' AND conrelid = 'spend_ledger'::regclass;
  IF def IS NULL THEN
    RAISE EXCEPTION 'spend_ledger_stage_ck is missing: apply the earlier migrations first';
  END IF;
  IF position('''iai_discovery''' in def) > 0 THEN
    RETURN;
  END IF;
  IF position('::text])' in def) = 0 THEN
    RAISE EXCEPTION 'spend_ledger_stage_ck is not the stage = ANY (ARRAY[...]) form: %', def;
  END IF;
  ALTER TABLE spend_ledger DROP CONSTRAINT spend_ledger_stage_ck;
  EXECUTE 'ALTER TABLE spend_ledger ADD CONSTRAINT spend_ledger_stage_ck '
       || replace(def, '::text])', '::text, ''iai_discovery''::text])');
END $$;
