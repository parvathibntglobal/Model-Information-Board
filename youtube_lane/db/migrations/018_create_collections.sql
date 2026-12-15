-- 018_create_collections.sql: Collections data model
-- Requires: extension "uuid-ossp" and existing table "users"

BEGIN;

-- Create enum for collection categories if not exists
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'collection_category') THEN
        CREATE TYPE collection_category AS ENUM ('STUDENT','LEADER','RESEARCHER','MARKETER');
    END IF;
END $$;

-- Create collections table
CREATE TABLE IF NOT EXISTS collections (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    category collection_category NOT NULL,
    window_minutes INT,
    podcast_time_minutes INT,
    is_repeat BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (window_minutes IS NULL OR window_minutes >= 0),
    CHECK (podcast_time_minutes IS NULL OR podcast_time_minutes >= 0)
);

-- Unique name per user (case-insensitive)
CREATE UNIQUE INDEX IF NOT EXISTS uniq_collections_user_name_ci
    ON collections (user_id, lower(name));

-- Helpful query indexes
CREATE INDEX IF NOT EXISTS idx_collections_user_category
    ON collections (user_id, category);

COMMIT;