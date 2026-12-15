-- Migration 059: Change videos.skip_reason enum to TEXT to allow arbitrary LLM reasons
-- This migration alters the column type and drops the enum type when unused.

BEGIN;

-- Alter videos.skip_reason from enum skip_reason -> text (only if currently using enum)
DO $$
DECLARE
    _using_enum boolean;
BEGIN
    SELECT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'videos'
          AND column_name = 'skip_reason'
          AND udt_name = 'skip_reason'
    ) INTO _using_enum;

    IF _using_enum THEN
        ALTER TABLE public.videos
            ALTER COLUMN skip_reason TYPE text
            USING skip_reason::text;
    END IF;
END $$;

-- Drop the enum type if no longer referenced anywhere
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE udt_name = 'skip_reason'
    ) THEN
        DROP TYPE IF EXISTS skip_reason;
    END IF;
END $$;

COMMIT;