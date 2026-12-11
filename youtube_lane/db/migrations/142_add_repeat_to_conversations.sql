-- Migration 142: Add repeating task fields to ai_pis_conversations
-- Supports event-driven repeating tasks that re-run when new content is available.

ALTER TABLE ai_pis_conversations
    ADD COLUMN IF NOT EXISTS is_repeating  BOOLEAN       DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS repeat_query  TEXT,
    ADD COLUMN IF NOT EXISTS last_run_at   TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS next_check_at TIMESTAMPTZ;

COMMENT ON COLUMN ai_pis_conversations.is_repeating IS
    'TRUE if this task should be re-run when new relevant content is found.';

COMMENT ON COLUMN ai_pis_conversations.repeat_query IS
    'The raw_query to re-run for repeating tasks.';

COMMENT ON COLUMN ai_pis_conversations.last_run_at IS
    'When the last successful re-run completed. Used to scope new content checks.';

COMMENT ON COLUMN ai_pis_conversations.next_check_at IS
    'When to next check for new content. Bumped forward after each check.';

CREATE INDEX IF NOT EXISTS idx_conversations_repeating
    ON ai_pis_conversations (is_repeating, next_check_at)
    WHERE is_repeating = TRUE;
