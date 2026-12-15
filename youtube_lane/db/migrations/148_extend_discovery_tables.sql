-- Migration 148: Extend discovery tables for multi-source handle discovery
-- Adds source tracking to discovered_handles, user_id to handle_scores,
-- and creates monitored_handles + newsletter_posts tables.

-- Add source and context columns to discovered_handles
ALTER TABLE discovered_handles
ADD COLUMN IF NOT EXISTS source TEXT DEFAULT 'unknown',
ADD COLUMN IF NOT EXISTS context TEXT;

-- Add user_id to handle_scores (needed for /user-tweets endpoint)
ALTER TABLE handle_scores
ADD COLUMN IF NOT EXISTS user_id TEXT;

-- Create monitored_handles table for approved handles
CREATE TABLE IF NOT EXISTS monitored_handles (
    username TEXT PRIMARY KEY,
    user_id TEXT,
    credibility_score INT,
    fetch_frequency TEXT DEFAULT '6h',
    source TEXT,
    added_at TIMESTAMPTZ DEFAULT NOW(),
    last_fetched_at TIMESTAMPTZ
);

-- Create newsletter_posts table for tracking newsletter articles
CREATE TABLE IF NOT EXISTS newsletter_posts (
    id BIGINT PRIMARY KEY,
    slug TEXT,
    canonical_url TEXT UNIQUE,
    title TEXT,
    post_date TIMESTAMP,
    source TEXT DEFAULT 'latent_space',
    fetched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    processed BOOLEAN DEFAULT FALSE
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_discovered_handles_source ON discovered_handles(source);
CREATE INDEX IF NOT EXISTS idx_handle_scores_status ON handle_scores(status);
CREATE INDEX IF NOT EXISTS idx_monitored_handles_fetch ON monitored_handles(fetch_frequency);
CREATE INDEX IF NOT EXISTS idx_newsletter_posts_processed ON newsletter_posts(processed);
CREATE INDEX IF NOT EXISTS idx_newsletter_posts_source ON newsletter_posts(source);
