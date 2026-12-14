-- Migration: Create video_topics table for storing clustering results
-- Run this after ensuring the videos table exists

CREATE TABLE IF NOT EXISTS video_topics (
    id SERIAL PRIMARY KEY,
    yt_video_id VARCHAR(11) NOT NULL REFERENCES videos(yt_video_id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    start_time VARCHAR(12) NOT NULL,  -- SRT format: HH:MM:SS,mmm
    end_time VARCHAR(12) NOT NULL,    -- SRT format: HH:MM:SS,mmm
    reasoning TEXT,
    tag TEXT,
    score NUMERIC(3,2) CHECK (score >= 0 AND score <= 1),
    personas TEXT,
    importance INTEGER DEFAULT 0 CHECK (importance >= 0),
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Index for efficient queries
CREATE INDEX IF NOT EXISTS idx_video_topics_yt_video_id ON video_topics(yt_video_id);
CREATE INDEX IF NOT EXISTS idx_video_topics_start_time ON video_topics(start_time);
CREATE INDEX IF NOT EXISTS idx_video_topics_end_time ON video_topics(end_time);

-- Optional: Unique constraint to prevent duplicate topics by time range per video
ALTER TABLE video_topics ADD CONSTRAINT unique_video_topic_time 
    UNIQUE (yt_video_id, start_time, end_time);
