-- Migration 069: Add 'AI_FILTERED' to ingestion_source enum
-- Context:
-- - ingestion_runs.source uses enum ingestion_source
-- - Code now writes/queries source = 'AI_FILTERED' for AI-filtered home runs
-- - This migration adds the new enum label safely if missing
--
-- Notes:
-- - Uses pg_catalog introspection to guard existence
-- - Tries to place label AFTER 'HOME' when supported; falls back to plain ADD VALUE
-- - Safe to re-run (no-op if value already present)

DO $$
BEGIN
  -- Ensure the enum type exists (some bootstrap paths might differ)
  IF EXISTS (
    SELECT 1
    FROM pg_type t
    WHERE t.typname = 'ingestion_source'
  ) THEN
    -- Only add when 'AI_FILTERED' not already present
    IF NOT EXISTS (
      SELECT 1
      FROM pg_type t
      JOIN pg_enum e ON e.enumtypid = t.oid
      WHERE t.typname = 'ingestion_source'
        AND e.enumlabel = 'AI_FILTERED'
    ) THEN
      BEGIN
        -- Preferred: ordered insert (PG supports BEFORE/AFTER on ADD VALUE)
        EXECUTE 'ALTER TYPE ingestion_source ADD VALUE ''AI_FILTERED'' AFTER ''HOME''';
      EXCEPTION
        WHEN others THEN
          -- Fallback for older Postgres variants without AFTER support
          EXECUTE 'ALTER TYPE ingestion_source ADD VALUE ''AI_FILTERED''';
      END;
    END IF;
  END IF;
END
$$;