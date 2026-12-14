-- Migration 105: Add key_insights to topics; add key_insights + video_entities to video_texts
--
-- topics.key_insights      JSONB  — structured bullet-point array of actionable facts per video topic
--                                   e.g. ["GPT-4 outperforms on coding tasks by 40%", "New method reduces GPU hours by 3x"]
--
-- video_texts.key_insights JSONB  — video-level actionable fact array (populated by enrichment agent)
-- video_texts.video_entities JSONB — LLM-extracted custom entity types: DATASET, METHOD, TOOL, METRIC
--                                   e.g. [{"text": "LLaMA-3", "label": "DATASET", "confidence": 0.9}, ...]

BEGIN;

ALTER TABLE topics
    ADD COLUMN IF NOT EXISTS key_insights JSONB;

ALTER TABLE video_texts
    ADD COLUMN IF NOT EXISTS key_insights JSONB,
    ADD COLUMN IF NOT EXISTS video_entities JSONB;

CREATE INDEX IF NOT EXISTS idx_video_texts_video_entities
    ON video_texts USING GIN (video_entities)
    WHERE video_entities IS NOT NULL;

COMMIT;
