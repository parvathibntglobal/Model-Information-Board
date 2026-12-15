BEGIN;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'transcripts'
          AND column_name = 'merged_text'
    ) THEN
        ALTER TABLE public.transcripts
        ADD COLUMN merged_text TEXT;
    END IF;
END
$$;

COMMIT;