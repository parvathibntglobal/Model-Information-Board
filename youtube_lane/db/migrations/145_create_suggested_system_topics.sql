-- Migration 145: Create suggested_system_topics table
-- LLM or user-suggested new system topics pending admin review

CREATE TABLE IF NOT EXISTS suggested_system_topics (
    id               SERIAL PRIMARY KEY,
    name             TEXT NOT NULL,
    suggested_by     VARCHAR(30) DEFAULT 'llm',
    source_video_id  TEXT,
    reason           TEXT,
    status           VARCHAR(20) DEFAULT 'pending',
    reviewed_by      TEXT,
    reviewed_at      TIMESTAMPTZ,
    created_at       TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_suggested_system_topics_pending
    ON suggested_system_topics (status) WHERE status = 'pending';

COMMENT ON TABLE suggested_system_topics IS 'Suggested new system topics from LLM or users, pending admin approval. Status: pending, approved, rejected.';
