-- ACCOUNT DISCOVERY: ACCOUNTS SET ASIDE (PROPOSED, feat/iai-account-discovery,
-- Parvathi 2026-12-11, after the first local run). An account whose checks say it is
-- not a genuine person posting their own AI work (contract/account_discovery.yaml
-- `set_aside`: selling, hiring, the bot list, not English, links only, generated
-- filler, copying, automation-like volume) is never a candidate. It is kept HERE, with
-- its reasons and counts, so a person can spot-check the list and a wrong drop stays
-- visible (rule 8: these thresholds are not yet measured). Not looked up again and not
-- asked of Jev while its row stands; deleted after retention.candidate_days.
-- Written by scripts/run_account_discovery.py; read by it (accounts to skip) and by
-- judge/industry_ai/discovery_view.py (the list and the counts).
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR that carries it,
-- immediately after 20261216T1100_iai_account_discovery.sql, announced the same day.
-- No transaction control here: the runner owns the transaction.
CREATE TABLE IF NOT EXISTS iai_set_aside (
  platform      text NOT NULL,
  account_id    text NOT NULL,
  handle        text,
  -- The discovery domains whose searches found it.
  domains       text[] NOT NULL DEFAULT '{}',
  -- search (decided from what the searches returned) | lookup (from its own posts)
  stage         text NOT NULL,
  -- The set_aside labels that applied, e.g. {selling} or {automation, copying}.
  reasons       text[] NOT NULL,
  -- The counts the reasons were read from (search: returned, selling, kept per domain;
  -- lookup: the account's stage C inputs).
  counts        jsonb NOT NULL DEFAULT '{}'::jsonb,
  run_id        text NOT NULL,
  set_aside_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (platform, account_id),
  CONSTRAINT iai_set_aside_platform_ck CHECK (platform IN ('x', 'bluesky')),
  CONSTRAINT iai_set_aside_stage_ck CHECK (stage IN ('search', 'lookup')),
  CONSTRAINT iai_set_aside_reasons_ck CHECK (cardinality(reasons) > 0)
);
CREATE INDEX IF NOT EXISTS iai_set_aside_at_idx ON iai_set_aside (set_aside_at);
