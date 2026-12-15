-- THE HOME PAGE'S PICTURES GET A spend_ledger STAGE (anooj, 2026-12-15; #767 review,
-- point 1, Parvathi: the ledger is where the board's spend is read from).
--
-- The home's AI-generated illustrations were made once, by hand, on 2026-12-14, on
-- the board's OpenRouter key: 14 calls, $0.555 as OpenRouter reported. Their record is
-- web/src/design/art/home/manifest.json, and scripts/record_site_pictures_spend.py
-- turns it into one row per call of stage 'site_picture'. No code calls a model for
-- them at run time. 'report_picture' is not reused: it means the News page's
-- analysis pictures, and a ledger read by stage would then file the home under News.
--
-- ADDED TO WHATEVER LIST THE DATABASE HOLDS, at its end, as 20261211T1300 did: a
-- fixed list here would drop a stage another branch added. Named to sort after the
-- migrations main held on 2026-12-15, so a fresh database and the shared one end with
-- the same list, in the same order as contract/tables.sql.
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges #767, immediately after the
-- merge, announced the same day (CLAUDE.md, Conventions); then
-- `python scripts/record_site_pictures_spend.py --apply` against the same database.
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
  IF position('''site_picture''' in def) > 0 THEN
    RETURN;
  END IF;
  IF position('::text])' in def) = 0 THEN
    RAISE EXCEPTION 'spend_ledger_stage_ck is not the stage = ANY (ARRAY[...]) form: %', def;
  END IF;
  ALTER TABLE spend_ledger DROP CONSTRAINT spend_ledger_stage_ck;
  EXECUTE 'ALTER TABLE spend_ledger ADD CONSTRAINT spend_ledger_stage_ck '
       || replace(def, '::text])', '::text, ''site_picture''::text])');
END $$;
