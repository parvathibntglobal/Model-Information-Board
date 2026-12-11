-- Migration 119: Create ai_pis_super_topics and ai_pis_super_topic_members tables
-- Persists consolidated super-topics from the AI PIS pipeline (module 9.5 step 5)

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Super-topics table
CREATE TABLE IF NOT EXISTS ai_pis_super_topics (
    super_topic_id  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    query_id        UUID NOT NULL REFERENCES ai_pis_queries(query_id) ON DELETE CASCADE,
    title           TEXT NOT NULL,
    summary         TEXT,
    merged_key_insights JSONB DEFAULT '[]'::JSONB,
    sources         JSONB DEFAULT '[]'::JSONB,
    date_range      TEXT,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_ai_pis_super_topics_query
    ON ai_pis_super_topics (query_id);

COMMENT ON TABLE ai_pis_super_topics IS
    'Consolidated super-topics produced by topic_consolidation_agent during AI PIS orchestration.';

-- Junction table linking super-topics to their constituent topics
CREATE TABLE IF NOT EXISTS ai_pis_super_topic_members (
    super_topic_id  UUID NOT NULL REFERENCES ai_pis_super_topics(super_topic_id) ON DELETE CASCADE,
    topic_id        INTEGER NOT NULL REFERENCES topics(topic_id) ON DELETE CASCADE,
    PRIMARY KEY (super_topic_id, topic_id)
);

CREATE INDEX IF NOT EXISTS idx_ai_pis_super_topic_members_topic
    ON ai_pis_super_topic_members (topic_id);

COMMENT ON TABLE ai_pis_super_topic_members IS
    'Maps each ai_pis_super_topic to its constituent topics from the topics table.';
