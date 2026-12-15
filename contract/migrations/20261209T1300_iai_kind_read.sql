-- STAGE 7, SHADOW (iai-17, 2026-12-09, Parvathi; feat/iai-watch-quality-filters).
-- A decision model (TypeSafe's Jev, on OpenRouter's Decisions endpoint) answers
-- "what kind of post is this?" for each kept AI Watch post, in shadow: nothing
-- depends on the answer but its measurement. contract/industry_ai.yaml `kind_read`;
-- judge/industry_ai/kind_read.py. The rule 2 entry (CLAUDE.md) goes with the PR.
--
-- `iai_kind_read` holds one answer per post. Its spend stage 'iai_kind' is added by
-- 20261211T1300_spend_ledger_iai_kind_stage.sql, which sorts after main's
-- 20261211T1200 (a fixed stage list here would drop 'browser_feed', or be dropped by
-- it, depending on which ran last). `confidence` is double precision: as `real`, an
-- answer of exactly 0.9 read back as 0.8999999762 and missed the 0.9 hide floor.
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR that carries it,
-- immediately after the merge, announced the same day (CLAUDE.md, Conventions).
-- `kind_read.enabled` is true (shadow, 2026-12-09): until this file is applied, the
-- observer run finds no table, asks nothing and says so in its log.
-- No transaction control here: the runner owns the transaction.

CREATE TABLE IF NOT EXISTS iai_kind_read (
  item_id          text PRIMARY KEY REFERENCES iai_item(id) ON DELETE CASCADE,
  state            text NOT NULL,
  kind             text,
  confidence       double precision,
  model            text,
  detail           text,
  code_type        text,
  pipeline_version text NOT NULL,
  run_id           text,
  read_at          timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT iai_kind_read_state_ck CHECK (state IN
    ('answered', 'refusal', 'invalid', 'failed', 'over_cap', 'over_budget')),
  CONSTRAINT iai_kind_read_kind_ck CHECK ((state = 'answered') = (kind IS NOT NULL))
);
