-- Migration 156: Add source_query_id to user_monitors
-- Tracks which query originally created a monitor, for traceability.

BEGIN;

ALTER TABLE user_monitors
    ADD COLUMN IF NOT EXISTS source_query_id UUID REFERENCES ai_pis_queries(query_id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_user_monitors_source_query_id
    ON user_monitors(source_query_id);

COMMENT ON COLUMN user_monitors.source_query_id IS
    'The query_id that originally created this monitor (for traceability).';

COMMIT;
