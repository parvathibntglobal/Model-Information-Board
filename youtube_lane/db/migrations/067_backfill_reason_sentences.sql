BEGIN;

-- Backfill sentence-level reasons to avoid empty fields in existing rows.

-- Ensure SELECTED items have a human-readable select reason.
UPDATE public.videos
SET reason = 'Selected because the title/description indicate AI/tech relevance.'
WHERE status::text = 'SELECTED'
  AND (reason IS NULL OR btrim(reason) = '');

-- Ensure SKIPPED items have a human-readable skip reason.
UPDATE public.videos
SET skip_reason = 'Skipped because it does not appear related to AI/technology.'
WHERE status::text = 'SKIPPED'
  AND (skip_reason IS NULL OR btrim(skip_reason) = '');

COMMIT;