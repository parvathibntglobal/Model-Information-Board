-- Migration: Backfill users.role from legacy is_admin flag
BEGIN;

-- Promote admins to role = 'admin' where role not already set or defaulted to 'user'
UPDATE users
SET role = 'admin'
WHERE is_admin = TRUE
  AND (role IS NULL OR role = 'user');

COMMIT;