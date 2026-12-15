-- Migration 053: Ensure podcast_super_topics table exists with required columns and constraints
BEGIN;
-- Ensure gen_random_uuid() for UUID defaults
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- 1) Ensure trigger function exists
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_proc p
    JOIN pg_namespace n ON n.oid = p.pronamespace
    WHERE p.proname = 'update_updated_at_column'
      AND n.nspname = 'public'
      AND p.pronargs = 0
  ) THEN
    CREATE FUNCTION update_updated_at_column()
    RETURNS TRIGGER AS $func$
    BEGIN
      NEW.updated_at = NOW();
      RETURN NEW;
    END;
    $func$ LANGUAGE plpgsql;
  END IF;
END $$;

-- 2) Create table if not exists (minimal superset of required columns)
CREATE TABLE IF NOT EXISTS podcast_super_topics (
  super_topic_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  collection_id UUID,
  source_id TEXT,
  title TEXT NOT NULL,
  summary TEXT,
  topic_ids JSONB NOT NULL DEFAULT '[]'::JSONB,
  combined_summary TEXT,
  persona_importance_percent SMALLINT CHECK (persona_importance_percent BETWEEN 0 AND 100),
  created_at TIMESTAMPTZ DEFAULT NOW(),
  updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- 3) Add/align columns idempotently
ALTER TABLE podcast_super_topics
  ADD COLUMN IF NOT EXISTS collection_id UUID,
  ADD COLUMN IF NOT EXISTS source_id TEXT,
  ADD COLUMN IF NOT EXISTS summary TEXT,
  ADD COLUMN IF NOT EXISTS topic_ids JSONB DEFAULT '[]'::JSONB,
  ADD COLUMN IF NOT EXISTS combined_summary TEXT,
  ADD COLUMN IF NOT EXISTS persona_importance_percent SMALLINT CHECK (persona_importance_percent BETWEEN 0 AND 100),
  ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ DEFAULT NOW(),
  ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT NOW();

-- 3a) Ensure defaults/types align on existing columns
ALTER TABLE podcast_super_topics
  ALTER COLUMN super_topic_id SET DEFAULT gen_random_uuid(),
  ALTER COLUMN topic_ids SET DEFAULT '[]'::JSONB;

-- 3b) Ensure created_at is TIMESTAMPTZ with default now()
DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name = 'podcast_super_topics'
      AND column_name = 'created_at'
      AND data_type = 'timestamp without time zone'
  ) THEN
    ALTER TABLE podcast_super_topics
      ALTER COLUMN created_at TYPE TIMESTAMPTZ USING created_at AT TIME ZONE 'UTC';
  END IF;

  -- Set default if missing
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name = 'podcast_super_topics'
      AND column_name = 'created_at'
      AND column_default IS NULL
  ) THEN
    ALTER TABLE podcast_super_topics
      ALTER COLUMN created_at SET DEFAULT NOW();
  END IF;
END $$;

-- 3c) Ensure updated_at is TIMESTAMPTZ with default now()
DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name = 'podcast_super_topics'
      AND column_name = 'updated_at'
      AND data_type = 'timestamp without time zone'
  ) THEN
    ALTER TABLE podcast_super_topics
      ALTER COLUMN updated_at TYPE TIMESTAMPTZ USING updated_at AT TIME ZONE 'UTC';
  END IF;

  -- Set default if missing
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name = 'podcast_super_topics'
      AND column_name = 'updated_at'
      AND column_default IS NULL
  ) THEN
    ALTER TABLE podcast_super_topics
      ALTER COLUMN updated_at SET DEFAULT NOW();
  END IF;
END $$;

-- 3d) Relax legacy session_id constraints if column still exists
DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name = 'podcast_super_topics' AND column_name = 'session_id'
  ) THEN
    -- Drop NOT NULL if present
    BEGIN
      EXECUTE 'ALTER TABLE podcast_super_topics ALTER COLUMN session_id DROP NOT NULL';
    EXCEPTION WHEN undefined_column THEN
      NULL;
    END;

    -- Drop legacy FK if present
    BEGIN
      ALTER TABLE podcast_super_topics DROP CONSTRAINT IF EXISTS podcast_super_topics_session_id_fkey;
    EXCEPTION WHEN undefined_object THEN
      NULL;
    END;
  END IF;
END $$;

-- 3e) Backfill collection_id from source_id when source_id is UUID-like and collection_id is NULL
DO $$
BEGIN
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

-- 4) Helpful index for lookups by collection
CREATE INDEX IF NOT EXISTS idx_podcast_super_topics_collection_id
  ON podcast_super_topics(collection_id);

-- 4b) Re-apply comments for documentation consistency
COMMENT ON TABLE podcast_super_topics IS 'Consolidated super-topics from video topics, grouped for podcast scripting. Each row links original topic_ids via JSONB.';
COMMENT ON COLUMN podcast_super_topics.persona_importance_percent IS 'Importance of this super-topic for the given persona, as a percentage from 0 to 100, based on current trends and topic priority.';

-- 5) Drop legacy enrichment columns if present
ALTER TABLE podcast_super_topics DROP COLUMN IF EXISTS tags;
ALTER TABLE podcast_super_topics DROP COLUMN IF EXISTS personas;

-- 6) Ensure updated_at trigger is present
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_trigger WHERE tgname = 'update_podcast_super_topics_updated_at'
  ) THEN
    CREATE TRIGGER update_podcast_super_topics_updated_at
    BEFORE UPDATE ON podcast_super_topics
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
  END IF;
END $$;

-- 7) Optional FK to collections(id) when available
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'collections') THEN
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