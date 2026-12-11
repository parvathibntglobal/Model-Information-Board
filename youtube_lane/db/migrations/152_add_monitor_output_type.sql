-- Migration 152: Add 'monitor' as valid output_type for ai_pis_queries
-- The output_type column (VARCHAR(20), added in migration 117) has no CHECK
-- constraint, so this migration adds one to enforce allowed values including
-- the new 'monitor' type.

BEGIN;

ALTER TABLE ai_pis_queries
    ADD CONSTRAINT chk_ai_pis_queries_output_type
    CHECK (output_type IN ('report', 'newsletter', 'podcast', 'monitor'));

COMMENT ON COLUMN ai_pis_queries.output_type IS
    'Desired output format: report (structured research report), newsletter (text newsletter), '
    'podcast (script for audio), monitor (24/7 monitoring agent)';

COMMIT;
