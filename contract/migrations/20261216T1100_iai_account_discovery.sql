-- ACCOUNT DISCOVERY (PROPOSED, feat/iai-account-discovery, Parvathi; rebuilt 2026-12-16).
-- Keyword searches on X and Bluesky find ACCOUNTS that post their own use of AI in an
-- industry; code removes junk, one model rates what is left, a person verifies. No
-- post is stored beyond the openings of at most three posts an account the model
-- listed. Five tables, in this ONE migration: the seven the first build wrote were
-- never applied to the shared database and are removed.
-- Written by scripts/run_account_discovery.py and judge/industry_ai/discovery_judge.py
-- (ratings), and by judge/app.py (a person's decisions); read by
-- judge/industry_ai/discovery_view.py.
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR that carries it,
-- immediately after the merge, announced the same day (CLAUDE.md, Conventions). Until
-- then the discovery script refuses to start and the Discovered accounts page says
-- the tables are missing.
-- No transaction control here: the runner owns the transaction.

-- TABLES BEGIN
-- One row per discovery run: what it asked, what it spent and what each step counted.
CREATE TABLE IF NOT EXISTS iai_discovery_run (
  id               text PRIMARY KEY,
  started_at       timestamptz NOT NULL DEFAULT now(),
  finished_at      timestamptz,
  -- running | finished | failed
  status           text NOT NULL,
  -- run | dry_run (a dry run makes requests and writes no account)
  mode             text NOT NULL,
  pipeline_version text NOT NULL,
  -- A hash of the name of the machine that ran it, never the name.
  machine          text NOT NULL,
  -- Requests per arm (x, x_voice, bluesky, bluesky_voice, x_lookup, bluesky_lookup...).
  requests         jsonb NOT NULL DEFAULT '{}'::jsonb,
  -- Each query: key, arm, domain, status, requests, items, detail. A query's next
  -- window starts at the last FINISHED run in which its status was ok.
  queries          jsonb NOT NULL DEFAULT '[]'::jsonb,
  -- Counts by step and reason.
  counts           jsonb NOT NULL DEFAULT '{}'::jsonb,
  -- Notes, the X quota, the log file's name, an error when it failed.
  detail           jsonb NOT NULL DEFAULT '{}'::jsonb,
  CONSTRAINT iai_discovery_run_status_ck CHECK (status IN ('running', 'finished', 'failed')),
  CONSTRAINT iai_discovery_run_mode_ck CHECK (mode IN ('run', 'dry_run'))
);
CREATE INDEX IF NOT EXISTS iai_discovery_run_started_idx ON iai_discovery_run (started_at);

-- One row per account a search found that was not junk on sight. No post is stored.
CREATE TABLE IF NOT EXISTS iai_candidate (
  platform        text NOT NULL,
  -- The provider's permanent id: X rest_id, Bluesky DID. Never the handle.
  account_id      text NOT NULL,
  handle          text,
  -- queued (waiting for its lookup or its rating) | to_review (the model rated it at
  -- or over judge.keep_min_rating) | verified | rejected (a person) | set_aside
  status          text NOT NULL DEFAULT 'queued',
  -- Its main industry and who said so: the model's listed posts, or a person.
  industry        text,
  industry_from   text,
  on_list         text NOT NULL DEFAULT 'industry',
  -- The model's listed application posts counted by industry: {"healthcare": 3}.
  industries      jsonb NOT NULL DEFAULT '{}'::jsonb,
  -- The industries of the searches that found it: a GUESS, never evidence.
  guessed         text[] NOT NULL DEFAULT '{}',
  -- Labels shown to the person (news_account, follow_farm, emerging...): never a drop.
  labels          text[] NOT NULL DEFAULT '{}',
  -- How search found it: {"first_person": bool, "queries": [keys], "posts": n}.
  found           jsonb NOT NULL DEFAULT '{}'::jsonb,
  -- The lookup's counts, "also mentions" by industry, the facts told to the model
  -- and the public profile (bio cut to 500 characters). NULL until looked up.
  counts          jsonb,
  -- Failed lookups in a row, and model calls made that gave no valid answer.
  lookup_failures integer NOT NULL DEFAULT 0,
  asks            integer NOT NULL DEFAULT 0,
  first_seen_run  text NOT NULL,
  first_seen_at   timestamptz NOT NULL DEFAULT now(),
  last_seen_run   text NOT NULL,
  last_seen_at    timestamptz NOT NULL DEFAULT now(),
  looked_up_at    timestamptz,
  lookup_run      text,
  -- A hash of the name of the machine that wrote the row, never the name.
  machine         text NOT NULL,
  PRIMARY KEY (platform, account_id),
  CONSTRAINT iai_candidate_platform_ck CHECK (platform IN ('x', 'bluesky')),
  CONSTRAINT iai_candidate_status_ck CHECK (status IN
    ('queued', 'to_review', 'verified', 'rejected', 'set_aside')),
  CONSTRAINT iai_candidate_industry_from_ck CHECK (industry_from IS NULL OR industry_from IN
    ('model', 'person')),
  -- Which list it is on (2026-12-18): an industry list, rated by the model; or the AI
  -- experts list, put on To review by code alone (enough.ai_experts) with no rating.
  CONSTRAINT iai_candidate_on_list_ck CHECK (on_list IN ('industry', 'ai_experts'))
);
CREATE INDEX IF NOT EXISTS iai_candidate_status_idx ON iai_candidate (status);

-- One row per account set aside, with the step, the reasons and the counts they were
-- read from. `final`: never looked at again (junk, a second low rating). Otherwise
-- `recheck_after` says when a search finding it again may queue it once more.
CREATE TABLE IF NOT EXISTS iai_set_aside (
  platform      text NOT NULL,
  account_id    text NOT NULL,
  handle        text,
  -- search (junk seen in the search results) | lookup (failed too often) | junk |
  -- enough (too few posts, no industry post) | model (rated under the keep rating)
  step          text NOT NULL,
  reasons       text[] NOT NULL,
  -- Cut down to '{}' after retention.set_aside_days; the row itself stays.
  counts        jsonb NOT NULL DEFAULT '{}'::jsonb,
  run_id        text NOT NULL,
  set_aside_at  timestamptz NOT NULL DEFAULT now(),
  final         boolean NOT NULL,
  recheck_after timestamptz,
  -- Drawn for that run's audit list (rule 8): a person looks at it.
  audit         boolean NOT NULL DEFAULT false,
  PRIMARY KEY (platform, account_id),
  CONSTRAINT iai_set_aside_platform_ck CHECK (platform IN ('x', 'bluesky')),
  CONSTRAINT iai_set_aside_step_ck CHECK (step IN ('search', 'lookup', 'junk', 'enough', 'model')),
  CONSTRAINT iai_set_aside_reasons_ck CHECK (cardinality(reasons) > 0),
  CONSTRAINT iai_set_aside_recheck_ck CHECK (final OR recheck_after IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS iai_set_aside_run_idx ON iai_set_aside (run_id, step);

-- The account model's answer, one row per account and run. An invalid, refused or
-- failed call is a row too, with why; it says nothing about the account.
CREATE TABLE IF NOT EXISTS iai_discovery_rating (
  platform    text NOT NULL,
  account_id  text NOT NULL,
  run_id      text NOT NULL,
  -- answered | invalid | refused | failed
  state       text NOT NULL,
  rating      integer,
  category    text,
  -- The posts it listed as substantive: [{"n": 2, "kind": "own_use", "industry": "legal"}].
  listed      jsonb NOT NULL DEFAULT '[]'::jsonb,
  -- Taken by CODE from the first listed posts: [{"text", "url", "industry"}], the
  -- text cut to judge.evidence_chars. The only post text discovery stores.
  evidence    jsonb NOT NULL DEFAULT '[]'::jsonb,
  -- What it was sent: {"ai": n, "sample": n, "ids": [post ids in number order]}.
  posts_sent  jsonb NOT NULL DEFAULT '{}'::jsonb,
  reason      text,
  model       text,
  usd         numeric,
  detail      text,
  -- The model's main industry for the account: a board industry, or general_ai
  -- (disc-6). Beside code's count it traces the industry keyword -> code -> model.
  main_industry  text,
  -- Whether the model says its posts read as generated rather than written from
  -- experience (disc-6). A label for the person; it moves nothing.
  reads_generated  boolean,
  rated_at    timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (platform, account_id, run_id),
  CONSTRAINT iai_discovery_rating_state_ck CHECK (state IN
    ('answered', 'invalid', 'refused', 'failed')),
  CONSTRAINT iai_discovery_rating_rating_ck CHECK (rating IS NULL OR rating BETWEEN 1 AND 5),
  CONSTRAINT iai_discovery_rating_answered_ck CHECK (state <> 'answered' OR rating IS NOT NULL)
);

-- A person's decision on an account: verified or rejected from "To review", or what
-- they said of an audit draw (audit_keep: they would keep it; audit_agree: rightly
-- set aside). Append-only; the newest row per account is the one in force.
CREATE TABLE IF NOT EXISTS iai_decision (
  id          bigserial PRIMARY KEY,
  platform    text NOT NULL,
  account_id  text NOT NULL,
  decision    text NOT NULL,
  -- The industry the person filed it under, when they changed it.
  industry    text,
  reason      text,
  decided_by  text NOT NULL,
  decided_at  timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT iai_decision_decision_ck CHECK (decision IN
    ('verified', 'rejected', 'audit_keep', 'audit_agree')),
  CONSTRAINT iai_decision_reason_ck CHECK
    (decision <> 'rejected' OR btrim(coalesce(reason, '')) <> '')
);
CREATE INDEX IF NOT EXISTS iai_decision_acct_idx
  ON iai_decision (platform, account_id, decided_at DESC);

-- REDDIT COMMUNITY DISCOVERY (comm-2, Parvathi 2026-12-18): one row per subreddit the
-- run's Reddit searches found or the industries' config lists. Evidence only: post
-- ids, hashed author ids and days per industry, never post text or a username.
CREATE TABLE IF NOT EXISTS iai_community (
  platform        text NOT NULL DEFAULT 'reddit',
  -- Lower case, without "r/".
  name            text NOT NULL,
  -- candidate (found, not read yet) | to_review | set_aside | verified | rejected
  status          text NOT NULL DEFAULT 'candidate',
  -- On To review: industry | general_ai
  on_list         text,
  industry        text,
  reasons         text[] NOT NULL DEFAULT '{}',
  -- {"search": {"keywords": [...], "found_for": {industry: industry|ai_pair}},
  --  "ai": [[post id, author hash, day]...], "industries": {industry: [...]}},
  --  added to over runs; the post lists from listings, capped per list.
  found           jsonb NOT NULL DEFAULT '{}'::jsonb,
  -- {"meta": its search fields, "tier", "tier_industry", "labels", "step":
  --  search|r2|listing, "evidence": {...}, "listing": {...}} (comm-3).
  counts          jsonb NOT NULL DEFAULT '{}'::jsonb,
  -- Unused since comm-3 (no seed list); kept false.
  seeded          boolean NOT NULL DEFAULT false,
  first_seen_run  text NOT NULL,
  first_seen_at   timestamptz NOT NULL DEFAULT now(),
  last_seen_run   text NOT NULL,
  last_seen_at    timestamptz NOT NULL DEFAULT now(),
  checked_run     text,
  checked_at      timestamptz,
  PRIMARY KEY (platform, name),
  CONSTRAINT iai_community_platform_ck CHECK (platform IN ('reddit')),
  CONSTRAINT iai_community_name_ck CHECK (name = lower(name) AND name !~ '^r/'),
  CONSTRAINT iai_community_status_ck CHECK (status IN
    ('candidate', 'to_review', 'set_aside', 'verified', 'rejected')),
  CONSTRAINT iai_community_list_ck CHECK (on_list IS NULL OR on_list IN ('industry', 'general_ai')),
  CONSTRAINT iai_community_review_ck CHECK (status <> 'to_review' OR on_list IS NOT NULL),
  CONSTRAINT iai_community_aside_ck CHECK (status <> 'set_aside' OR cardinality(reasons) > 0)
);
CREATE INDEX IF NOT EXISTS iai_community_status_idx ON iai_community (status, checked_at);
-- TABLES END

-- The account model's spend stage. Appended at the end of whatever list the
-- constraint holds, so it is right after any earlier migration and never rewrites it.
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
