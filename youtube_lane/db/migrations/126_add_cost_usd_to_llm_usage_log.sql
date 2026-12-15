-- Migration 126: Add cost_usd column to llm_usage_log
-- Stores per-call cost in USD from OpenRouter's usage.total_cost response field.
-- NULL for non-LLM sources (x, rapidapi, reddit).
ALTER TABLE llm_usage_log ADD COLUMN IF NOT EXISTS cost_usd NUMERIC(10,6);
