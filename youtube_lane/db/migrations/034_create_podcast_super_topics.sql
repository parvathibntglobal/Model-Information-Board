-- Migration: Create podcast_super_topics table for consolidated super-topics post-clustering.

-- Ensure gen_random_uuid() available
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Create the table
CREATE TABLE IF NOT EXISTS podcast_super_topics (
    super_topic_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id UUID NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    topic_ids JSONB NOT NULL DEFAULT '[]'::JSONB,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- Index for efficient queries by session (guard if session_id exists)
DO $$
BEGIN
  IF EXISTS (
    SELECT 1
    FROM information_schema.columns
    WHERE table_name = 'podcast_super_topics'
      AND column_name = 'session_id'
  ) THEN
    CREATE INDEX IF NOT EXISTS idx_podcast_super_topics_session_id ON podcast_super_topics(session_id);
  END IF;
END $$;

-- Optional: Trigger to update updated_at on changes (if needed)
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ language 'plpgsql';

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_trigger WHERE tgname = 'update_podcast_super_topics_updated_at'
  ) THEN
    CREATE TRIGGER update_podcast_super_topics_updated_at
    BEFORE UPDATE ON podcast_super_topics
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
  END IF;
END $$;

-- Verify creation
COMMENT ON TABLE podcast_super_topics IS 'Consolidated super-topics from video topics, grouped for podcast scripting. Each row links original topic_ids via JSONB.';
