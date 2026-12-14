-- Add tags and personas columns to topics table for enrichment compatibility
ALTER TABLE topics
ADD COLUMN IF NOT EXISTS tags JSONB DEFAULT '[]'::jsonb,
ADD COLUMN IF NOT EXISTS personas JSONB DEFAULT '[]'::jsonb;

-- Update existing rows to have empty arrays if columns were added
UPDATE topics SET tags = '[]'::jsonb WHERE tags IS NULL;
UPDATE topics SET personas = '[]'::jsonb WHERE personas IS NULL;