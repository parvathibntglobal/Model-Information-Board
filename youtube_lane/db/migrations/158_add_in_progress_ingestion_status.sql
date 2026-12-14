-- Migration 158: Add 'IN_PROGRESS' to ingestion_status enum
-- Purpose: Allow runs to be tracked as in-progress before they complete

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_enum e
        JOIN pg_type t ON e.enumtypid = t.oid
        WHERE t.typname = 'ingestion_status' AND e.enumlabel = 'IN_PROGRESS'
    ) THEN
        ALTER TYPE ingestion_status ADD VALUE 'IN_PROGRESS';
    END IF;
END
$$;
