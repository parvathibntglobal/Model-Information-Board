-- Migration 011: Create session_video_logs table to track per-session per-video status
-- Ensures (session_id, yt_video_id) is unique so a video can appear once per session,
-- and the same video can appear across multiple sessions. The status values align with video_status.

BEGIN;

-- Create table
CREATE TABLE IF NOT EXISTS session_video_logs (
    id BIGSERIAL PRIMARY KEY,
    session_id UUID NOT NULL,
    yt_video_id TEXT NOT NULL,
    current_status video_status NOT NULL DEFAULT 'NEW',
    message TEXT,
    status_updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_session_video UNIQUE (session_id, yt_video_id),
    CONSTRAINT fk_session_video_logs_session
        FOREIGN KEY (session_id)
        REFERENCES sessions (session_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,
    CONSTRAINT fk_session_video_logs_video
        FOREIGN KEY (yt_video_id)
        REFERENCES videos (yt_video_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,
    CONSTRAINT fk_session_video_logs_status
        FOREIGN KEY (current_status)
        REFERENCES video_statuses (status)
        ON UPDATE CASCADE
        ON DELETE RESTRICT
);

-- Helpful indexes
CREATE INDEX IF NOT EXISTS idx_svl_session_id ON session_video_logs (session_id);
CREATE INDEX IF NOT EXISTS idx_svl_yt_video_id ON session_video_logs (yt_video_id);
CREATE INDEX IF NOT EXISTS idx_svl_current_status ON session_video_logs (current_status);
CREATE INDEX IF NOT EXISTS idx_svl_status_updated_at ON session_video_logs (status_updated_at DESC);

COMMIT;