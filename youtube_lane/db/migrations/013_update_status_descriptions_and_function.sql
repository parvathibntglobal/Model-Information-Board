-- Migration 013: Align video_status descriptions and add unified status+log helper
-- Ensures descriptions match the provided list and adds a helper to update videos.status
-- AND session_video_logs.current_status together atomically.

BEGIN;

-- 1) Align descriptions for the specified statuses
INSERT INTO video_statuses (status, description) VALUES
('METADATA_FETCHING_STARTED','Metadata fetching started'),
('METADATA_FETCHED','Metadata fetched'),
('METADATA_FETCHING_FAILED','Metadata fetching failed'),
('DOWNLOAD_STARTED','Download started'),
('DOWNLOADED','Video downloaded'),
('DOWNLOAD_FAILED','Download failed'),
('DIARIZATION_STARTED','Audio diarization started'),
('DIARIZED','Audio diarization completed'),
('DIARIZATION_FAILED','Audio diarization failed'),
('TRANSCRIPTION_STARTED','Transcription started'),
('NER_STARTED','NER Started'),
('NER_FAILED','NER failed'),
('TRANSCRIBED','Transcription completed'),
('TRANSCRIPTION_FAILED','Transcription failed')
ON CONFLICT (status) DO UPDATE SET description = EXCLUDED.description;

-- 2) Helper: update videos.status and session_video_logs in one call
CREATE OR REPLACE FUNCTION update_video_status_and_session_log(
  p_session_id uuid,
  p_yt_video_id text,
  p_status video_status,
  p_message text DEFAULT NULL
) RETURNS void
LANGUAGE plpgsql
AS $$
DECLARE
  v_exists boolean;
BEGIN
  -- Validate video exists (provides clearer error than deferred FK errors)
  SELECT TRUE INTO v_exists FROM videos WHERE yt_video_id = p_yt_video_id;
  IF NOT v_exists THEN
    RAISE EXCEPTION 'Video with yt_video_id % not found', p_yt_video_id USING ERRCODE = 'foreign_key_violation';
  END IF;

  -- Update the canonical status on videos
  UPDATE videos
  SET status = p_status,
      updated_at = NOW()
  WHERE yt_video_id = p_yt_video_id;

  -- Upsert the per-session log row (maintains updated_at and status_updated_at as needed)
  PERFORM session_video_log_upsert(p_session_id, p_yt_video_id, p_status, p_message);
END;
$$;

COMMIT;