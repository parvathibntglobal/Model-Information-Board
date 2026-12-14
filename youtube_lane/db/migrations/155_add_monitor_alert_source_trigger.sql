-- Migration 155: Add 'monitor_alert' to source_trigger CHECK + monitor_id column
-- Extends ai_pis_query_suggestions to support monitor-triggered suggestions.
-- Adds monitor_id FK so each suggestion can be linked back to the monitor that created it.

BEGIN;

-- 1. Drop the existing CHECK constraint on source_trigger (from migration 134)
ALTER TABLE ai_pis_query_suggestions
    DROP CONSTRAINT ai_pis_query_suggestions_source_trigger_check;

-- 2. Re-add with 'monitor_alert' included
ALTER TABLE ai_pis_query_suggestions
    ADD CONSTRAINT ai_pis_query_suggestions_source_trigger_check
    CHECK (source_trigger IN ('new_content', 'profile_change', 'query_followup', 'conversation_followup', 'manual', 'monitor_alert'));

-- 3. Add monitor_id column to link suggestions back to the originating monitor
ALTER TABLE ai_pis_query_suggestions
    ADD COLUMN IF NOT EXISTS monitor_id UUID REFERENCES user_monitors(monitor_id) ON DELETE SET NULL;

-- 4. Index for efficient lookup by monitor
CREATE INDEX IF NOT EXISTS idx_ai_pis_query_suggestions_monitor_id
    ON ai_pis_query_suggestions(monitor_id);

COMMIT;
