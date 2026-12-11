-- Migration 009: Create sessions table and optionally link videos to sessions

BEGIN;

-- Ensure uuid extension is present
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- 1) Sessions table for tracking batch/pipeline runs
CREATE TABLE IF NOT EXISTS sessions (
    session_id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    status TEXT NOT NULL,
    message TEXT,
    progress INTEGER DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Helpful status index
CREATE INDEX IF NOT EXISTS idx_sessions_status ON sessions (status);

-- 2) Optional link: tag videos to their originating session
ALTER TABLE videos
    ADD COLUMN IF NOT EXISTS session_id UUID;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM   information_schema.table_constraints
        WHERE  constraint_name = 'fk_videos_session'
           AND table_name = 'videos'
    ) THEN
        ALTER TABLE videos
            ADD CONSTRAINT fk_videos_session
            FOREIGN KEY (session_id)
            REFERENCES sessions (session_id)
            ON DELETE SET NULL;
    END IF;
END
$$;

CREATE INDEX IF NOT EXISTS idx_videos_session_id ON videos (session_id);

COMMIT;