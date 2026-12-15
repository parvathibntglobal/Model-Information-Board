-- Migration 130: Create ai_pis_query_suggestions and ai_pis_suggestion_interactions tables
-- Supports the dashboard query suggestions feature: conversational, profile-aware nudges
-- that hand off to the chat system when accepted.

BEGIN;

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- -------------------------------------------------------------------------
-- 1. Suggestions table
-- -------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ai_pis_query_suggestions (
    suggestion_id    UUID          PRIMARY KEY DEFAULT gen_random_uuid(),
    profile_id       UUID          REFERENCES ai_pis_user_profiles(user_id) ON DELETE CASCADE,
    display_message  TEXT          NOT NULL,
    context_summary  TEXT,
    seed_params      JSONB         NOT NULL DEFAULT '{}'::JSONB,
    source           TEXT          NOT NULL CHECK (source IN ('admin', 'agent')),
    source_trigger   TEXT          CHECK (source_trigger IN ('new_content', 'profile_change', 'query_followup', 'manual')),
    priority         INT           NOT NULL DEFAULT 3 CHECK (priority BETWEEN 1 AND 4),
    tags             TEXT[]        NOT NULL DEFAULT '{}',
    is_active        BOOLEAN       NOT NULL DEFAULT TRUE,
    expires_at       TIMESTAMPTZ,
    staleness_days   INT           NOT NULL DEFAULT 14,
    data_window_start TIMESTAMPTZ,
    data_window_end   TIMESTAMPTZ,
    created_at       TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ   NOT NULL DEFAULT NOW()
);

-- Fast lookup: active suggestions for a specific profile
CREATE INDEX IF NOT EXISTS idx_suggestions_profile_active
    ON ai_pis_query_suggestions (profile_id, priority)
    WHERE is_active = TRUE;

-- Expiry cleanup: find suggestions past their expires_at
CREATE INDEX IF NOT EXISTS idx_suggestions_expires
    ON ai_pis_query_suggestions (expires_at)
    WHERE expires_at IS NOT NULL AND is_active = TRUE;

-- Source filter (admin vs agent)
CREATE INDEX IF NOT EXISTS idx_suggestions_source
    ON ai_pis_query_suggestions (source);

COMMENT ON TABLE ai_pis_query_suggestions IS
    'Dashboard query suggestions: conversational nudges per profile. '
    'Accepted suggestions hand off to ai_pis_conversations (chat system).';

COMMENT ON COLUMN ai_pis_query_suggestions.profile_id IS
    'Target profile. NULL = global suggestion visible to all profiles.';

COMMENT ON COLUMN ai_pis_query_suggestions.display_message IS
    'Conversational nudge shown on dashboard, e.g. "3 new videos about LangChain — shall I summarize?"';

COMMENT ON COLUMN ai_pis_query_suggestions.context_summary IS
    'Background context passed to chat agent when accepted. Not shown to user directly.';

COMMENT ON COLUMN ai_pis_query_suggestions.seed_params IS
    'Pre-populated chat params: {output_type, topic_ids[], entity_refs[], query_hint}';

COMMENT ON COLUMN ai_pis_query_suggestions.source_trigger IS
    'What triggered this suggestion: new_content, profile_change, query_followup, or manual (admin).';

COMMENT ON COLUMN ai_pis_query_suggestions.staleness_days IS
    'For evergreen suggestions (expires_at IS NULL): deprioritize after N days without interaction.';

COMMENT ON COLUMN ai_pis_query_suggestions.data_window_start IS
    'Start of the content/data time window used to generate this suggestion. '
    'Prevents regenerating suggestions from the same data range.';

COMMENT ON COLUMN ai_pis_query_suggestions.data_window_end IS
    'End of the content/data time window. Together with data_window_start, '
    'identifies exactly which period of topics/queries informed this suggestion.';

-- -------------------------------------------------------------------------
-- 2. Interactions table
-- -------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ai_pis_suggestion_interactions (
    interaction_id   SERIAL        PRIMARY KEY,
    suggestion_id    UUID          NOT NULL REFERENCES ai_pis_query_suggestions(suggestion_id) ON DELETE CASCADE,
    profile_id       UUID          NOT NULL REFERENCES ai_pis_user_profiles(user_id) ON DELETE CASCADE,
    action           TEXT          NOT NULL CHECK (action IN ('accepted', 'dismissed', 'expired')),
    conversation_id  UUID          REFERENCES ai_pis_conversations(conversation_id) ON DELETE SET NULL,
    created_at       TIMESTAMPTZ   NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_interactions_suggestion
    ON ai_pis_suggestion_interactions (suggestion_id);

CREATE INDEX IF NOT EXISTS idx_interactions_profile
    ON ai_pis_suggestion_interactions (profile_id);

COMMENT ON TABLE ai_pis_suggestion_interactions IS
    'Tracks user actions on suggestions: accepted (→ chat), dismissed, or auto-expired. '
    'Feeds the continuous learning loop for suggestion quality.';

COMMENT ON COLUMN ai_pis_suggestion_interactions.conversation_id IS
    'Links to the chat conversation created when user accepted the suggestion.';

COMMIT;
