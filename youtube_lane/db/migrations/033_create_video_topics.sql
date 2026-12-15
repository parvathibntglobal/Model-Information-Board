-- Migration: Create video_topics table for storing topic clustering results
-- This table stores one row per unique topic per video from ClusteringAgent.
-- Fields:
-- - yt_video_id, title: Primary key (topic unique per video)
-- - summary, detailed_summary: Topic descriptions (summary aliases to detailed_summary)
-- - start_time, end_time: Overall min/max time span across all segments for quick access (computed from segments_json; useful for querying/UI without JSON parsing)
-- - reasoning: Overall reasoning for topic grouping
-- - personas: JSONB array of relevant personas (common to topic)
-- - segments_json: JSONB array of segments [{start_time, end_time, reasoning, ...}] (individual times here)
-- - tags_json: JSONB array of tags (common to topic)
-- Matches modified INSERT in transcribe_api.py after removing unused tag/score/importance.

CREATE TABLE IF NOT EXISTS video_topics (
    yt_video_id VARCHAR(11) NOT NULL,
    title TEXT NOT NULL,
    summary TEXT,
    start_time TEXT,
    end_time TEXT,
    reasoning TEXT,
    personas JSONB,
    detailed_summary TEXT,
    segments_json JSONB,
    tags_json JSONB,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (yt_video_id, title),
    FOREIGN KEY (yt_video_id) REFERENCES videos(yt_video_id) ON DELETE CASCADE
);

-- Create index for efficient querying by video
CREATE INDEX IF NOT EXISTS idx_video_topics_yt_video_id ON video_topics (yt_video_id);
