-- Migration 012: Helper upsert function and update triggers for session_video_logs
-- Provides a single-row per (session_id, yt_video_id) log that always reflects the latest step status.
-- Adds an UPSERT helper and ensures timestamps update correctly, and status_updated_at changes only when status changes.

BEGIN;

-- Upsert helper: insert or update a session/video log with the latest status
CREATE OR REPLACE FUNCTION session_video_log_upsert(
    p_session_id uuid,
    p_yt_video_id text,
    p_status video_status,
    p_message text DEFAULT NULL
)
RETURNS void
LANGUAGE plpgsql
AS $$
BEGIN
  INSERT INTO session_video_logs (session_id, yt_video_id, current_status, message)
  VALUES (p_session_id, p_yt_video_id, p_status, p_message)
  ON CONFLICT (session_id, yt_video_id)
  DO UPDATE SET
    current_status = EXCLUDED.current_status,
    message = COALESCE(EXCLUDED.message, session_video_logs.message),
    updated_at = NOW(),
    status_updated_at = CASE
      WHEN session_video_logs.current_status IS DISTINCT FROM EXCLUDED.current_status THEN NOW()
      ELSE session_video_logs.status_updated_at
    END;
END;
$$;

-- Trigger function: maintain updated_at on any update, and bump status_updated_at only when status changes
CREATE OR REPLACE FUNCTION trg_svl_set_timestamps()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
  NEW.updated_at = NOW();
  IF NEW.current_status IS DISTINCT FROM OLD.current_status THEN
    NEW.status_updated_at = NOW();
  END IF;
  RETURN NEW;
END;
$$;

-- Create/replace trigger on updates
DROP TRIGGER IF EXISTS before_update_session_video_logs ON session_video_logs;
CREATE TRIGGER before_update_session_video_logs
BEFORE UPDATE ON session_video_logs
FOR EACH ROW
EXECUTE FUNCTION trg_svl_set_timestamps();

COMMIT;