-- Migration 110: Create credibility_review_queue table
-- Addresses: T2-7 — human review queue for channels crossing automated trust thresholds
-- Used by: channel_trust_review_cron.py (demote_low_performing_channels, queue_stale_channels)
-- Referenced in: Audit §7

BEGIN;

CREATE TABLE IF NOT EXISTS credibility_review_queue (
  id              SERIAL      PRIMARY KEY,
  yt_channel_id   TEXT        NOT NULL,
  reason          TEXT        NOT NULL CHECK (reason IN (
                                'auto_demoted',
                                'stale_channel',
                                'manual_flag',
                                'low_engagement',
                                'suspected_spam'
                              )),
  notes           TEXT,
  reviewed        BOOLEAN     NOT NULL DEFAULT FALSE,
  reviewed_by     TEXT,
  reviewed_at     TIMESTAMPTZ,
  resolution      TEXT        CHECK (resolution IS NULL OR resolution IN (
                                'reinstated',
                                'confirmed_demotion',
                                'unsubscribed',
                                'no_action'
                              )),
  created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT fk_credibility_channel
    FOREIGN KEY (yt_channel_id) REFERENCES channels(yt_channel_id) ON DELETE CASCADE,
  CONSTRAINT uq_credibility_channel
    UNIQUE (yt_channel_id)
);

CREATE INDEX IF NOT EXISTS idx_credibility_review_unreviewed
  ON credibility_review_queue (created_at DESC)
  WHERE reviewed = FALSE;

CREATE INDEX IF NOT EXISTS idx_credibility_review_reason
  ON credibility_review_queue (reason, reviewed);

COMMENT ON TABLE credibility_review_queue IS
  'Channels that have been automatically demoted or flagged as stale and require '
  'human review before any further automated trust changes are applied. '
  'One active row per channel (UNIQUE on yt_channel_id); resolved entries are '
  'kept for audit history by setting reviewed=TRUE.';

COMMENT ON COLUMN credibility_review_queue.reason IS
  'auto_demoted: rolling selection rate fell below threshold; '
  'stale_channel: no new video in >90 days; '
  'manual_flag: flagged by admin; '
  'low_engagement: engagement metrics dropped; '
  'suspected_spam: spam / low-quality signal detected.';

COMMENT ON COLUMN credibility_review_queue.resolution IS
  'reinstated: trust tag restored; '
  'confirmed_demotion: demotion confirmed, no further action; '
  'unsubscribed: channel removed from monitoring; '
  'no_action: reviewed but no change made.';

COMMIT;
