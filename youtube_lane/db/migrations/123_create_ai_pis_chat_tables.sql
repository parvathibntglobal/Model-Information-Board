-- Migration 123: Create ai_pis_conversations and ai_pis_messages tables
-- Supports the AI PIS chat interface for multi-turn query refinement

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Conversations table
CREATE TABLE IF NOT EXISTS ai_pis_conversations (
    conversation_id  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id          TEXT NOT NULL,
    query_id         UUID REFERENCES ai_pis_queries(query_id) ON DELETE SET NULL,
    status           TEXT NOT NULL DEFAULT 'active'
                     CHECK (status IN ('active', 'dispatched', 'abandoned')),
    extracted_params JSONB DEFAULT '{}'::JSONB,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_ai_pis_conversations_user
    ON ai_pis_conversations (user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_ai_pis_conversations_status
    ON ai_pis_conversations (status);

COMMENT ON TABLE ai_pis_conversations IS
    'Multi-turn chat conversations for AI PIS query refinement. Links to ai_pis_queries after dispatch.';

-- Messages table
CREATE TABLE IF NOT EXISTS ai_pis_messages (
    message_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id  UUID NOT NULL REFERENCES ai_pis_conversations(conversation_id) ON DELETE CASCADE,
    role             TEXT NOT NULL CHECK (role IN ('user', 'agent')),
    content          TEXT NOT NULL,
    action           TEXT CHECK (action IN ('ask', 'confirm', 'dispatch', 'reply')),
    action_data      JSONB,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_ai_pis_messages_conversation
    ON ai_pis_messages (conversation_id, created_at);

COMMENT ON TABLE ai_pis_messages IS
    'Individual messages within an AI PIS chat conversation. Role is user or agent.';
