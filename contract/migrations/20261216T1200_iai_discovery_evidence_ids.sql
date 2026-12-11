-- ACCOUNT DISCOVERY, seventh migration: two fixes after the third local run (PROPOSED,
-- feat/iai-account-discovery, Parvathi 2026-12-11).
--
-- 1. EACH POST COUNTS ONCE A WEEK: the ids of the posts a watched author's weekly
--    points were counted from. Runs overlap by `search.window_overlap_hours`, and the
--    week's points add up across runs; without the ids, three runs on one day counted
--    the same posts three times (306 watched authors promoted to a lookup at once).
-- 2. A RATING OUTLIVES ITS CANDIDATE ROW: an account the judge rates under the bar is
--    set aside, and its candidate row goes; the foreign key deleted its rating with it,
--    so the ratings table kept only kept accounts. The rating now stays (the hand check
--    reads it); retention removes a rating with neither a candidate nor a set-aside row.
--
-- Run twice, it changes nothing.

ALTER TABLE iai_sighting ADD COLUMN IF NOT EXISTS post_ids text[] NOT NULL DEFAULT '{}';

ALTER TABLE iai_discovery_rating
  DROP CONSTRAINT IF EXISTS iai_discovery_rating_platform_account_id_fkey;
