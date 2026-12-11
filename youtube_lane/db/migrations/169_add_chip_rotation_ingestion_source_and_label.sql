BEGIN;

-- 169_add_chip_rotation_ingestion_source_and_label.sql
-- Purpose:
--   1. Add 'CHIP_ROTATION' value to the ingestion_source enum so chip-rotation
--      runs can be identified separately from real HOME / SUBSCRIPTIONS / etc.
--      Used for AI, NEW_TO_YOU, and any admin-approved custom chips uniformly —
--      the specific chip is recorded in the new chip_label column.
--   2. Add nullable chip_label column to ingestion_runs so admin logs can
--      group / filter / aggregate per chip ("how many videos selected from
--      AI vs NEW_TO_YOU vs Generative AI").
-- Safe for repeated application.

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_type t
        JOIN pg_enum e ON t.oid = e.enumtypid
        WHERE t.typname = 'ingestion_source'
          AND e.enumlabel = 'CHIP_ROTATION'
    ) THEN
        ALTER TYPE ingestion_source ADD VALUE 'CHIP_ROTATION';
    END IF;
END
$$;

ALTER TABLE ingestion_runs
    ADD COLUMN IF NOT EXISTS chip_label TEXT;

CREATE INDEX IF NOT EXISTS idx_ingestion_runs_chip_label
    ON ingestion_runs (chip_label)
    WHERE chip_label IS NOT NULL;

COMMIT;
