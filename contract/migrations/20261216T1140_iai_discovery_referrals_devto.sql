-- ACCOUNT DISCOVERY, fifth migration (PROPOSED, feat/iai-account-discovery,
-- Parvathi 2026-12-11).
--
-- 1. REFERRALS: an account or community a CONFIRMED account points to (a mention, a
--    reply, a subreddit it names), or a member of a Bluesky starter pack or list. One
--    row per (candidate, how it was referred, from where). The lookup queue puts
--    referred accounts first, and the trust score's "Mentioned by others" part counts
--    the distinct accounts referring to it.
-- 2. DEV.TO: an article's author is discovered as a candidate (platform 'devto').
--
-- Run twice, it changes nothing.

CREATE TABLE IF NOT EXISTS iai_referral (
  platform        text NOT NULL,
  account_id      text NOT NULL,
  handle          text,
  -- mention | reply | subreddit_link | starter_pack | list
  via             text NOT NULL,
  -- Where: the referring post or the pack's or list's address.
  ref             text NOT NULL,
  -- Who referred it (a confirmed account; a pack's or list's creator).
  by_platform     text NOT NULL,
  by_account_id   text NOT NULL,
  -- The discovery domains it is referred for.
  domains         text[] NOT NULL DEFAULT '{}',
  run_id          text NOT NULL,
  seen_at         timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (platform, account_id, via, ref),
  CONSTRAINT iai_referral_via_ck CHECK (via IN
    ('mention', 'reply', 'subreddit_link', 'starter_pack', 'list'))
);
CREATE INDEX IF NOT EXISTS iai_referral_acct_idx ON iai_referral (platform, account_id);

ALTER TABLE iai_candidate DROP CONSTRAINT IF EXISTS iai_candidate_platform_ck;
ALTER TABLE iai_candidate ADD CONSTRAINT iai_candidate_platform_ck
  CHECK (platform IN ('x', 'bluesky', 'reddit', 'devto'));

ALTER TABLE iai_source DROP CONSTRAINT IF EXISTS iai_source_platform_ck;
ALTER TABLE iai_source ADD CONSTRAINT iai_source_platform_ck
  CHECK (platform IN ('x', 'bluesky', 'reddit', 'devto'));

ALTER TABLE iai_set_aside DROP CONSTRAINT IF EXISTS iai_set_aside_platform_ck;
ALTER TABLE iai_set_aside ADD CONSTRAINT iai_set_aside_platform_ck
  CHECK (platform IN ('x', 'bluesky', 'reddit', 'devto'));

ALTER TABLE iai_sighting DROP CONSTRAINT IF EXISTS iai_sighting_platform_ck;
ALTER TABLE iai_sighting ADD CONSTRAINT iai_sighting_platform_ck
  CHECK (platform IN ('x', 'bluesky', 'reddit', 'devto'));
