-- Migration 149: Track granular pipeline step status per video
-- Used by admin dashboard to show detailed step-by-step progress

BEGIN;

CREATE TABLE IF NOT EXISTS video_pipeline_steps (
    id BIGSERIAL PRIMARY KEY,
    yt_video_id TEXT NOT NULL,
    step TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING',
    message TEXT,
    error TEXT,
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (yt_video_id, step)
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_vps_video ON video_pipeline_steps (yt_video_id);
CREATE INDEX IF NOT EXISTS idx_vps_step ON video_pipeline_steps (step);
CREATE INDEX IF NOT EXISTS idx_vps_status ON video_pipeline_steps (status);

COMMENT ON TABLE video_pipeline_steps IS 'Granular per-step pipeline status for each video. Steps: metadata, download, diarization, transcription, enrichment, article_generation, topic_generation, clustering, category_classification, sponsorship_detection, system_topic_classification, ner';

COMMIT;
