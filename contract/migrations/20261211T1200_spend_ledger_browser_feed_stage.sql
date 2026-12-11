-- JEV ON BROWSER-FEED POSTS GETS A spend_ledger STAGE (2026-12-11, anooj;
-- PROPOSED with #743, CLAUDE.md rule 2, "Jev on browser-feed posts").
--
-- Parvathi's #743 review, condition 4: Jev spends on the board's OpenRouter
-- key, so its spend has to show in one place with everything else on that key
-- (the point of the #640 condition). `scripts/browser_feeds.py` records every
-- answered Jev call as a ledger row of stage 'browser_feed', at the cost
-- OpenRouter reported. It writes the local ledger file only; until this file
-- is applied the database's CHECK would refuse the stage. Once it is,
-- `python scripts/backfill_telemetry.py --apply`, run from the folder that
-- holds that ledger file, sends the rows here (ON CONFLICT DO NOTHING).
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges #743, immediately after
-- the merge, announced the same day (CLAUDE.md, Conventions).
-- No transaction control here: the runner owns the transaction.

ALTER TABLE spend_ledger DROP CONSTRAINT spend_ledger_stage_ck;
ALTER TABLE spend_ledger
  ADD CONSTRAINT spend_ledger_stage_ck CHECK (stage IN ('extract', 'ask', 'blog', 'quiz', 'feed', 'report_picture', 'browser_feed'));
