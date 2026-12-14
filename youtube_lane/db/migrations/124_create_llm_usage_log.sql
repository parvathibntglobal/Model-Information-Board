-- Migration 124: Create llm_usage_log table for API call tracking
-- Tracks token usage, latency, and errors per LLM/API call across all modules and sources

CREATE TABLE IF NOT EXISTS llm_usage_log (
    id                BIGSERIAL PRIMARY KEY,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    source            TEXT NOT NULL DEFAULT 'openrouter',
    module            TEXT NOT NULL,
    step_label        TEXT NOT NULL,
    query_id          TEXT,
    model             TEXT,
    prompt_tokens     INTEGER,
    completion_tokens INTEGER,
    total_tokens      INTEGER,
    latency_ms        INTEGER,
    http_status       INTEGER,
    error             TEXT
);

CREATE INDEX IF NOT EXISTS idx_llm_usage_log_created
    ON llm_usage_log (created_at DESC);

CREATE INDEX IF NOT EXISTS idx_llm_usage_log_source
    ON llm_usage_log (source, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_llm_usage_log_module
    ON llm_usage_log (module, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_llm_usage_log_query
    ON llm_usage_log (query_id) WHERE query_id IS NOT NULL;

COMMENT ON TABLE llm_usage_log IS
    'Tracks every LLM/API call: source (openrouter, x, reddit, rapidapi, etc.), tokens, latency, errors. Used for usage analytics and cost monitoring.';
