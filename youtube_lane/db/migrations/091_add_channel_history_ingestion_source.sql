-- Migration 091: Add 'CHANNEL_HISTORY' to ingestion_source enum
-- Context:
-- - ingestion_runs.source uses enum ingestion_source
-- - Channel history collector writes source = 'CHANNEL_HISTORY'
-- - This migration safely adds the new enum label if missing
--
-- Notes:
-- - Tries positional insert AFTER 'NEW_TO_YOU' when supported, otherwise plain ADD VALUE
-- - Safe to re-run (no-op when value already present)

DO $$
BEGIN
  -- Ensure the enum type exists
  IF EXISTS (
    SELECT 1
    FROM pg_type t
    WHERE t.typname = 'ingestion_source'
  ) THEN
    -- Only add when 'CHANNEL_HISTORY' not already present
    IF NOT EXISTS (
      SELECT 1
      FROM pg_type t
      JOIN pg_enum e ON e.enumtypid = t.oid
      WHERE t.typname = 'ingestion_source'
        AND e.enumlabel = 'CHANNEL_HISTORY'
    ) THEN
      BEGIN
        -- Preferred: ordered insert (Postgres versions supporting BEFORE/AFTER)
        EXECUTE 'ALTER TYPE ingestion_source ADD VALUE ''CHANNEL_HISTORY'' AFTER ''NEW_TO_YOU''';
      EXCEPTION
        WHEN others THEN
          -- Fallback for variants without positional ADD VALUE support
          EXECUTE 'ALTER TYPE ingestion_source ADD VALUE ''CHANNEL_HISTORY''';
      END;
    END IF;
  END IF;
END
$$;

