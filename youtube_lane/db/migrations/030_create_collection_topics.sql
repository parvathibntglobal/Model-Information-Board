-- 030_create_collection_topics.sql: Topics planned for each collection
-- Requires: collections table

BEGIN;

CREATE TABLE IF NOT EXISTS collection_topics (
    collection_id UUID NOT NULL REFERENCES collections (id) ON DELETE CASCADE,
    topic_idx INT NOT NULL,
    topic_title TEXT NOT NULL,
    keywords TEXT[],
    dwell_minutes INT NOT NULL,
    rationale TEXT,
    score NUMERIC(6,3),
    video_ids TEXT[],
    video_reasons TEXT[],
    topic_selection_reason TEXT,
    dwell_time_decision TEXT,
    importance_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (collection_id, topic_idx)
);

CREATE INDEX IF NOT EXISTS idx_collection_topics_collection ON collection_topics (collection_id);

COMMIT;