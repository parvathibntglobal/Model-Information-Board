BEGIN;

ALTER TABLE videos
    ADD COLUMN IF NOT EXISTS transcription_retry_count INT NOT NULL DEFAULT 0;

COMMENT ON COLUMN videos.transcription_retry_count
    IS 'Number of times the transcription cron has retried this video after a failure';

COMMIT;
