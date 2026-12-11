-- 028_save_persona_insights.sql
-- Adds video_persona_insights and a derived view for applicable personas.
-- Safe, idempotent operations.

BEGIN;

-- 1) Persona-specific insights per video
CREATE TABLE IF NOT EXISTS video_persona_insights (
    yt_video_id TEXT NOT NULL REFERENCES videos (yt_video_id) ON DELETE CASCADE,
    persona_slug TEXT NOT NULL REFERENCES personas (slug) ON DELETE CASCADE,
    importance SMALLINT NOT NULL CHECK (importance BETWEEN 1 AND 10),
    verdict TEXT NOT NULL CHECK (verdict IN ('important','not important')),
    top_topics TEXT[] NOT NULL DEFAULT '{}'::TEXT[],
    source TEXT DEFAULT 'ENRICHMENT_AGENT',
    model TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (yt_video_id, persona_slug)
);

-- Helpful indexes
CREATE INDEX IF NOT EXISTS idx_vpi_video ON video_persona_insights (yt_video_id);
CREATE INDEX IF NOT EXISTS idx_vpi_persona ON video_persona_insights (persona_slug);
CREATE INDEX IF NOT EXISTS idx_vpi_applicable ON video_persona_insights (yt_video_id) WHERE importance >= 6 AND verdict = 'important';

-- 2) Keep updated_at current
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_proc WHERE proname = 'set_updated_at_timestamp'
    ) THEN
        CREATE FUNCTION set_updated_at_timestamp() RETURNS trigger AS $f$
        BEGIN
            NEW.updated_at = NOW();
            RETURN NEW;
        END;
        $f$ LANGUAGE plpgsql;
    END IF;
END $$;

DROP TRIGGER IF EXISTS trg_vpi_updated_at ON video_persona_insights;
CREATE TRIGGER trg_vpi_updated_at
BEFORE UPDATE ON video_persona_insights
FOR EACH ROW
EXECUTE FUNCTION set_updated_at_timestamp();

-- 3) Convenience view for applicable personas (importance >= 6 and verdict='important')
CREATE OR REPLACE VIEW video_applicable_personas AS
SELECT
    yt_video_id,
    persona_slug,
    importance,
    created_at
FROM video_persona_insights
WHERE importance >= 6 AND verdict = 'important';

-- 4) Optional: denormalized CSV column to video_texts for quick filtering
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'video_texts') THEN
        ALTER TABLE IF EXISTS video_texts
        ADD COLUMN IF NOT EXISTS applicable_personas_csv TEXT;
    END IF;
END $$;

COMMIT;