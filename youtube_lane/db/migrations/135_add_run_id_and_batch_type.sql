-- Migration 135: Add run_id to tweet_decisions, batch_type to x_batch_costs
-- Required for run_pipeline port from ai-news-scraper

ALTER TABLE tweet_decisions ADD COLUMN IF NOT EXISTS run_id INTEGER;
ALTER TABLE x_batch_costs ADD COLUMN IF NOT EXISTS batch_type TEXT;
