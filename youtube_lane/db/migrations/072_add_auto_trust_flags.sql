-- Migration 072: Add auto_select to trust_tags for auto-select policy (idempotent)

BEGIN;

-- Add column if not exists
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'trust_tags'
          AND column_name = 'auto_select'
    ) THEN
        ALTER TABLE trust_tags
            ADD COLUMN auto_select BOOLEAN NOT NULL DEFAULT FALSE;
    END IF;
END$$;

-- Seed: enable auto-select for the canonical 'trusted' tag
UPDATE trust_tags
SET auto_select = TRUE
WHERE LOWER(name) = 'trusted';

COMMIT;