-- THE YOUTUBE LANE'S MODEL STEPS GET A spend_ledger STAGE (anooj, 2026-12-17).
--
-- The lane's model steps (selection, keyword mining, caption articles and its
-- classifiers) have been answered by Claude Code by hand since 2026-12-11, at no
-- cost. They move to a paid model on the board's OpenRouter key. CLAUDE.md's entry
-- for those steps says an API caller needs spend_ledger rows, with a stage of its
-- own, before it runs; this is that stage. scripts/yt_lane_spend.py writes one row
-- per call from the lane gate's record, at the cost OpenRouter reported.
-- 'browser_feed' is not reused: it means Jev's shadow answers on feed posts, and a
-- ledger read by stage would then file the lane's selection under Jev.
--
-- ADDED TO WHATEVER LIST THE DATABASE HOLDS, at its end, as 20261216T1000 did: a
-- fixed list here would drop a stage another branch added.
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR that adds this file,
-- immediately after the merge, announced the same day (CLAUDE.md, Conventions).
-- The lane's model stays by hand until it has run: scripts/yt_lane_spend.py
-- --apply refuses to report success while the table's CHECK refuses the stage.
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
  IF position('''yt_lane''' in def) > 0 THEN
    RETURN;
  END IF;
  IF position('::text])' in def) = 0 THEN
    RAISE EXCEPTION 'spend_ledger_stage_ck is not the stage = ANY (ARRAY[...]) form: %', def;
  END IF;
  ALTER TABLE spend_ledger DROP CONSTRAINT spend_ledger_stage_ck;
  EXECUTE 'ALTER TABLE spend_ledger ADD CONSTRAINT spend_ledger_stage_ck '
       || replace(def, '::text])', '::text, ''yt_lane''::text])');
END $$;
