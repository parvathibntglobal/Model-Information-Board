-- REDDIT COMMUNITY DISCOVERY: A PERSON'S DECISION (Parvathi, 2026-12-23; for Anooj's
-- review with the account discovery PR). A person verifies or rejects a community on
-- To review, as they do an account (iai_decision), or (2026-12-24) records what they
-- read of a set-aside on the audit list: audit_keep (a genuine community) or
-- audit_agree (rightly set aside), which moves nothing. Append-only; the newest
-- verify or reject per community is the one in force, and iai_community.status
-- carries it. Discovery only: a verified community is added to no list.
CREATE TABLE IF NOT EXISTS iai_community_decision (
  id          bigserial PRIMARY KEY,
  platform    text NOT NULL,
  name        text NOT NULL,
  decision    text NOT NULL,
  -- The industry the person filed it under.
  industry    text,
  reason      text,
  decided_by  text NOT NULL,
  decided_at  timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT iai_community_decision_ck CHECK (decision IN
    ('verified', 'rejected', 'audit_keep', 'audit_agree')),
  CONSTRAINT iai_community_decision_reason_ck CHECK
    (decision <> 'rejected' OR btrim(coalesce(reason, '')) <> ''),
  CONSTRAINT iai_community_decision_community_fk FOREIGN KEY (platform, name)
    REFERENCES iai_community (platform, name)
);
CREATE INDEX IF NOT EXISTS iai_community_decision_idx
  ON iai_community_decision (platform, name, decided_at DESC);
