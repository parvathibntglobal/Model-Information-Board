-- Migration 121: Add transcript_source column to topics table
-- Tracks how the topic was generated: 'srt' (from SRT captions) or 'whisper' (full diarization + transcription)
-- NULL = legacy topics (generated before this migration, assumed whisper-quality)

ALTER TABLE topics
    ADD COLUMN IF NOT EXISTS transcript_source VARCHAR(20) DEFAULT NULL;

COMMENT ON COLUMN topics.transcript_source IS 'How topic was generated: srt = from SRT captions (temporary), whisper = full diarization+transcription, NULL = legacy';

CREATE INDEX IF NOT EXISTS idx_topics_transcript_source ON topics (transcript_source)
    WHERE transcript_source IS NOT NULL;
