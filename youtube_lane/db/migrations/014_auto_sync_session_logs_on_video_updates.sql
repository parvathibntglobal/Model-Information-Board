-- Migration 014: Auto-sync session_video_logs when videos.status or videos.session_id change
-- Ensures that any change to videos.status (when a session_id is present) is reflected in session_video_logs.
-- Also seeds a session log entry when a video is newly linked to a session_id.

BEGIN;

-- Trigger function to mirror videos changes into session_video_logs
CREATE OR REPLACE FUNCTION trg_videos_sync_session_log()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
  -- Always maintain updated_at on the videos row
  NEW.updated_at = NOW();

  -- If session_id changed and is now set, seed/ensure a log row exists with current status
  IF NEW.session_id IS DISTINCT FROM OLD.session_id AND NEW.session_id IS NOT NULL THEN
    PERFORM session_video_log_upsert(
      NEW.session_id,
      NEW.yt_video_id,
      NEW.status,  -- videos.status is NOT NULL
      'auto: session linked to video'
    );
  END IF;

  -- If status changed and a session_id is present, upsert/update the session log with the new status
  IF NEW.status IS DISTINCT FROM OLD.status AND NEW.session_id IS NOT NULL THEN
    PERFORM session_video_log_upsert(
      NEW.session_id,
      NEW.yt_video_id,
      NEW.status,
      'auto: videos.status changed'
    );
  END IF;

  RETURN NEW;
END;
$$;

-- Create/replace a single BEFORE UPDATE trigger that listens to both columns (guard if session_id exists)
DROP TRIGGER IF EXISTS before_update_videos_sync_session_log ON videos;

DO $$
BEGIN
  IF EXISTS (
    SELECT 1
    FROM information_schema.columns
    WHERE table_schema = 'public'
      AND table_name = 'videos'
      AND column_name = 'session_id'
  ) THEN
    EXECUTE $trg$
      CREATE TRIGGER before_update_videos_sync_session_log
      BEFORE UPDATE OF status, session_id ON videos
      FOR EACH ROW
      EXECUTE FUNCTION trg_videos_sync_session_log()
    $trg$;
  ELSE
    EXECUTE $trg$
      CREATE TRIGGER before_update_videos_sync_session_log
      BEFORE UPDATE OF status ON videos
      FOR EACH ROW
      EXECUTE FUNCTION trg_videos_sync_session_log()
    $trg$;
  END IF;
END
$$;

COMMIT;