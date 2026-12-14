BEGIN;

-- Add a flag to identify guest accounts provisioned for anonymous browsers
ALTER TABLE users
    ADD COLUMN IF NOT EXISTS is_guest BOOLEAN NOT NULL DEFAULT FALSE;

-- Helpful index for admin/reporting or future cleanup tasks
CREATE INDEX IF NOT EXISTS idx_users_is_guest ON users (is_guest);

COMMIT;