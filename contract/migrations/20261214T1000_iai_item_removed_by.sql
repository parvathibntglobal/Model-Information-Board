-- WHAT REDDIT SAID ABOUT A REMOVED POST (iai-18, Parvathi 2026-12-14, #747 review point 3).
--
-- `removed_by` holds Reddit's own `removed_by_category` for a post ("moderator",
-- "deleted", "reddit"...), '' when Reddit reported the field empty (not removed), NULL
-- when the payload did not carry it (the stored answer then stands). Before this, the
-- harvest wrote "[removed]" over a removed post's text, and with no raw store that text
-- could never come back - not even if Reddit restored the post. Now the text is kept,
-- the field is refreshed every time the post is seen again, and the run that sees the
-- change labels the post again (so a post removed after it was first read is caught,
-- and a restored one comes back); the filter drops on the field.
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges #747, immediately after the merge,
-- sixth in its order, announced the same day (CLAUDE.md, Conventions).
-- Run twice, it changes nothing. No transaction control here: the runner owns it.

ALTER TABLE iai_item ADD COLUMN IF NOT EXISTS removed_by text;
