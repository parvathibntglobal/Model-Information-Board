-- Migration: Add username to users (CI unique) and ensure role column exists
BEGIN;

-- Add username column (nullable for existing rows)
ALTER TABLE users ADD COLUMN IF NOT EXISTS username TEXT;

-- Case-insensitive unique username
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username_ci ON users (LOWER(username));

-- Ensure role column exists (project expects it)
ALTER TABLE users
  ADD COLUMN IF NOT EXISTS role TEXT
  DEFAULT 'user'
  CHECK (role IN ('user','admin','super_admin'));

-- Helpful index for role queries
CREATE INDEX IF NOT EXISTS idx_users_role ON users (role);

COMMIT;