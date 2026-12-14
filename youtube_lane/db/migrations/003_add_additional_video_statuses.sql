-- Migration 003: Extend video_status enum with more granular in-progress and failure states

BEGIN;

-- Add enum values in logical order; IF NOT EXISTS ensures idempotent re-run.

ALTER TYPE video_status ADD VALUE IF NOT EXISTS 'METADATA_FETCHING_STARTED' BEFORE 'METADATA_FETCHED';
ALTER TYPE video_status ADD VALUE IF NOT EXISTS 'METADATA_FETCHING_FAILED' BEFORE 'DOWNLOADED';

ALTER TYPE video_status ADD VALUE IF NOT EXISTS 'DOWNLOAD_STARTED' BEFORE 'DOWNLOADED';
ALTER TYPE video_status ADD VALUE IF NOT EXISTS 'DOWNLOAD_FAILED' BEFORE 'DIARIZED';

ALTER TYPE video_status ADD VALUE IF NOT EXISTS 'DIARIZATION_STARTED' BEFORE 'DIARIZED';
ALTER TYPE video_status ADD VALUE IF NOT EXISTS 'DIARIZATION_FAILED' BEFORE 'TRANSCRIBED';

ALTER TYPE video_status ADD VALUE IF NOT EXISTS 'TRANSCRIPTION_STARTED' BEFORE 'TRANSCRIBED';
ALTER TYPE video_status ADD VALUE IF NOT EXISTS 'TRANSCRIPTION_FAILED' BEFORE 'COMPLETED';
COMMIT;
BEGIN;
-- Seed/update lookup table entries
INSERT INTO video_statuses (status, description) VALUES
('METADATA_FETCHING_STARTED', 'Metadata fetching started'),
('METADATA_FETCHING_FAILED', 'Metadata fetching failed'),
('DOWNLOAD_STARTED', 'Download started'),
('DOWNLOAD_FAILED', 'Download failed'),
('DIARIZATION_STARTED', 'Audio diarization started'),
('DIARIZATION_FAILED', 'Audio diarization failed'),
('TRANSCRIPTION_STARTED', 'Transcription started'),
('TRANSCRIPTION_FAILED', 'Transcription failed')
ON CONFLICT (status) DO UPDATE SET description = EXCLUDED.description;

COMMIT;