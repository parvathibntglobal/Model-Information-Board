-- Migration 151: Create conversation_updates table for monitor notifications
-- Monitor results are pushed into the conversation thread so users see updates
-- in the same chat interface.

BEGIN;

CREATE TABLE IF NOT EXISTS conversation_updates (
    update_id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id     UUID NOT NULL REFERENCES ai_pis_conversations(conversation_id) ON DELETE CASCADE,
    monitor_id          UUID REFERENCES user_monitors(monitor_id) ON DELETE SET NULL,
    user_id             UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,

    -- Content
    title               TEXT NOT NULL,
    summary             TEXT,
    matched_topics      JSONB NOT NULL DEFAULT '[]',
    detail_query_id     UUID,

    -- State
    is_read             BOOLEAN NOT NULL DEFAULT FALSE,
    is_dismissed        BOOLEAN NOT NULL DEFAULT FALSE,

    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Conversation timeline: recent updates first
CREATE INDEX IF NOT EXISTS idx_conv_updates_conversation
    ON conversation_updates (conversation_id, created_at DESC);

-- Unread badge count: per-user unread & not dismissed
CREATE INDEX IF NOT EXISTS idx_conv_updates_unread
    ON conversation_updates (user_id)
    WHERE is_read = FALSE AND is_dismissed = FALSE;

COMMENT ON TABLE conversation_updates IS
    'Monitor notification updates delivered into conversation threads. '
    'Users see these as in-chat updates from the monitoring agent.';

COMMIT;
