-- A PERSON'S DECISION TO TRUST A YOUTUBE CHANNEL, OR TAKE TRUST AWAY, FROM TO DO
-- (PROPOSED 2026-12-16, anooj, feat/channel-trust-suggestions; for Parvathi's review).
--
-- Admin -> Browser sources -> To do suggests trusting a channel whose articles a
-- person has approved often enough, and taking trust away from a trusted one whose
-- articles are rejected often enough (contract/lane_trust.yaml says when;
-- judge/lane_trust.py computes it from the copy). The suggestion changes nothing.
-- A person's answer is stored HERE; scripts/sync_lane_admin.py, on the lane's
-- machine, applies a trust / untrust at its next copy through the lane's own
-- youtube_lane/port/channel_trust.py, which sets channels.trust_tag, and closes the
-- row with the tag written or the error that stopped it.
--
-- A NEW TABLE, NOT A KIND IN lane_decision: that table's CHECKs are unnamed and its
-- platform CHECK lists the feeds only. This one's CHECKs are named, so X and Reddit
-- account trust can be added later with one ALTER of the platform CHECK.
--
--   decision_id     row id
--   platform        'youtube' (the only one built)
--   target          the channel's YouTube id (UC...), as the lane's channels table holds it
--   decision        trust     set trust_tag to 'trusted'
--                   untrust   set trust_tag to contract/lane_trust.yaml untrust_to
--                   keep      "Not now": change nothing; the suggestion stays hidden
--                             until the channel has min_decided more decisions.
--                             Closed when stored (applied_status 'kept'): the lane
--                             has nothing to apply.
--   approved        the channel's approved articles when the person decided
--   rejected        the channel's rejected articles when the person decided
--   tag_before      the channel's trust_tag in the board's copy when the person
--                   decided; the lane refuses to apply when its tag is now different
--                   (the person decided on something that has changed)
--   decided_by      the name the person typed; required, as for every Admin decision
--   note            optional, the person's words
--   decided_at      when the button was pressed
--   applied_at      when the lane applied it (or when a keep was stored); NULL while it waits
--   applied_status  the tag the lane wrote, or 'kept'
--   apply_error     why the lane could not apply it; the row stays closed and the page
--                   shows the error, so a person decides again
--
-- AT MOST ONE OPEN DECISION A CHANNEL (the partial unique index); an applied row is
-- history and is never changed again.
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR adding it, immediately
-- after the merge, announced the same day (CLAUDE.md, Conventions). Run twice, it
-- changes nothing. No transaction control here: the runner owns it.

CREATE TABLE IF NOT EXISTS lane_trust_decision (
    decision_id     bigserial PRIMARY KEY,
    platform        text NOT NULL
                    CONSTRAINT lane_trust_decision_platform_check CHECK (platform IN ('youtube')),
    target          text NOT NULL
                    CONSTRAINT lane_trust_decision_target_check CHECK (length(btrim(target)) > 0),
    decision        text NOT NULL
                    CONSTRAINT lane_trust_decision_decision_check
                    CHECK (decision IN ('trust', 'untrust', 'keep')),
    approved        integer NOT NULL
                    CONSTRAINT lane_trust_decision_approved_check CHECK (approved >= 0),
    rejected        integer NOT NULL
                    CONSTRAINT lane_trust_decision_rejected_check CHECK (rejected >= 0),
    tag_before      text NOT NULL
                    CONSTRAINT lane_trust_decision_tag_before_check
                    CHECK (length(btrim(tag_before)) > 0),
    decided_by      text NOT NULL
                    CONSTRAINT lane_trust_decision_decided_by_check
                    CHECK (length(btrim(decided_by)) > 0),
    note            text,
    decided_at      timestamptz NOT NULL DEFAULT now(),
    applied_at      timestamptz,
    applied_status  text,
    apply_error     text,
    CONSTRAINT lane_trust_decision_keep_check
        CHECK (decision <> 'keep' OR (applied_at IS NOT NULL AND applied_status = 'kept')),
    CONSTRAINT lane_trust_decision_open_check
        CHECK (applied_at IS NOT NULL OR (applied_status IS NULL AND apply_error IS NULL)),
    CONSTRAINT lane_trust_decision_closed_check
        CHECK (applied_at IS NULL OR applied_status IS NOT NULL OR apply_error IS NOT NULL)
);

CREATE UNIQUE INDEX IF NOT EXISTS lane_trust_decision_open_uq
    ON lane_trust_decision (platform, target) WHERE applied_at IS NULL;

CREATE INDEX IF NOT EXISTS lane_trust_decision_target_idx
    ON lane_trust_decision (platform, target, decided_at DESC);
