-- 029_create_agent_io_logs.sql: Table to store input and output of agent calls for auditing and debugging

BEGIN;

CREATE TABLE IF NOT EXISTS agent_io_logs (
    id BIGSERIAL PRIMARY KEY,
    collection_id UUID REFERENCES collections (id) ON DELETE CASCADE,  -- NULL for video_selection (pre-collection)
    section TEXT NOT NULL CHECK (section IN ('video_selection', 'topic_selection', 'topic_discussion', 'combine', 'script_review')),
    input JSONB NOT NULL,
    output JSONB NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW() NOT NULL
);

-- Indexes for efficient queries
CREATE INDEX IF NOT EXISTS idx_agent_io_logs_collection_section ON agent_io_logs (collection_id, section);
CREATE INDEX IF NOT EXISTS idx_agent_io_logs_section_created ON agent_io_logs (section, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_agent_io_logs_created_at ON agent_io_logs (created_at DESC);

COMMIT;