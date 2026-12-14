-- Migration 160: Add structured metadata columns to video_articles for rich article rendering.
-- Fields: summary (preview text), key_takeaways (bullet points), tags, speakers (identity+role).

ALTER TABLE video_articles
    ADD COLUMN IF NOT EXISTS summary          TEXT,
    ADD COLUMN IF NOT EXISTS key_takeaways    JSONB DEFAULT '[]',
    ADD COLUMN IF NOT EXISTS tags             JSONB DEFAULT '[]',
    ADD COLUMN IF NOT EXISTS speakers         JSONB DEFAULT '[]';
