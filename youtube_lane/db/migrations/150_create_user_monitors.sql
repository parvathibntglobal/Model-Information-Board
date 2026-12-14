-- Migration 150: Create user_monitors table for 24/7 monitoring agent
-- Stores per-user monitor definitions with pre-computed keyword sets,
-- check intervals, and high-water mark tracking for efficient cron scans.

BEGIN;

CREATE TABLE IF NOT EXISTS user_monitors (
    monitor_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id             UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    conversation_id     UUID REFERENCES ai_pis_conversations(conversation_id) ON DELETE SET NULL,

    -- What to watch for
    label               TEXT NOT NULL,
    watch_query         TEXT NOT NULL,
    keyword_sets        JSONB NOT NULL DEFAULT '{}',
    watch_entities      JSONB NOT NULL DEFAULT '[]',
    watch_topics        JSONB NOT NULL DEFAULT '[]',

    -- Configuration
    sensitivity         TEXT NOT NULL DEFAULT 'medium'
                        CHECK (sensitivity IN ('low', 'medium', 'high')),
    check_interval_hours INTEGER NOT NULL DEFAULT 6,
    output_type         TEXT NOT NULL DEFAULT 'notification'
                        CHECK (output_type IN ('notification', 'report', 'newsletter')),
    max_alerts_per_day  INTEGER NOT NULL DEFAULT 5,

    -- State tracking
    is_active           BOOLEAN NOT NULL DEFAULT TRUE,
    last_checked_at     TIMESTAMPTZ,
    last_alerted_at     TIMESTAMPTZ,
    last_topic_id       BIGINT,
    alerts_today        INTEGER NOT NULL DEFAULT 0,
    alerts_today_reset_at DATE,

    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Active monitors ordered by least-recently-checked (cron pickup order)
CREATE INDEX IF NOT EXISTS idx_user_monitors_active
    ON user_monitors (last_checked_at ASC NULLS FIRST)
    WHERE is_active = TRUE;

-- Per-user active monitors lookup
CREATE INDEX IF NOT EXISTS idx_user_monitors_user
    ON user_monitors (user_id)
    WHERE is_active = TRUE;

COMMENT ON TABLE user_monitors IS
    '24/7 monitoring agent: each row is a user-defined watch with pre-computed keyword sets. '
    'Cron scans active monitors periodically using last_topic_id as high-water mark.';

COMMIT;
