-- Migration 065: Align home_run_items.run_id type with ingestion_runs.id (BIGINT)
-- Context:
-- - ingestion_runs.id is BIGSERIAL (BIGINT)
-- - 064 created home_run_items.run_id as UUID, causing type mismatch and errors like:
--     invalid input syntax for type uuid: "635"
-- - This migration changes home_run_items.run_id to BIGINT and adds an FK to ingestion_runs.id.

BEGIN;

DO $$
BEGIN
  -- Only convert if the column currently exists as UUID
  IF EXISTS (
    SELECT 1
    FROM information_schema.columns
    WHERE table_schema = 'public'
      AND table_name = 'home_run_items'
      AND column_name = 'run_id'
      AND data_type = 'uuid'
  ) THEN
    -- Temporarily drop NOT NULL to allow type change (safe on empty table; otherwise all rows become NULL)
    ALTER TABLE home_run_items
      ALTER COLUMN run_id DROP NOT NULL;

    -- Convert UUID -> BIGINT. For existing rows (if any), set to NULL during conversion.
    -- We expect this table to be empty or safe to reset at this point.
    ALTER TABLE home_run_items
      ALTER COLUMN run_id TYPE BIGINT
      USING NULL::bigint;

    -- Reinstate NOT NULL (will succeed if no NULLs remain; on empty table it is a metadata-only change)
    ALTER TABLE home_run_items
      ALTER COLUMN run_id SET NOT NULL;
  END IF;
END$$;

-- Best-effort: add a foreign key to ensure integrity with ingestion_runs.id (BIGINT).
-- Guard with existence checks and catch undefined_table for environments where base schema is applied differently.
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1
    FROM information_schema.table_constraints
    WHERE table_schema = 'public'
      AND table_name = 'home_run_items'
      AND constraint_type = 'FOREIGN KEY'
      AND constraint_name = 'fk_home_run_items_run_id_ingestion_runs'
  ) THEN
    -- Ensure no existing FK on run_id before adding (defensive)
    BEGIN
      ALTER TABLE home_run_items
        ADD CONSTRAINT fk_home_run_items_run_id_ingestion_runs
        FOREIGN KEY (run_id)
        REFERENCES ingestion_runs (id)
        ON UPDATE CASCADE
        ON DELETE CASCADE;
    EXCEPTION WHEN undefined_table THEN
      -- ingestion_runs might not exist yet in some bootstrap paths; skip FK silently
      NULL;
    END;
  END IF;
END$$;

COMMIT;