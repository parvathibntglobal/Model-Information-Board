-- EACH AI WATCH RUN'S PRINTED LOG, ON ITS RECORD (#769, Parvathi and anooj, 2026-12-15).
--
-- A run prints the requests per source, the drops by reason, each source's kept and
-- flagged posts and the AI Watch summary. That log lived only in the GitHub Actions
-- log, which is deleted after 90 days; the record kept the counts and a short detail.
-- `log` keeps the printed lines: counts, source names and notes, no post text. Cut at
-- contract/industry_ai.yaml `run.log_max_chars`, the cut said at its end; an address
-- carrying credentials is withheld before it is stored. NULL = a run before this
-- column, or one that kept no log. Written by collect/industry_ai/store.py
-- `finish_run`; read by judge/industry_ai/view.py `run_log` for Admin -> AI Watch.
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the run-log PR, immediately after
-- the merge, announced the same day (CLAUDE.md, Conventions). The run script refuses
-- before any request on a database without it (`store.missing_columns`).
-- Run twice, it changes nothing. No transaction control here: the runner owns it.

ALTER TABLE iai_run ADD COLUMN IF NOT EXISTS log text;
