-- Migration 002: Add skip_reason enum and skip_reason column to videos

BEGIN;

-- 1. Create enum type for skip reasons
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'skip_reason') THEN
        CREATE TYPE skip_reason AS ENUM (
            'DUPLICATE_CONTENT',
            'NOT_AI_RELATED',
            'INVALID_LANGUAGE',
            'INVALID_DURATION',
            'OTHER'
        );
    END IF;
END
$$;

-- 2. Add skip_reason column to videos table
ALTER TABLE videos
    ADD COLUMN IF NOT EXISTS skip_reason skip_reason;

COMMIT;