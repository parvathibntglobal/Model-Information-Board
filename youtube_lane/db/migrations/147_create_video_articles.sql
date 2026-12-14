-- Migration 144: Create video_articles table for storing LLM-generated articles from video content.
-- Articles are generated automatically after topic generation + enrichment in the transcription pipeline.

CREATE TABLE IF NOT EXISTS video_articles (
    article_id    SERIAL PRIMARY KEY,
    yt_video_id   VARCHAR(11) NOT NULL REFERENCES videos(yt_video_id) ON DELETE CASCADE,
    title         TEXT NOT NULL,
    body          TEXT NOT NULL,
    speaker_map   JSONB DEFAULT '{}',
    status        TEXT NOT NULL DEFAULT 'completed',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(yt_video_id)
);

CREATE INDEX IF NOT EXISTS idx_video_articles_status ON video_articles(status);
CREATE INDEX IF NOT EXISTS idx_video_articles_created_at ON video_articles(created_at DESC);
