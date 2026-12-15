-- Migration 033: Create normalized tables for video topics, segments, persona insights, and tags
-- This resolves the "video_topics" relation error by creating:
-- 1. topics: Core topics per video with topic_id PK
-- 2. video_topic_segments: Child segments linked by topic_id
-- 3. video_topic_persona_insights: Persona-topic links with importance (mirrors video_persona_insights)
-- 4. video_topic_tags: Topic-tag links with score (extends existing tags table)
-- All operations are idempotent (IF NOT EXISTS). Assumes existing 'personas' and 'tags' tables.
-- FKs cascade on delete for cleanup.

BEGIN;

-- 1. Topics table (one row per topic per video)
CREATE TABLE IF NOT EXISTS topics (
    topic_id SERIAL PRIMARY KEY,
    yt_video_id VARCHAR(11) NOT NULL REFERENCES videos(yt_video_id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    summary TEXT,
    detailed_summary TEXT,
    reasoning TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW() NOT NULL,
    updated_at TIMESTAMPTZ DEFAULT NOW() NOT NULL,
    UNIQUE (yt_video_id, title)  -- Ensure unique titles per video
);

-- Indexes for topics
CREATE INDEX IF NOT EXISTS idx_topics_video ON topics (yt_video_id);
CREATE INDEX IF NOT EXISTS idx_topics_title ON topics (title);

-- Trigger for updated_at
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_proc WHERE proname = 'set_updated_at_timestamp') THEN
        CREATE FUNCTION set_updated_at_timestamp() RETURNS trigger AS $f$
        BEGIN
            NEW.updated_at = NOW();
            RETURN NEW;
        END;
        $f$ LANGUAGE plpgsql;
    END IF;
END $$;

DROP TRIGGER IF EXISTS trg_topics_updated_at ON topics;
CREATE TRIGGER trg_topics_updated_at
    BEFORE UPDATE ON topics
    FOR EACH ROW
    EXECUTE FUNCTION set_updated_at_timestamp();

-- 2. Video topic segments table (one-to-many: topic → segments)
CREATE TABLE IF NOT EXISTS video_topic_segments (
    segment_id SERIAL PRIMARY KEY,
    topic_id INTEGER NOT NULL REFERENCES topics(topic_id) ON DELETE CASCADE,
    segment_order INTEGER NOT NULL,  -- Order within the topic
    start_time TEXT NOT NULL,  -- SRT format or seconds as string
    end_time TEXT NOT NULL,
    reasoning TEXT,
    transcription TEXT,  -- Optional snippet
    created_at TIMESTAMPTZ DEFAULT NOW() NOT NULL,
    updated_at TIMESTAMPTZ DEFAULT NOW() NOT NULL,
    UNIQUE (topic_id, segment_order)  -- Unique order per topic
);

-- Indexes for segments
CREATE INDEX IF NOT EXISTS idx_vts_topic ON video_topic_segments (topic_id);
CREATE INDEX IF NOT EXISTS idx_vts_start_time ON video_topic_segments (start_time);
CREATE INDEX IF NOT EXISTS idx_vts_end_time ON video_topic_segments (end_time);

-- Trigger for updated_at on segments
DROP TRIGGER IF EXISTS trg_vts_updated_at ON video_topic_segments;
CREATE TRIGGER trg_vts_updated_at
    BEFORE UPDATE ON video_topic_segments
    FOR EACH ROW
    EXECUTE FUNCTION set_updated_at_timestamp();

-- 3. Video topic persona insights (many-to-many: topic ↔ persona with importance)
CREATE TABLE IF NOT EXISTS video_topic_persona_insights (
    topic_id INTEGER NOT NULL REFERENCES topics(topic_id) ON DELETE CASCADE,
    persona_slug TEXT NOT NULL REFERENCES personas(slug) ON DELETE CASCADE,
    importance SMALLINT NOT NULL CHECK (importance BETWEEN 1 AND 10),
    verdict TEXT NOT NULL CHECK (verdict IN ('important', 'not important')),
    created_at TIMESTAMPTZ DEFAULT NOW() NOT NULL,
    updated_at TIMESTAMPTZ DEFAULT NOW() NOT NULL,
    PRIMARY KEY (topic_id, persona_slug)
);

-- Indexes for persona insights
CREATE INDEX IF NOT EXISTS idx_vtpi_topic ON video_topic_persona_insights (topic_id);
CREATE INDEX IF NOT EXISTS idx_vtpi_persona ON video_topic_persona_insights (persona_slug);
CREATE INDEX IF NOT EXISTS idx_vtpi_applicable ON video_topic_persona_insights (topic_id) WHERE importance >= 6 AND verdict = 'important';

-- Trigger for updated_at
DROP TRIGGER IF EXISTS trg_vtpi_updated_at ON video_topic_persona_insights;
CREATE TRIGGER trg_vtpi_updated_at
    BEFORE UPDATE ON video_topic_persona_insights
    FOR EACH ROW
    EXECUTE FUNCTION set_updated_at_timestamp();

-- 4. Video topic tags with score (many-to-many: topic ↔ tag with score; assumes existing 'tags' table)
CREATE TABLE IF NOT EXISTS video_topic_tags (
    topic_id INTEGER NOT NULL REFERENCES topics(topic_id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    score INTEGER NOT NULL DEFAULT 0 CHECK (score >= 0),  -- Relevance score
    created_at TIMESTAMPTZ DEFAULT NOW() NOT NULL,
    PRIMARY KEY (topic_id, tag_id)
);

-- Indexes for tags
CREATE INDEX IF NOT EXISTS idx_vtt_topic ON video_topic_tags (topic_id);
CREATE INDEX IF NOT EXISTS idx_vtt_tag ON video_topic_tags (tag_id);
CREATE INDEX IF NOT EXISTS idx_vtt_score ON video_topic_tags (score DESC);

COMMIT;