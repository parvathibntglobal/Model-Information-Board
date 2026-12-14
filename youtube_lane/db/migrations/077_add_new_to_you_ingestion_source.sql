BEGIN;

-- 077_add_new_to_you_ingestion_source.sql
-- Purpose: Add 'NEW_TO_YOU' to the ingestion_source enum used by ingestion_runs.source
-- Safe for repeated application (no-op if the value already exists)

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_type t
        JOIN pg_enum e ON t.oid = e.enumtypid
        WHERE t.typname = 'ingestion_source'
          AND e.enumlabel = 'NEW_TO_YOU'
    ) THEN
        ALTER TYPE ingestion_source ADD VALUE 'NEW_TO_YOU';
    END IF;
END
$$;

COMMIT;