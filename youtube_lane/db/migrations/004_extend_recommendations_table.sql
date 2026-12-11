-- Migration 004: Extend recommendations table with video metadata columns

BEGIN;

ALTER TABLE recommendations
    ADD COLUMN IF NOT EXISTS watch_url TEXT,
    ADD COLUMN IF NOT EXISTS title TEXT,
    ADD COLUMN IF NOT EXISTS yt_channel_id TEXT,
    ADD COLUMN IF NOT EXISTS channel_name TEXT,
    ADD COLUMN IF NOT EXISTS channel_url TEXT,
    ADD COLUMN IF NOT EXISTS duration_sec INT,
    ADD COLUMN IF NOT EXISTS view_count BIGINT,
    ADD COLUMN IF NOT EXISTS like_count BIGINT,
    ADD COLUMN IF NOT EXISTS comment_count BIGINT,
    ADD COLUMN IF NOT EXISTS is_live BOOLEAN,
    ADD COLUMN IF NOT EXISTS thumbnail_url TEXT,
    ADD COLUMN IF NOT EXISTS raw_payload JSONB,
    ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

UPDATE recommendations AS r
SET
    yt_channel_id = COALESCE(r.yt_channel_id, v.yt_channel_id),
    watch_url = COALESCE(r.watch_url, v.watch_url),
    title = COALESCE(r.title, v.title),
    duration_sec = COALESCE(r.duration_sec, v.duration_sec),
    view_count = COALESCE(r.view_count, v.view_count),
    like_count = COALESCE(r.like_count, v.like_count),
    comment_count = COALESCE(r.comment_count, v.comment_count),
    is_live = COALESCE(r.is_live, v.is_live),
    thumbnail_url = COALESCE(r.thumbnail_url, v.thumbnail_url),
    raw_payload = COALESCE(r.raw_payload, v.raw_payload),
    updated_at = NOW()
FROM videos AS v
WHERE v.yt_video_id = r.yt_video_id;

UPDATE recommendations AS r
SET
    channel_name = COALESCE(r.channel_name, c.name),
    channel_url = COALESCE(r.channel_url, c.custom_url),
    updated_at = NOW()
FROM channels AS c
WHERE c.yt_channel_id = r.yt_channel_id;

UPDATE recommendations
SET
    watch_url = COALESCE(watch_url, context ->> 'watch_url'),
    title = COALESCE(title, context ->> 'title'),
    channel_name = COALESCE(channel_name, context ->> 'channel_name'),
    channel_url = COALESCE(channel_url, context ->> 'channel_url'),
    updated_at = NOW()
WHERE watch_url IS NULL
   OR title IS NULL
   OR channel_name IS NULL
   OR channel_url IS NULL;

UPDATE recommendations
SET created_at = discovered_at
WHERE created_at IS DISTINCT FROM discovered_at;

UPDATE recommendations
SET updated_at = GREATEST(updated_at, discovered_at)
WHERE updated_at < discovered_at;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'uq_recommendations_video_surface_discovered'
    ) THEN
        ALTER TABLE recommendations
            ADD CONSTRAINT uq_recommendations_video_surface_discovered
            UNIQUE (yt_video_id, surface, discovered_at);
    END IF;
END
$$;

CREATE INDEX IF NOT EXISTS idx_recommendations_video_surface
    ON recommendations (yt_video_id, surface);

COMMIT;