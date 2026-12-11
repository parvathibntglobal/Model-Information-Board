-- Migration 114: keyword_changes_log
-- Audit log for automated priority changes made by D1 (promote_demote_keywords).
-- Written by keyword_performance_cron.promote_demote_keywords() on every promotion,
-- demotion, or deactivation. Read by GET /api/v1/admin/relevance-keywords/changes.

CREATE TABLE IF NOT EXISTS keyword_changes_log (
    id             SERIAL PRIMARY KEY,
    keyword_id     INTEGER REFERENCES relevance_keywords(id) ON DELETE SET NULL,
    keyword        TEXT NOT NULL,
    action         TEXT NOT NULL CHECK (action IN ('promoted', 'demoted', 'deactivated')),
    from_priority  TEXT,
    to_priority    TEXT,
    reason         TEXT,
    changed_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_keyword_changes_log_changed_at  ON keyword_changes_log (changed_at DESC);
CREATE INDEX IF NOT EXISTS idx_keyword_changes_log_keyword_id  ON keyword_changes_log (keyword_id);
CREATE INDEX IF NOT EXISTS idx_keyword_changes_log_action      ON keyword_changes_log (action);
