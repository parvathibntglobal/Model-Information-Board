-- Migration 010: Add NER statuses to video_status and seed video_statuses

BEGIN;

-- Add NER-related statuses (placed before COMPLETED for logical ordering)
ALTER TYPE video_status ADD VALUE IF NOT EXISTS 'NER_STARTED' BEFORE 'COMPLETED';
ALTER TYPE video_status ADD VALUE IF NOT EXISTS 'NER_COMPLETED' BEFORE 'COMPLETED';
ALTER TYPE video_status ADD VALUE IF NOT EXISTS 'NER_FAILED' BEFORE 'COMPLETED';

-- Seed/update lookup descriptions
INSERT INTO video_statuses (status, description) VALUES
('NER_STARTED', 'NER Started'),
('NER_COMPLETED', 'NER done'),
('NER_FAILED', 'NER failed')
ON CONFLICT (status) DO UPDATE SET description = EXCLUDED.description;

COMMIT;