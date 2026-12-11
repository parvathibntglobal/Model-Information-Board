-- Migration 117: Add output_type column to ai_pis_queries
-- Allows queries to specify output format: report (default), newsletter, podcast

ALTER TABLE ai_pis_queries
    ADD COLUMN IF NOT EXISTS output_type VARCHAR(20) DEFAULT 'report';

COMMENT ON COLUMN ai_pis_queries.output_type IS
    'Desired output format: report (structured research report), newsletter (text newsletter), podcast (script for audio)';

UPDATE ai_pis_queries SET output_type = 'report' WHERE output_type IS NULL;
