-- Migration 134: Expand source column to distinguish cron / chat / api origins
-- Also adds 'conversation_followup' to source_trigger for post-chat suggestions.

BEGIN;

-- 1. Drop old CHECK constraints first
ALTER TABLE ai_pis_query_suggestions
    DROP CONSTRAINT IF EXISTS ai_pis_query_suggestions_source_check;

ALTER TABLE ai_pis_query_suggestions
    DROP CONSTRAINT IF EXISTS ai_pis_query_suggestions_source_trigger_check;

-- 2. Migrate existing data BEFORE adding new constraints
UPDATE ai_pis_query_suggestions SET source = 'cron' WHERE source = 'agent';
UPDATE ai_pis_query_suggestions SET source = 'api'  WHERE source = 'admin';

-- 3. Add new CHECK constraints
ALTER TABLE ai_pis_query_suggestions
    ADD CONSTRAINT ai_pis_query_suggestions_source_check
    CHECK (source IN ('cron', 'chat', 'api'));

ALTER TABLE ai_pis_query_suggestions
    ADD CONSTRAINT ai_pis_query_suggestions_source_trigger_check
    CHECK (source_trigger IN ('new_content', 'profile_change', 'query_followup', 'conversation_followup', 'manual'));

COMMENT ON COLUMN ai_pis_query_suggestions.source IS
    'Origin of the suggestion: cron (scheduled agent), chat (post-conversation), api (admin/manual).';

COMMIT;
