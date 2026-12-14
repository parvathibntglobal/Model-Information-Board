-- 076_insert_super_admin.sql
-- Insert or promote a Super Admin user directly in the users table (no env required).
-- Target: email=superadmin@local
-- Safe to run multiple times (idempotent). Requires users table to exist.
--
-- PORT NOTE (youtube_lane, phase 1): the team's file sets a fixed plaintext
-- password here, so every install gets the same super-admin login. Our copy
-- holds no password: _password is NULL and the block creates nothing. A
-- super admin comes from the team's other route, bootstrap_super_admin_account()
-- in src/api/utils.py, which reads INTERNAL_ADMIN_EMAIL / INTERNAL_ADMIN_PASSWORD
-- from the environment. The _password line and the NULL guard are the only changes.

BEGIN;

-- Ensure pgcrypto is available for bcrypt hashing via crypt()/gen_salt()
CREATE EXTENSION IF NOT EXISTS pgcrypto;

DO $$
DECLARE
    _uid UUID;
    _email TEXT := 'superadmin@local';
    _password TEXT := NULL;
    _full_name TEXT := 'Super Admin';
    _username TEXT := 'superadmin';
    _now TIMESTAMPTZ := NOW();
BEGIN
    -- If users table is missing (e.g., running this file standalone), no-op gracefully.
    IF to_regclass('public.users') IS NULL THEN
        RAISE NOTICE 'Table public.users not found; skipping super admin insert.';
        RETURN;
    END IF;

    IF _password IS NULL THEN
        RAISE NOTICE 'No super admin password in this file; use INTERNAL_ADMIN_* env vars.';
        RETURN;
    END IF;

    -- Find existing user by case-insensitive email
    SELECT id INTO _uid
    FROM public.users
    WHERE LOWER(email) = LOWER(_email)
    LIMIT 1;

    IF _uid IS NULL THEN
        -- Create new super admin
        INSERT INTO public.users (
            email, full_name, password_hash, role, is_admin, is_active, username, created_at, updated_at
        )
        VALUES (
            _email,
            _full_name,
            crypt(_password, gen_salt('bf', 12)),
            'super_admin',
            TRUE,
            TRUE,
            _username,
            _now,
            _now
        );
    ELSE
        -- Promote and reset password for existing user
        UPDATE public.users
        SET
            password_hash = crypt(_password, gen_salt('bf', 12)),
            role = 'super_admin',
            is_admin = TRUE,
            is_active = TRUE,
            full_name = COALESCE(_full_name, full_name),
            updated_at = _now
        WHERE id = _uid;
    END IF;
END $$;

COMMIT;