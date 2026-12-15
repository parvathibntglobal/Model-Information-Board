-- Add enrichment columns to speakers table
BEGIN;

ALTER TABLE speakers ADD COLUMN IF NOT EXISTS expertise TEXT[];
ALTER TABLE speakers ADD COLUMN IF NOT EXISTS affiliations TEXT[];
ALTER TABLE speakers ADD COLUMN IF NOT EXISTS enrichment_status TEXT DEFAULT 'pending';  -- pending/enriched/failed
ALTER TABLE speakers ADD COLUMN IF NOT EXISTS enriched_at TIMESTAMPTZ;

COMMIT;
