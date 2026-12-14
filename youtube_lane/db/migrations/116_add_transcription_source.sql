-- Migration 116: Add source column to transcripts table
-- Tracks how the transcription was obtained (whisper, youtube_captions, etc.)

ALTER TABLE transcripts
    ADD COLUMN IF NOT EXISTS source VARCHAR(50) DEFAULT 'whisper';

COMMENT ON COLUMN transcripts.source IS
    'Transcription source: whisper (OpenAI ASR), youtube_captions (SRT download), external_search (AI PIS M3)';

-- Backfill: all existing rows are from whisper pipeline
UPDATE transcripts SET source = 'whisper' WHERE source IS NULL;
