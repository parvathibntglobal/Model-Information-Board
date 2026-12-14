-- Voice embeddings for enrolled speakers (pyannote embedding dimension = 192)
BEGIN;

CREATE TABLE IF NOT EXISTS speaker_embeddings (
    id SERIAL PRIMARY KEY,
    speaker_id INTEGER NOT NULL REFERENCES speakers(id) ON DELETE CASCADE,
    embedding FLOAT8[] NOT NULL,  -- 192-dim vector from pyannote
    source_video TEXT,
    source_segment_id INTEGER,
    quality_score FLOAT,  -- audio quality metric for this embedding
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_speaker_embeddings_speaker ON speaker_embeddings (speaker_id);

COMMIT;
