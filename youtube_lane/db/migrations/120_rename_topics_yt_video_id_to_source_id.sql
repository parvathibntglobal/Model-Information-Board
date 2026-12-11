-- Migration 120: Rename topics.yt_video_id → source_id (idempotent)
-- source_id is a generic identifier for the topic's origin.
-- For source='youtube', source_id = yt_video_id (from videos table).
-- For other sources (e.g. ai_pis), source_id may reference a different entity.

-- 1. Rename the column (only if yt_video_id still exists)
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'topics' AND column_name = 'yt_video_id'
    ) THEN
        ALTER TABLE topics RENAME COLUMN yt_video_id TO source_id;
    END IF;
END $$;

-- 2. Drop the old foreign key constraint (topics_yt_video_id_fkey)
--    Since source_id may not always reference videos, the FK must be removed.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.table_constraints
        WHERE constraint_name = 'topics_yt_video_id_fkey'
          AND table_name = 'topics'
    ) THEN
        ALTER TABLE topics DROP CONSTRAINT topics_yt_video_id_fkey;
    END IF;
END $$;

-- 3. Drop old index and recreate with new column name
DROP INDEX IF EXISTS idx_topics_video;
CREATE INDEX IF NOT EXISTS idx_topics_source_id ON topics (source_id);

-- 4. Update the unique constraint (yt_video_id, title) → (source_id, title)
--    Drop old, create new
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.table_constraints
        WHERE constraint_name = 'topics_yt_video_id_title_key'
          AND table_name = 'topics'
    ) THEN
        ALTER TABLE topics DROP CONSTRAINT topics_yt_video_id_title_key;
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.table_constraints
        WHERE constraint_name = 'topics_source_id_title_key'
          AND table_name = 'topics'
    ) THEN
        ALTER TABLE topics ADD CONSTRAINT topics_source_id_title_key UNIQUE (source_id, title);
    END IF;
END $$;

COMMENT ON COLUMN topics.source_id IS
    'Identifier for the topic origin. For source=youtube this is the yt_video_id; for other sources it may reference a different entity.';
