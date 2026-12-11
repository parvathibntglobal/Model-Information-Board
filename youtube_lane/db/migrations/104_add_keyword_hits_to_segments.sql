-- Migration 104: Add keyword_hits JSONB to video_topic_segments
-- Enables linking which keyword terms were found within each topic segment,
-- with the timestamp ranges where each term appeared.
-- e.g. [{"term": "LLM training", "start": "00:03:12", "end": "00:03:45"}, ...]

BEGIN;

ALTER TABLE video_topic_segments
    ADD COLUMN IF NOT EXISTS keyword_hits JSONB;

CREATE INDEX IF NOT EXISTS idx_vts_keyword_hits
    ON video_topic_segments USING GIN (keyword_hits)
    WHERE keyword_hits IS NOT NULL;

COMMIT;
