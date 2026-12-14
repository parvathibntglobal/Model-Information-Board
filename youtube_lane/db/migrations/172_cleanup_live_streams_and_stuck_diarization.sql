-- Migration 172: One-time data cleanup paired with the 2026-05-06 transcription
-- pipeline fixes (live-stream filter in transcription_cron, raw_payload->isLive
-- fallback in storage, atomic status reset in chip-misfire backfill, and
-- LLM-verdict protection in refresh_ai_flags_from_status).
--
-- All statements are idempotent — re-running the migration matches no rows
-- after the first successful application.

BEGIN;

-- 1) Reap DIARIZATION_STARTED rows that have been stuck >24h.
-- The 24h cutoff intentionally avoids any genuinely-active diarization
-- (worst case a real diarization with the chunked path completes well under 24h).
UPDATE videos
SET status = 'DIARIZATION_FAILED'::video_status,
    transcription_retry_count = COALESCE(transcription_retry_count, 0) + 1,
    updated_at = NOW(),
    status_changed_by = 'migration_172_stuck_diarization'
WHERE status = 'DIARIZATION_STARTED'
  AND updated_at < NOW() - INTERVAL '24 hours';

-- 2) Backfill is_live column from raw_payload.isLive for rows the collector
-- mis-classified. Deliberately ignores raw_payload.isLiveContent because that
-- flag is also true for past-live VODs, which we DO want to transcribe.
UPDATE videos
SET is_live = TRUE,
    updated_at = NOW()
WHERE COALESCE(is_live, FALSE) = FALSE
  AND COALESCE(raw_payload->>'isLive', '') IN ('true','1','yes','live');

-- 3) Live-stream rows currently in a pipeline state get their pipeline status
-- reset so any in-flight worker exits cleanly and the transcription cron stops
-- re-picking them up. The runtime live-stream filter in transcription_cron.py
-- prevents future re-pickup; this clears the existing queue.
UPDATE videos
SET status = 'SKIPPED'::video_status,
    reason = COALESCE(reason, 'live stream — excluded from transcription pipeline'),
    updated_at = NOW(),
    status_changed_by = 'migration_172_live_stream'
WHERE is_live = TRUE
  AND status::text IN (
    'SELECTED','AI_FILTERED','DOWNLOADING','DOWNLOADED',
    'DIARIZATION_STARTED','TRANSCRIPTION_STARTED','NER_STARTED'
  );

COMMIT;
