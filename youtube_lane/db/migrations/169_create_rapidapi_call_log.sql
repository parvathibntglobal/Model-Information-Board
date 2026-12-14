-- Migration: Per-request RapidAPI call log for the Twitter (twitter241) pipeline
--
-- Captures every HTTP call made to RapidAPI so we can compute units consumed
-- per request (delta of x-ratelimit-rapid-free-plans-hard-limit-remaining)
-- and reconcile DB-side counters against the RapidAPI dashboard.
--
-- Also adds rapid_units to x_job_runs so aggregate UI cards can show the
-- unit-cost (not just request count) per job run.

CREATE TABLE IF NOT EXISTS rapidapi_call_log (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMPTZ DEFAULT NOW(),

    pipeline VARCHAR(64),                     -- 'twitter_main' | 'twitter_growth' | 'twitter_handle_scorer' | ...
    pipeline_run_id INTEGER,                  -- FK-like to x_pipeline_runs.id (NULL when called outside a pipeline run)

    endpoint VARCHAR(128),                    -- '/search-v2' | '/list-timeline' | '/tweet-details' | '/tweet-by-ids' | '/user'
    method VARCHAR(8) DEFAULT 'GET',
    api_host VARCHAR(255),

    request_id VARCHAR(255),                  -- x-rapidapi-request-id (cross-ref with dashboard)
    status_code INTEGER,

    plan_limit BIGINT,                        -- x-ratelimit-rapid-free-plans-hard-limit-limit
    plan_remaining BIGINT,                    -- x-ratelimit-rapid-free-plans-hard-limit-remaining (after this call)
    plan_remaining_before BIGINT,             -- previous remaining (process-local; NULL on first call)
    units_consumed INTEGER,                   -- = plan_remaining_before - plan_remaining (NULL when not derivable)

    requests_limit INTEGER,                   -- x-ratelimit-requests-limit
    requests_remaining INTEGER,               -- x-ratelimit-requests-remaining
    reset_seconds BIGINT,                     -- x-ratelimit-rapid-free-plans-hard-limit-reset (or requests-reset)

    region VARCHAR(64),                       -- x-rapidapi-region
    response_bytes INTEGER,
    duration_ms INTEGER,

    params_json JSONB,                        -- request params (cursor truncated)
    raw_headers JSONB                         -- full response header dict (forensics; can be dropped later)
);

CREATE INDEX IF NOT EXISTS idx_rapidapi_call_log_ts        ON rapidapi_call_log (ts);
CREATE INDEX IF NOT EXISTS idx_rapidapi_call_log_endpoint  ON rapidapi_call_log (endpoint, ts);
CREATE INDEX IF NOT EXISTS idx_rapidapi_call_log_pipeline  ON rapidapi_call_log (pipeline, ts);
CREATE INDEX IF NOT EXISTS idx_rapidapi_call_log_run       ON rapidapi_call_log (pipeline_run_id);

ALTER TABLE x_job_runs       ADD COLUMN IF NOT EXISTS rapid_units BIGINT DEFAULT 0;
ALTER TABLE x_pipeline_runs  ADD COLUMN IF NOT EXISTS rapid_units BIGINT DEFAULT 0;

-- Verify:
-- SELECT column_name, data_type FROM information_schema.columns WHERE table_name='rapidapi_call_log' ORDER BY ordinal_position;
-- SELECT column_name FROM information_schema.columns WHERE table_name='x_job_runs' AND column_name='rapid_units';
-- SELECT column_name FROM information_schema.columns WHERE table_name='x_pipeline_runs' AND column_name='rapid_units';
