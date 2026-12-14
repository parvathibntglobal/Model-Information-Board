-- Migration 129: Add input_tokens, output_tokens, and tweets_fetched to x_job_runs and x_pipeline_runs
-- Splits total_tokens into input (prompt) and output (completion) for cost tracking.
-- Adds tweets_fetched to track how many tweets each job run processed.

ALTER TABLE x_job_runs
    ADD COLUMN IF NOT EXISTS input_tokens BIGINT DEFAULT 0,
    ADD COLUMN IF NOT EXISTS output_tokens BIGINT DEFAULT 0,
    ADD COLUMN IF NOT EXISTS tweets_fetched INT DEFAULT 0;

ALTER TABLE x_pipeline_runs
    ADD COLUMN IF NOT EXISTS input_tokens BIGINT DEFAULT 0,
    ADD COLUMN IF NOT EXISTS output_tokens BIGINT DEFAULT 0,
    ADD COLUMN IF NOT EXISTS tweets_fetched INT DEFAULT 0;
