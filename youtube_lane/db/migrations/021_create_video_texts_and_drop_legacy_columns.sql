-- Migration 021: Create video_texts table and drop legacy columns (subtitle/merged_text)

BEGIN;

-- 1) Create new table to store per-video textual artifacts
CREATE TABLE IF NOT EXISTS video_texts (
    yt_video_id TEXT PRIMARY KEY,
    subtitle TEXT,
    merged_text TEXT,
    summary TEXT,
    categories_csv TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT fk_video_texts_video
        FOREIGN KEY (yt_video_id)
        REFERENCES videos (yt_video_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE
);

-- 2) Drop legacy columns from transcripts and videos
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'transcripts' AND column_name = 'merged_text'
    ) THEN
        ALTER TABLE public.transcripts DROP COLUMN merged_text;
    END IF;

    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'transcripts' AND column_name = 'subtitle'
    ) THEN
        ALTER TABLE public.transcripts DROP COLUMN subtitle;
    END IF;

    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'videos' AND column_name = 'subtitle'
    ) THEN
        ALTER TABLE public.videos DROP COLUMN subtitle;
    END IF;
END
$$;

COMMIT;