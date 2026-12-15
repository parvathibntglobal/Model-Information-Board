-- AI WATCH READS X BY TIMELINE (iai-22, Parvathi 2026-12-15).
--
-- X's search answered 503 from 12 Dec, and AI Watch got no X posts from 10 Dec. The
-- provider's timeline endpoint reads one account's posts by its numeric user id
-- (contract/industry_ai.yaml `watch.x_read`). Two things are stored for it:
--
-- `iai_x_account`: each watched handle's user id, looked up once and kept, so a run
-- spends on lookups only for a newly listed account. Lower-cased handle; the id is
-- the account's own and survives a rename. Written by
-- collect/industry_ai/store.py `save_x_accounts`, read by `x_accounts`.
--
-- `iai_item.thread_parts`: a thread on X is the author's first post and their own
-- replies under it. The timeline returns every part; they are joined onto the first
-- post (`harvest.fold_threads`), and this records how many posts were joined. 1 = a
-- post on its own; NULL = not read from a timeline (search, other platforms).
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the iai-22 PR, immediately after
-- the merge, announced the same day (CLAUDE.md, Conventions). The run script refuses
-- before any request on a database without it (`store.missing_columns`).
-- Run twice, it changes nothing. No transaction control here: the runner owns it.

CREATE TABLE IF NOT EXISTS iai_x_account (
  handle        text PRIMARY KEY,
  user_id       text NOT NULL,
  screen_name   text,
  looked_up_at  timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE iai_item ADD COLUMN IF NOT EXISTS thread_parts integer;
