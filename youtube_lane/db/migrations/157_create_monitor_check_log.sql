-- Migration 157: Create monitor_check_log table
-- Tracks every cron check run per monitor for admin visibility.

CREATE TABLE IF NOT EXISTS monitor_check_log (
    log_id          BIGSERIAL       PRIMARY KEY,
    monitor_id      UUID            NOT NULL REFERENCES user_monitors(monitor_id) ON DELETE CASCADE,
    user_id         UUID            NOT NULL,
    label           TEXT,
    checked_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    topics_scanned  INTEGER         NOT NULL DEFAULT 0,
    candidates_found INTEGER        NOT NULL DEFAULT 0,
    confirmed_count INTEGER         NOT NULL DEFAULT 0,
    alert_fired     BOOLEAN         NOT NULL DEFAULT FALSE,
    detail_query_id UUID,
    llm_enabled     BOOLEAN         NOT NULL DEFAULT TRUE,
    duration_ms     INTEGER,
    error           TEXT,
    created_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

-- Index: fetch runs for a specific monitor (admin detail page)
CREATE INDEX IF NOT EXISTS idx_monitor_check_log_monitor
    ON monitor_check_log (monitor_id, checked_at DESC);

-- Index: global run history ordered by time (admin dashboard)
CREATE INDEX IF NOT EXISTS idx_monitor_check_log_checked
    ON monitor_check_log (checked_at DESC);

-- Index: filter by user
CREATE INDEX IF NOT EXISTS idx_monitor_check_log_user
    ON monitor_check_log (user_id, checked_at DESC);
