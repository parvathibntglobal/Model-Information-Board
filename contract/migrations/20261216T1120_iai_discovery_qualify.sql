-- ACCOUNT DISCOVERY: THE QUEUE AND THE QUALIFY GATE (PROPOSED, feat/iai-account-discovery,
-- Parvathi 2026-12-11). The aim is to discover and store GENUINE ACCOUNTS WITH REAL
-- POSTS, so (contract/account_discovery.yaml `stage_b.queue_min_weeks`, `qualify`):
--
--   iai_sighting               an author whose searched posts were kept but showed no
--                              real work is not queued: it is COUNTED here, a row a
--                              week, so a later week can queue it. No post is stored.
--   iai_candidate_week         + first_hand: kept posts in the author's own voice, which
--                              orders the lookup queue with the priority count.
--   iai_set_aside.stage        + 'qualify': a looked-up account that did not qualify.
--
-- Written by scripts/run_account_discovery.py; read by it (weeks sighted, the queue's
-- order, accounts to skip) and by judge/industry_ai/discovery_view.py (counts).
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR that carries it,
-- immediately after 20261216T1110_iai_discovery_set_aside.sql, announced the same day.
-- No transaction control here: the runner owns the transaction.
CREATE TABLE IF NOT EXISTS iai_sighting (
  platform    text NOT NULL,
  account_id  text NOT NULL,
  -- The Monday of the run's week.
  week        date NOT NULL,
  handle      text,
  -- The discovery domains it had a kept post in.
  domains     text[] NOT NULL DEFAULT '{}',
  -- Kept posts in searched domains that week (none of them real work).
  kept        integer NOT NULL,
  run_id      text NOT NULL,
  PRIMARY KEY (platform, account_id, week),
  CONSTRAINT iai_sighting_platform_ck CHECK (platform IN ('x', 'bluesky'))
);
CREATE INDEX IF NOT EXISTS iai_sighting_week_idx ON iai_sighting (week);

ALTER TABLE iai_candidate_week ADD COLUMN IF NOT EXISTS first_hand integer NOT NULL DEFAULT 0;

ALTER TABLE iai_set_aside DROP CONSTRAINT IF EXISTS iai_set_aside_stage_ck;
ALTER TABLE iai_set_aside ADD CONSTRAINT iai_set_aside_stage_ck
  CHECK (stage IN ('search', 'lookup', 'qualify'));
