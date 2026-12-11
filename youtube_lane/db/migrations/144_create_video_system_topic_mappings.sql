-- Migration 144: Create video_system_topic_mappings table
-- Maps videos to system topics with confidence scores

CREATE TABLE IF NOT EXISTS video_system_topic_mappings (
    id               SERIAL PRIMARY KEY,
    yt_video_id      TEXT NOT NULL REFERENCES videos(yt_video_id) ON DELETE CASCADE,
    system_topic_id  INT NOT NULL REFERENCES system_topics(id) ON DELETE CASCADE,
    confidence       REAL DEFAULT 1.0,
    mapped_by        VARCHAR(30) DEFAULT 'llm',
    created_at       TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (yt_video_id, system_topic_id)
);

CREATE INDEX IF NOT EXISTS idx_video_system_topic_mappings_video
    ON video_system_topic_mappings (yt_video_id);

CREATE INDEX IF NOT EXISTS idx_video_system_topic_mappings_topic
    ON video_system_topic_mappings (system_topic_id);

COMMENT ON TABLE video_system_topic_mappings IS 'Junction table mapping videos to system topics. mapped_by tracks origin: llm, admin, or manual.';
