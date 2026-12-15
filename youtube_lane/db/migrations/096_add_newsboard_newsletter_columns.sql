-- Migration: Add newsletter preview and full text columns to newsboard_runs
-- Purpose: Persist the newsletter output in two dedicated columns for quick access

ALTER TABLE newsboard_runs
  ADD COLUMN IF NOT EXISTS newsletter_preview TEXT,
  ADD COLUMN IF NOT EXISTS newsletter_text    TEXT;

