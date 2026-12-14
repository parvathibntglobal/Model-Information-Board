-- AI WATCH'S "WHAT KIND OF POST" GETS A spend_ledger STAGE (iai-17 stage 7, shadow;
-- feat/iai-watch-quality-filters, Parvathi 2026-12-11).
--
-- Every call judge/industry_ai/kind_read.py makes is a ledger row of stage 'iai_kind'.
-- ADDED TO WHATEVER LIST THE DATABASE HOLDS, at its end: a fixed list here would drop
-- a stage another branch added (20261211T1200 added 'browser_feed' the same way main
-- holds it). Named to sort after 20261211T1200, so a fresh database and the shared one
-- end with the same list, in the same order as contract/tables.sql.
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR that carries it,
-- immediately after the merge, announced the same day (CLAUDE.md, Conventions).
-- Run twice, it changes nothing. No transaction control here: the runner owns it.

DO $$
DECLARE
  def text;
BEGIN
  SELECT pg_get_constraintdef(oid) INTO def FROM pg_constraint
   WHERE conname = 'spend_ledger_stage_ck' AND conrelid = 'spend_ledger'::regclass;
  IF def IS NULL THEN
    RAISE EXCEPTION 'spend_ledger_stage_ck is missing: apply the earlier migrations first';
  END IF;
  IF position('''iai_kind''' in def) > 0 THEN
    RETURN;
  END IF;
  IF position('::text])' in def) = 0 THEN
    RAISE EXCEPTION 'spend_ledger_stage_ck is not the stage = ANY (ARRAY[...]) form: %', def;
  END IF;
  ALTER TABLE spend_ledger DROP CONSTRAINT spend_ledger_stage_ck;
  EXECUTE 'ALTER TABLE spend_ledger ADD CONSTRAINT spend_ledger_stage_ck '
       || replace(def, '::text])', '::text, ''iai_kind''::text])');
END $$;
