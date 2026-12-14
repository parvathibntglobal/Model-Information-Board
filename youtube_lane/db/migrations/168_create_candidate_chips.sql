-- Migration 168: Create candidate_chips HIL queue. Chip labels observed on YouTube's
-- filter bar accumulate here for human review; approved chips are inserted into
-- chip_collection_config and join the rotation.

BEGIN;

CREATE TABLE IF NOT EXISTS candidate_chips (
  id                   SERIAL      PRIMARY KEY,
  chip_label           TEXT        NOT NULL,
  frequency            INTEGER     NOT NULL DEFAULT 1,
  first_seen_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  last_seen_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  reviewed             BOOLEAN     NOT NULL DEFAULT FALSE,
  status               TEXT        NOT NULL DEFAULT 'pending'
                                    CHECK (status IN ('pending', 'approved', 'rejected')),
  notes                TEXT,
  reviewed_at          TIMESTAMPTZ,
  reviewed_by          TEXT,
  promoted_chip_label  TEXT
);

-- Case-insensitive uniqueness so 'AI' and 'ai' collapse to one candidate.
CREATE UNIQUE INDEX IF NOT EXISTS ux_candidate_chips_label_ci
  ON candidate_chips (LOWER(chip_label));

-- Review queue ordering: most-frequent + most-recent pending chips surface first.
CREATE INDEX IF NOT EXISTS idx_candidate_chips_pending
  ON candidate_chips (frequency DESC, last_seen_at DESC)
  WHERE status = 'pending';

-- Generic status filter (admin filters to approved/rejected views).
CREATE INDEX IF NOT EXISTS idx_candidate_chips_status
  ON candidate_chips (status);

COMMENT ON TABLE candidate_chips IS
  'Human-in-the-loop queue for chip labels observed on YouTube''s filter bar. '
  'Chips accumulate here with a frequency count; reviewers approve or reject. '
  'Approved chips are promoted into chip_collection_config and join the rotation.';

COMMENT ON COLUMN candidate_chips.chip_label IS
  'Raw chip label as observed on the YouTube filter bar.';

COMMENT ON COLUMN candidate_chips.frequency IS
  'Number of times this chip has been observed across mining runs.';

COMMENT ON COLUMN candidate_chips.first_seen_at IS
  'Timestamp when this chip was first observed.';

COMMENT ON COLUMN candidate_chips.last_seen_at IS
  'Timestamp when this chip was most recently observed (bumped on each sighting).';

COMMENT ON COLUMN candidate_chips.reviewed IS
  'TRUE once a human has made an approve/reject decision.';

COMMENT ON COLUMN candidate_chips.status IS
  'Review outcome: pending | approved | rejected.';

COMMENT ON COLUMN candidate_chips.reviewed_at IS
  'Timestamp of the review decision; NULL while pending.';

COMMENT ON COLUMN candidate_chips.reviewed_by IS
  'Identifier (email/username) of the reviewer who made the decision.';

COMMENT ON COLUMN candidate_chips.promoted_chip_label IS
  'If approved and promoted into chip_collection_config, the resulting chip_label is recorded here.';

COMMIT;
