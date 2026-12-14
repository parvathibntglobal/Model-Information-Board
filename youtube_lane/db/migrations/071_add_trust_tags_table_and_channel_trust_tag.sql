-- Migration 071: Add trust_tags table and trust_tag to channels (idempotent)

BEGIN;

-- Create trust_tags table if it doesn't already exist
CREATE TABLE IF NOT EXISTS trust_tags (
    id SERIAL PRIMARY KEY,
    name VARCHAR(50) NOT NULL UNIQUE,
    description TEXT NOT NULL
);

-- Seed values, ignore if already present
INSERT INTO trust_tags (name, description) VALUES
('trusted', 'Consistently accurate and transparent'),
('reliable', 'Generally accurate; minor issues rare'),
('mixed', 'Varies; some accurate, some questionable'),
('dubious', 'Frequent red flags; requires verification'),
('untrusted', 'Regularly misleading or low-credibility'),
('unknown', 'Not enough signal yet (use as default)')
ON CONFLICT (name) DO NOTHING;

-- Add column if not exists
ALTER TABLE channels ADD COLUMN IF NOT EXISTS trust_tag VARCHAR(50);

-- Ensure default and backfill existing rows
ALTER TABLE channels ALTER COLUMN trust_tag SET DEFAULT 'unknown';
UPDATE channels SET trust_tag = 'unknown' WHERE trust_tag IS NULL;

-- Add FK constraint if it doesn't exist yet
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.table_constraints
        WHERE constraint_name = 'fk_channels_trust_tag'
          AND table_name = 'channels'
          AND constraint_type = 'FOREIGN KEY'
    ) THEN
        ALTER TABLE channels
            ADD CONSTRAINT fk_channels_trust_tag
            FOREIGN KEY (trust_tag)
            REFERENCES trust_tags(name);
    END IF;
END$$;

COMMIT;
