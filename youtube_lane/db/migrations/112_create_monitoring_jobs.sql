-- Migration 112: Create monitoring_jobs table
-- Addresses: T2-9 — per-user monitoring activation (Module 9.8)
-- Audit §10 STEP 9: after a query report is generated, the user can activate
-- ongoing monitoring to receive alerts when new content matches the query.

BEGIN;

CREATE TABLE IF NOT EXISTS monitoring_jobs (
  id              SERIAL      PRIMARY KEY,
  user_id         UUID        NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  query_id        INTEGER,                              -- FK to ai_pis_queries if applicable
  label           TEXT        NOT NULL,                 -- human-readable label for the monitor
  keyword_ids     JSONB       NOT NULL DEFAULT '[]',    -- array of relevance_keywords.id values to watch
  channel_ids     JSONB       NOT NULL DEFAULT '[]',    -- array of yt_channel_id strings to watch
  match_mode      TEXT        NOT NULL DEFAULT 'any'
                              CHECK (match_mode IN ('any', 'all')),
                                                        -- 'any': alert if any keyword matches; 'all': require all
  notify_email    BOOLEAN     NOT NULL DEFAULT FALSE,
  notify_in_app   BOOLEAN     NOT NULL DEFAULT TRUE,
  is_active       BOOLEAN     NOT NULL DEFAULT TRUE,
  last_checked_at TIMESTAMPTZ,
  last_alerted_at TIMESTAMPTZ,
  check_interval_hours INTEGER NOT NULL DEFAULT 24,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_monitoring_jobs_user
  ON monitoring_jobs (user_id)
  WHERE is_active = TRUE;

CREATE INDEX IF NOT EXISTS idx_monitoring_jobs_active_check
  ON monitoring_jobs (last_checked_at ASC NULLS FIRST)
  WHERE is_active = TRUE;

COMMENT ON TABLE monitoring_jobs IS
  'Per-user ongoing monitoring configurations. Each row represents a watcher '
  'that periodically checks for new video content matching a set of keywords '
  'or channels. Activated after an AI PIS query report is generated (Module 9.8). '
  'The scheduler checks is_active=TRUE rows ordered by last_checked_at to find '
  'jobs due for their next check.';

COMMENT ON COLUMN monitoring_jobs.keyword_ids IS
  'JSON array of integer IDs referencing relevance_keywords.id. '
  'New selected videos whose matched_keywords overlap with this set trigger an alert.';

COMMENT ON COLUMN monitoring_jobs.channel_ids IS
  'JSON array of yt_channel_id strings. New selected videos from these channels trigger an alert.';

COMMIT;
