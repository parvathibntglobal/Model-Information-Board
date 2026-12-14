-- Migration 073: Add auto_reject to trust_tags for automatic rejection policy (idempotent)

BEGIN;

-- Add column if not exists
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'trust_tags'
          AND column_name = 'auto_reject'
    ) THEN
        ALTER TABLE trust_tags
            ADD COLUMN auto_reject BOOLEAN NOT NULL DEFAULT FALSE;
    END IF;
END$$;

-- Seed: enable auto-reject for the canonical 'untrusted' tag
UPDATE trust_tags
SET auto_reject = TRUE
WHERE LOWER(name) = 'untrusted';

COMMIT;