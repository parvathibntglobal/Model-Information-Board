-- Migration: Rename llm_usage_log source 'openrouter' → 'youtube' for frontend filtering
-- OPENROUTER_API_KEY calls = 'youtube', X_OPENROUTER_API_KEY calls = 'x'

-- Update existing records
UPDATE llm_usage_log SET source = 'youtube' WHERE source = 'openrouter';

-- Change column default for new records
ALTER TABLE llm_usage_log ALTER COLUMN source SET DEFAULT 'youtube';
