-- Speaker dedup merge candidates awaiting admin review
BEGIN;

-- Enable pg_trgm if not already enabled
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE IF NOT EXISTS speaker_merge_candidates (
    id SERIAL PRIMARY KEY,
    speaker_id_a INTEGER NOT NULL REFERENCES speakers(id) ON DELETE CASCADE,
    speaker_id_b INTEGER NOT NULL REFERENCES speakers(id) ON DELETE CASCADE,
    similarity_score FLOAT,
    llm_confidence FLOAT,
    llm_reasoning TEXT,
    status TEXT NOT NULL DEFAULT 'pending',  -- pending/approved/rejected
    reviewed_by UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reviewed_at TIMESTAMPTZ,
    CONSTRAINT unique_merge_pair UNIQUE (speaker_id_a, speaker_id_b)
);

-- GIN index on speakers.name for trigram similarity
CREATE INDEX IF NOT EXISTS idx_speakers_name_trgm ON speakers USING GIN (name gin_trgm_ops);

CREATE INDEX IF NOT EXISTS idx_speaker_merge_candidates_status ON speaker_merge_candidates (status);

COMMIT;
