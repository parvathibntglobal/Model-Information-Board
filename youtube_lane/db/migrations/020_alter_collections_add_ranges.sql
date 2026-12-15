-- 020_alter_collections_add_ranges.sql: add podcast min/max minutes and explicit window datetime range
BEGIN;

-- Add columns if not exists
ALTER TABLE collections
    ADD COLUMN IF NOT EXISTS podcast_min_minutes INT,
    ADD COLUMN IF NOT EXISTS podcast_max_minutes INT,
    ADD COLUMN IF NOT EXISTS window_from TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS window_to TIMESTAMPTZ;

-- Non-negative checks and range validations (idempotent)
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'collections_ck_podcast_min_nonneg'
    ) THEN
        ALTER TABLE collections
            ADD CONSTRAINT collections_ck_podcast_min_nonneg
            CHECK (podcast_min_minutes IS NULL OR podcast_min_minutes >= 0);
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'collections_ck_podcast_max_nonneg'
    ) THEN
        ALTER TABLE collections
            ADD CONSTRAINT collections_ck_podcast_max_nonneg
            CHECK (podcast_max_minutes IS NULL OR podcast_max_minutes >= 0);
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'collections_ck_podcast_min_le_max'
    ) THEN
        ALTER TABLE collections
            ADD CONSTRAINT collections_ck_podcast_min_le_max
            CHECK (
                podcast_min_minutes IS NULL
                OR podcast_max_minutes IS NULL
                OR podcast_max_minutes >= podcast_min_minutes
            );
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'collections_ck_window_from_le_to'
    ) THEN
        ALTER TABLE collections
            ADD CONSTRAINT collections_ck_window_from_le_to
            CHECK (
                window_from IS NULL
                OR window_to IS NULL
                OR window_to >= window_from
            );
    END IF;
END
$$;

COMMIT;