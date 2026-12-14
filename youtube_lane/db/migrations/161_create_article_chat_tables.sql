-- Migration 161: Article chat tables for "Ask about this article"
-- Supports multi-turn Q&A grounded in a specific article's content.

CREATE TABLE IF NOT EXISTS article_chat_conversations (
    conversation_id  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id          TEXT NOT NULL,
    yt_video_id      VARCHAR(11) NOT NULL REFERENCES videos(yt_video_id) ON DELETE CASCADE,
    article_id       INTEGER NOT NULL REFERENCES video_articles(article_id) ON DELETE CASCADE,
    status           TEXT NOT NULL DEFAULT 'active'
                     CHECK (status IN ('active', 'closed')),
    message_count    INTEGER NOT NULL DEFAULT 0,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_article_chat_conv_user
    ON article_chat_conversations (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_article_chat_conv_article
    ON article_chat_conversations (article_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_article_chat_conv_video
    ON article_chat_conversations (yt_video_id);

CREATE TABLE IF NOT EXISTS article_chat_messages (
    message_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id  UUID NOT NULL REFERENCES article_chat_conversations(conversation_id) ON DELETE CASCADE,
    role             TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content          TEXT NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_article_chat_messages_conv
    ON article_chat_messages (conversation_id, created_at);
