-- 019_create_collection_videos.sql: mapping of selected videos per collection

BEGIN;

CREATE TABLE IF NOT EXISTS collection_videos (
    collection_id UUID NOT NULL REFERENCES collections (id) ON DELETE CASCADE,
    yt_video_id TEXT NOT NULL REFERENCES videos (yt_video_id) ON DELETE CASCADE,
    selected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reason TEXT,
    score NUMERIC(6,3),
    PRIMARY KEY (collection_id, yt_video_id)
);

CREATE INDEX IF NOT EXISTS idx_collection_videos_collection ON collection_videos (collection_id);
CREATE INDEX IF NOT EXISTS idx_collection_videos_video ON collection_videos (yt_video_id);

COMMIT;