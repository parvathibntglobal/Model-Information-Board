-- Migration 036: Drop problematic index on combined_summary
-- The btree index fails for long TEXT values exceeding 2704 bytes.
-- Dropping it resolves insertion errors. If indexing is needed later,
-- consider full-text search (tsvector) or MD5 hash functional index.

BEGIN;

DROP INDEX IF EXISTS idx_topics_combined_summary;

COMMIT;