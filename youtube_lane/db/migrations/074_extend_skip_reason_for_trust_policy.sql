-- 074_extend_skip_reason_for_trust_policy.sql
-- Minimal approach: add 'UNTRUSTED_CHANNEL' to skip_reason enum (if present and not already added).
-- Safe, idempotent pattern using pg_enum/pg_type lookup.

BEGIN;

DO $$
BEGIN
    -- Ensure the enum type exists before attempting to extend it
    IF EXISTS (SELECT 1 FROM pg_type WHERE typname = 'skip_reason') THEN
        -- Add enum value only if it does not already exist
        IF NOT EXISTS (
            SELECT 1
            FROM pg_enum e
            JOIN pg_type t ON t.oid = e.enumtypid
            WHERE t.typname = 'skip_reason'
              AND e.enumlabel = 'UNTRUSTED_CHANNEL'
        ) THEN
            ALTER TYPE skip_reason ADD VALUE 'UNTRUSTED_CHANNEL';
        END IF;
    END IF;
END
$$;

COMMIT;