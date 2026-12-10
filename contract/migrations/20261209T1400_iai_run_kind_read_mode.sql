-- STAGE 7 ON ITS OWN (iai-17, 2026-12-09, Parvathi; feat/iai-watch-quality-filters).
-- `scripts/run_industry_ai.py --kind-read` asks the decision model about kept AI Watch
-- posts already stored and not yet answered, without a harvest: after a run that
-- saved posts but never reached stage 7 (the first local AI Watch run, 2026-12-09),
-- or after a --relabel. It is recorded as an `iai_run` row of mode 'kind_read', so
-- the Info view's stage 7 run log lists it (judge/industry_ai/view.py kind_read_runs).
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR that carries it,
-- immediately after the merge, announced the same day (CLAUDE.md, Conventions).
-- Until it is applied, `--kind-read` fails on its first insert and asks nothing;
-- harvest and relabel runs are unaffected.
-- No transaction control here: the runner owns the transaction.

ALTER TABLE iai_run DROP CONSTRAINT iai_run_mode_ck;
ALTER TABLE iai_run
  ADD CONSTRAINT iai_run_mode_ck CHECK (mode IN ('harvest', 'relabel', 'kind_read'));
