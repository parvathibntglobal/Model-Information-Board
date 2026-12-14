-- Migration 146: Add confirmed column to feed_categories for admin approval flow
-- Existing rows (seed categories) default to TRUE; LLM auto-created ones will be FALSE.

ALTER TABLE feed_categories ADD COLUMN IF NOT EXISTS confirmed BOOLEAN DEFAULT TRUE;

COMMENT ON COLUMN feed_categories.confirmed IS 'FALSE = auto-created by LLM, pending admin review';
