-- Migration 043: Switch podcast_super_topics to collection_id and relax session_id FK
BEGIN;

-- 1) Add collection_id
ALTER TABLE podcast_super_topics
ADD COLUMN IF NOT EXISTS collection_id UUID;

-- 2) Index
CREATE INDEX IF NOT EXISTS idx_podcast_super_topics_collection_id
ON podcast_super_topics(collection_id);

-- 3) Backfill where possible from source_id or session_id
DO $$
BEGIN
    -- From source_id if it looks like a UUID
    BEGIN
        UPDATE podcast_super_topics
        SET collection_id = source_id::uuid
        WHERE collection_id IS NULL
          AND source_id ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$';
    EXCEPTION WHEN others THEN
        -- ignore rows that cannot cast
        NULL;
    END;
END $$;

-- 4) Drop FK to sessions and NOT NULL on session_id if present (guarded)
DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_name = 'podcast_super_topics'
          AND column_name = 'session_id'
    ) THEN
        -- Drop NOT NULL if present (ignore if already nullable)
        BEGIN
            ALTER TABLE podcast_super_topics ALTER COLUMN session_id DROP NOT NULL;
        EXCEPTION WHEN undefined_column THEN
            NULL;
        END;

        -- Drop legacy FK if present
        ALTER TABLE podcast_super_topics
            DROP CONSTRAINT IF EXISTS podcast_super_topics_session_id_fkey;
    END IF;
END $$;

-- 5) Optional: add FK to collections if table exists
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'collections') THEN
        -- Add FK only if not already present
        IF NOT EXISTS (
            SELECT 1 FROM information_schema.table_constraints
            WHERE constraint_name = 'podcast_super_topics_collection_id_fkey'
              AND table_name = 'podcast_super_topics'
        ) THEN
            ALTER TABLE podcast_super_topics
                ADD CONSTRAINT podcast_super_topics_collection_id_fkey
                FOREIGN KEY (collection_id)
                REFERENCES collections (id)
                ON DELETE CASCADE;
        END IF;
    END IF;
END $$;

COMMIT;