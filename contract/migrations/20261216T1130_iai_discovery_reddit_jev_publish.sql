-- ACCOUNT DISCOVERY, fourth migration (PROPOSED, feat/iai-account-discovery,
-- Parvathi 2026-12-11).
--
-- 1. REDDIT COMMUNITIES: a subreddit is discovered as a candidate (platform
--    'reddit', account_id = the subreddit's name in lower case), so the platform
--    checks take 'reddit'.
-- 2. JEV CONFIRMS: an account that qualified but that Jev reads as mostly not about
--    AI, news or selling is set aside at stage 'jev' ("if jev disagrees why are you
--    saving that candidate").
-- 3. PUBLISHED: the local database is the funnel; only the accounts that pass every
--    gate are copied to the shared database (`--publish`). `published_at` says when
--    this machine last copied the account there; NULL = never.
--
-- Run twice, it changes nothing.

ALTER TABLE iai_candidate DROP CONSTRAINT IF EXISTS iai_candidate_platform_ck;
ALTER TABLE iai_candidate ADD CONSTRAINT iai_candidate_platform_ck
  CHECK (platform IN ('x', 'bluesky', 'reddit'));

ALTER TABLE iai_source DROP CONSTRAINT IF EXISTS iai_source_platform_ck;
ALTER TABLE iai_source ADD CONSTRAINT iai_source_platform_ck
  CHECK (platform IN ('x', 'bluesky', 'reddit'));

ALTER TABLE iai_set_aside DROP CONSTRAINT IF EXISTS iai_set_aside_platform_ck;
ALTER TABLE iai_set_aside ADD CONSTRAINT iai_set_aside_platform_ck
  CHECK (platform IN ('x', 'bluesky', 'reddit'));

ALTER TABLE iai_sighting DROP CONSTRAINT IF EXISTS iai_sighting_platform_ck;
ALTER TABLE iai_sighting ADD CONSTRAINT iai_sighting_platform_ck
  CHECK (platform IN ('x', 'bluesky', 'reddit'));

ALTER TABLE iai_set_aside DROP CONSTRAINT IF EXISTS iai_set_aside_stage_ck;
ALTER TABLE iai_set_aside ADD CONSTRAINT iai_set_aside_stage_ck
  CHECK (stage IN ('search', 'lookup', 'qualify', 'jev'));

ALTER TABLE iai_candidate ADD COLUMN IF NOT EXISTS published_at timestamptz;
