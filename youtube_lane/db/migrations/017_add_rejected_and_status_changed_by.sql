-- Migration 017: Add REJECTED status and status_changed_by column; extend helper with changed_by and wrapper

BEGIN;

-- 1) Add REJECTED to video_status enum (positioned near collection statuses)
ALTER TYPE video_status ADD VALUE IF NOT EXISTS 'REJECTED' BEFORE 'SELECTED';

COMMIT;

BEGIN;

-- 2) Seed/update lookup description
INSERT INTO video_statuses (status, description) VALUES
  ('REJECTED','Rejected by admin')
ON CONFLICT (status) DO UPDATE SET description = EXCLUDED.description;

COMMIT;
BEGIN;

-- 3) Add status_changed_by column to videos (who changed the status)
ALTER TABLE videos
  ADD COLUMN IF NOT EXISTS status_changed_by TEXT;

COMMIT;
