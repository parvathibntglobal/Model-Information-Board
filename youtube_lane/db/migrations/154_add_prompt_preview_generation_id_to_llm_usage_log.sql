-- Migration 154: Add prompt_preview and generation_id to llm_usage_log
-- Supports the new auto-intercepting LLM call monitor

ALTER TABLE llm_usage_log ADD COLUMN IF NOT EXISTS prompt_preview TEXT;
ALTER TABLE llm_usage_log ADD COLUMN IF NOT EXISTS generation_id  TEXT;

-- Unique index for upsert dedup: auto-monitor inserts first, manual
-- track_llm_usage() merges into the same row via ON CONFLICT.
-- NULLs are excluded so rows without generation_id don't conflict.
CREATE UNIQUE INDEX IF NOT EXISTS idx_llm_usage_log_generation_id
    ON llm_usage_log (generation_id) WHERE generation_id IS NOT NULL;

COMMENT ON COLUMN llm_usage_log.prompt_preview IS
    'First ~3 lines of the user/system prompt (truncated to 500 chars)';
COMMENT ON COLUMN llm_usage_log.generation_id IS
    'OpenRouter/OpenAI generation/completion ID from the response';
