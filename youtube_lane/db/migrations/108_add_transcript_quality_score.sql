-- Migration 108: Add transcript_quality_score to topics
-- Addresses: T2-5 — estimated transcript quality for gating topic generation
-- Audit §12: high word-error-rate transcripts produce unreliable topics.
-- Score range 0.0–10.0 (higher = better quality).
-- Populated by the transcription pipeline after ASR completes.

BEGIN;

ALTER TABLE topics
  ADD COLUMN IF NOT EXISTS transcript_quality_score NUMERIC(3,1)
    CHECK (transcript_quality_score IS NULL OR (transcript_quality_score >= 0 AND transcript_quality_score <= 10));

-- Partial index: only index rows where quality is set, for efficient filtering
CREATE INDEX IF NOT EXISTS idx_topics_transcript_quality
  ON topics (transcript_quality_score)
  WHERE transcript_quality_score IS NOT NULL;

COMMENT ON COLUMN topics.transcript_quality_score IS
  'Estimated transcript quality on a 0–10 scale. '
  'Derived from word-error-rate proxy signals (filler word ratio, repeated n-grams, disfluency markers). '
  'Topics with score < 4.0 should be excluded from synthesis and search results (Audit §12, T3-11). '
  'NULL = not yet scored.';

COMMIT;
