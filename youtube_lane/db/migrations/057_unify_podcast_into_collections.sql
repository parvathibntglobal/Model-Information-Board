-- Add podcast generation status enum if not exists
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'podcast_generation_status') THEN
        CREATE TYPE podcast_generation_status AS ENUM (
            'PENDING',
            'IN_PROGRESS',
            'COMPLETED',
            'FAILED'
        );
    END IF;
END $$;

-- Add new columns to collections table for podcast functionality
ALTER TABLE collections
    ADD COLUMN IF NOT EXISTS podcast_generation_status podcast_generation_status DEFAULT 'PENDING',
    ADD COLUMN IF NOT EXISTS claim_token uuid DEFAULT NULL,
    ADD COLUMN IF NOT EXISTS claimed_by uuid DEFAULT NULL,
    ADD COLUMN IF NOT EXISTS claimed_at timestamptz DEFAULT NULL;

-- Add index for podcast status queries
CREATE INDEX IF NOT EXISTS idx_collections_podcast_generation_status 
    ON collections (podcast_generation_status);

-- Add index for claim token lookups
CREATE INDEX IF NOT EXISTS idx_collections_claim_token 
    ON collections (claim_token) 
    WHERE claim_token IS NOT NULL;

-- Add index for claimed_by queries
CREATE INDEX IF NOT EXISTS idx_collections_claimed_by 
    ON collections (claimed_by) 
    WHERE claimed_by IS NOT NULL;

-- Add foreign key constraint for claimed_by referencing users
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1
    FROM information_schema.table_constraints
    WHERE table_name = 'collections'
      AND constraint_name = 'fk_collections_claimed_by'
  ) THEN
    ALTER TABLE collections
        ADD CONSTRAINT fk_collections_claimed_by
        FOREIGN KEY (claimed_by)
        REFERENCES users(id)
        ON DELETE SET NULL;
  END IF;
END $$;

-- Add constraint to ensure claimed_at is set when claimed_by is set
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1
    FROM information_schema.table_constraints
    WHERE table_name = 'collections'
      AND constraint_name = 'check_claimed_at'
  ) THEN
    ALTER TABLE collections
        ADD CONSTRAINT check_claimed_at
        CHECK ((claimed_by IS NULL AND claimed_at IS NULL) OR
               (claimed_by IS NOT NULL AND claimed_at IS NOT NULL));
  END IF;
END $$;

-- Add constraint to ensure claim_token is set when claimed_by is set
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1
    FROM information_schema.table_constraints
    WHERE table_name = 'collections'
      AND constraint_name = 'check_claim_token'
  ) THEN
    ALTER TABLE collections
        ADD CONSTRAINT check_claim_token
        CHECK ((claimed_by IS NULL AND claim_token IS NULL) OR
               (claimed_by IS NOT NULL AND claim_token IS NOT NULL));
  END IF;
END $$;

-- Comment on new columns
COMMENT ON COLUMN collections.podcast_generation_status IS 'Status of podcast generation for this collection';
COMMENT ON COLUMN collections.claim_token IS 'UUID token for claiming this collection for podcast generation';
COMMENT ON COLUMN collections.claimed_by IS 'User ID who claimed this collection for podcast generation';
COMMENT ON COLUMN collections.claimed_at IS 'Timestamp when this collection was claimed for podcast generation';