-- 075_promote_first_admin_to_super_admin.sql
-- Purpose: Ensure the system has exactly one super admin by promoting the earliest existing admin
--          to role = 'super_admin' when no super_admin exists yet.
-- Notes:
--   - Does NOT create any new account.
--   - Does NOT rely on environment variables.
--   - Safe to run multiple times; it is a no-op once a super_admin exists.

BEGIN;

-- Guard: ensure the 'role' column exists with the expected constraint (no-op if already present)
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1
    FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'users' AND column_name = 'role'
  ) THEN
    ALTER TABLE public.users
      ADD COLUMN role TEXT DEFAULT 'user'
      CHECK (role IN ('user','admin','super_admin'));
  END IF;
END$$;

-- Promote the earliest-created admin to super_admin if (and only if) no super_admin exists.
WITH super_present AS (
  SELECT COUNT(*) AS cnt FROM public.users WHERE role = 'super_admin'
),
candidate AS (
  SELECT id
  FROM public.users
  WHERE role = 'admin'
  ORDER BY created_at ASC NULLS LAST, id ASC
  LIMIT 1
)
UPDATE public.users u
SET role = 'super_admin',
    updated_at = NOW()
FROM super_present sp
WHERE u.id IN (SELECT id FROM candidate)
  AND sp.cnt = 0;

COMMIT;