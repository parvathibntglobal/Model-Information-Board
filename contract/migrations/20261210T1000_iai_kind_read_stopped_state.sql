-- A STAGE 7 RUN THAT STOPS ASKING (iai-17, 2026-12-10, Parvathi; feat/iai-watch-quality-filters).
-- judge/industry_ai/kind_read.py stops asking after `kind_read.stop_after_failures`
-- failed calls in a row, or after `kind_read.max_minutes`, so an outage cannot hold
-- the scheduled job past its time limit. Each post it did not ask is stored as
-- 'stopped' with the reason - never skipped silently - and the next scheduled run
-- asks it again (kind_read.RETRY_STATES, within `kind_read.retry_days`).
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR that carries it,
-- immediately after the merge, after 20261209T1300 and 20261209T1400, announced the
-- same day (CLAUDE.md, Conventions). Until it is applied, a run that stops fails on
-- its first 'stopped' row; the run script catches that, so the harvest's own record
-- is unaffected and the answers committed before it are kept.
-- No transaction control here: the runner owns the transaction.

ALTER TABLE iai_kind_read DROP CONSTRAINT iai_kind_read_state_ck;
ALTER TABLE iai_kind_read
  ADD CONSTRAINT iai_kind_read_state_ck CHECK (state IN
    ('answered', 'refusal', 'invalid', 'failed', 'over_cap', 'over_budget', 'stopped'));
