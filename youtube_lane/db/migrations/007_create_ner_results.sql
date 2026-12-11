-- Migration 007: Create ner_results table for entities extracted per transcript segment

BEGIN;

-- Ensure uuid extension is present
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- 1) Create ner_results table
CREATE TABLE IF NOT EXISTS ner_results (
    ner_id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    transcript_id UUID NOT NULL,
    text TEXT NOT NULL,
    label TEXT NOT NULL,
    confidence DOUBLE PRECISION,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT fk_ner_transcript
        FOREIGN KEY (transcript_id)
        REFERENCES transcripts (transcript_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE
);

-- 2) Helpful indexes
CREATE INDEX IF NOT EXISTS idx_ner_results_text ON ner_results (text);
CREATE INDEX IF NOT EXISTS idx_ner_results_label ON ner_results (label);

COMMIT;