-- ACCOUNT DISCOVERY, sixth migration: the six-stage rework (PROPOSED,
-- feat/iai-account-discovery, Parvathi 2026-12-11).
--
-- 1. EVIDENCE OVER WEEKS (stage 2): each week's counts of real-work and strong posts
--    beside the kept ones, for queued authors (iai_candidate_week) and watched ones
--    (iai_sighting), and each candidate's current evidence points.
-- 2. TWO NEW SET-ASIDE STAGES: 'profile' (stage 3, before any post is read) and
--    'judge' (stage 5, the quality judge rated it under the bar).
-- 3. THE QUALITY JUDGE'S ANSWERS (stage 5): one row per account, its latest rating,
--    category, the quotes it gave (checked against the account's posts) and why.
--    Replaces Jev for discovery; iai_discovery_kind keeps the answers already given.
--
-- Run twice, it changes nothing.

ALTER TABLE iai_candidate_week ADD COLUMN IF NOT EXISTS real_work integer NOT NULL DEFAULT 0;
ALTER TABLE iai_candidate_week ADD COLUMN IF NOT EXISTS strong integer NOT NULL DEFAULT 0;

ALTER TABLE iai_sighting ADD COLUMN IF NOT EXISTS real_work integer NOT NULL DEFAULT 0;
ALTER TABLE iai_sighting ADD COLUMN IF NOT EXISTS strong integer NOT NULL DEFAULT 0;
ALTER TABLE iai_sighting ADD COLUMN IF NOT EXISTS points real NOT NULL DEFAULT 0;

ALTER TABLE iai_candidate ADD COLUMN IF NOT EXISTS points real;

ALTER TABLE iai_set_aside DROP CONSTRAINT IF EXISTS iai_set_aside_stage_ck;
ALTER TABLE iai_set_aside ADD CONSTRAINT iai_set_aside_stage_ck
  CHECK (stage IN ('search', 'profile', 'lookup', 'qualify', 'jev', 'judge'));

CREATE TABLE IF NOT EXISTS iai_discovery_rating (
  platform     text NOT NULL,
  account_id   text NOT NULL,
  run_id       text NOT NULL,
  -- answered | refused | invalid | failed (failed: no answer; the account waits)
  state        text NOT NULL,
  -- 1-5 on the contract's scale (judge.rating_scale); NULL unless answered
  rating       integer,
  -- One of judge.categories, and an optional second one
  category     text,
  category_2   text,
  -- Up to judge.max_quotes short quotes from the account's posts, each checked to
  -- appear word for word in the posts the judge read
  quotes       jsonb NOT NULL DEFAULT '[]'::jsonb,
  reason       text,
  model        text,
  usd          numeric,
  detail       text,
  rated_at     timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (platform, account_id),
  -- Removed with its candidate (retention), never left behind.
  FOREIGN KEY (platform, account_id) REFERENCES iai_candidate(platform, account_id)
    ON DELETE CASCADE,
  CONSTRAINT iai_discovery_rating_state_ck CHECK (state IN
    ('answered', 'refused', 'invalid', 'failed')),
  CONSTRAINT iai_discovery_rating_rating_ck CHECK (rating IS NULL OR rating BETWEEN 1 AND 5),
  CONSTRAINT iai_discovery_rating_answered_ck CHECK ((state = 'answered') = (rating IS NOT NULL))
);
