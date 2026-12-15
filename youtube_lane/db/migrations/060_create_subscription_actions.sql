-- Migration: 060_create_subscription_actions.sql
-- Purpose: Audit successful channel subscriptions to enforce per-hour and per-day limits.
-- The application counts rows from this table within rolling windows.

BEGIN;

CREATE TABLE IF NOT EXISTS subscription_actions (
    id BIGSERIAL PRIMARY KEY,
    channel_id TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Time-based lookups for rolling window rate limits
CREATE INDEX IF NOT EXISTS idx_subscription_actions_created_at
    ON subscription_actions (created_at);

-- Optional: filter/reporting by channel
CREATE INDEX IF NOT EXISTS idx_subscription_actions_channel_id
    ON subscription_actions (channel_id);

COMMIT;