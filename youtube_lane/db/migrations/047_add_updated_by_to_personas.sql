-- Migration 047: Add updated_by column to personas table
-- Adds updated_by UUID REFERENCES users(id) ON DELETE SET NULL for audit trail.
-- Idempotent ALTER with IF NOT EXISTS.

BEGIN;

ALTER TABLE personas
ADD COLUMN IF NOT EXISTS updated_by UUID REFERENCES users(id) ON DELETE SET NULL;

COMMIT;