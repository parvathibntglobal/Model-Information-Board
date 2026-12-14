-- Migration 127: Create X (Twitter/Reddit) tables
-- Ported from ai-news-scraper backend/db/__init__.py

-- ============================================================
-- Twitter tables
-- ============================================================

CREATE TABLE IF NOT EXISTS x_articles (
    id SERIAL PRIMARY KEY,
    url TEXT UNIQUE NOT NULL,
    title TEXT,
    text TEXT,
    embedding JSONB,
    relevance_score FLOAT,
    engagement_score INT,
    final_score FLOAT,
    source TEXT,
    subreddit TEXT,
    tweetid TEXT,
    created_at_ist TIMESTAMP,
    processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS x_user_interactions (
    id SERIAL PRIMARY KEY,
    user_id INT NOT NULL,
    article_url TEXT NOT NULL,
    clicked BOOLEAN DEFAULT FALSE,
    read_time INT DEFAULT 0,
    saved BOOLEAN DEFAULT FALSE,
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT unique_x_user_article UNIQUE (user_id, article_url)
);

CREATE TABLE IF NOT EXISTS x_user_embeddings (
    id SERIAL PRIMARY KEY,
    user_id INT NOT NULL UNIQUE,
    embedding JSONB,
    generated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    interaction_count_at_last_update INT DEFAULT 0,
    subreddits_at_last_update JSONB DEFAULT '[]'::jsonb
);

CREATE TABLE IF NOT EXISTS x_keywords (
    id SERIAL PRIMARY KEY,
    keywords JSONB,
    generated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS tweet_metrics (
    id SERIAL PRIMARY KEY,
    tweetid TEXT,
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    likes INTEGER,
    retweets INTEGER,
    views INTEGER,
    replies INTEGER,
    quotes INTEGER,
    CONSTRAINT unique_tweet_metrics_tweetid_timestamp UNIQUE (tweetid, timestamp)
);

CREATE TABLE IF NOT EXISTS tweet_decisions (
    id SERIAL PRIMARY KEY,
    url TEXT,
    text TEXT,
    title TEXT,
    engagement_score FLOAT,
    tweetid TEXT UNIQUE,
    status TEXT,
    skip_reason TEXT,
    select_reason TEXT,
    relevancescore INT,
    rationale TEXT,
    list_name TEXT,
    start_time TIMESTAMP,
    end_time TIMESTAMP,
    created_at_ist TIMESTAMP,
    view_count INT,
    skip_api_calls BOOLEAN DEFAULT FALSE,
    embed_html TEXT,
    author TEXT,
    processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS twitter_lists (
    id SERIAL PRIMARY KEY,
    list_id BIGINT UNIQUE,
    name TEXT,
    last_fetched_at TIMESTAMP,
    last_tweet_id BIGINT
);

CREATE TABLE IF NOT EXISTS scrape_runs (
    id SERIAL PRIMARY KEY,
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    tweet_count INT,
    api_call_count INT,
    list_ids JSONB,
    recheck_api_calls INT DEFAULT 0
);

CREATE TABLE IF NOT EXISTS tweet_velocities (
    id SERIAL PRIMARY KEY,
    tweetid TEXT,
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    velocity FLOAT,
    age_hours FLOAT,
    weighted_engagement FLOAT,
    tier TEXT
);

CREATE TABLE IF NOT EXISTS x_job_runs (
    id SERIAL PRIMARY KEY,
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    type TEXT,
    rapid_calls INT DEFAULT 0,
    llm_calls INT DEFAULT 0,
    total_tokens BIGINT DEFAULT 0
);

CREATE TABLE IF NOT EXISTS x_batch_costs (
    id SERIAL PRIMARY KEY,
    job_run_id INTEGER REFERENCES x_job_runs(id),
    batch_number INTEGER,
    input_cost DECIMAL(10, 8),
    output_cost DECIMAL(10, 8),
    total_cost DECIMAL(10, 8),
    per_tweet_cost DECIMAL(10, 8),
    tweet_count INTEGER
);

CREATE TABLE IF NOT EXISTS x_posts (
    id BIGINT PRIMARY KEY,
    slug TEXT,
    canonical_url TEXT,
    post_date TIMESTAMP,
    fetched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    processed BOOLEAN DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS discovered_handles (
    username TEXT PRIMARY KEY,
    first_seen_post BIGINT,
    discovered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS handle_scores (
    username TEXT PRIMARY KEY,
    followers INT,
    following INT,
    listed_count INT,
    verified BOOLEAN,
    account_age_years FLOAT,
    credibility_score INT,
    status TEXT,
    last_scored_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS x_pipeline_runs (
    id SERIAL PRIMARY KEY,
    job_type TEXT,
    source TEXT,
    started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    ended_at TIMESTAMP,
    status TEXT DEFAULT 'IN_PROGRESS',
    list_ids JSONB,
    counters JSONB,
    rapid_calls INT DEFAULT 0,
    llm_calls INT DEFAULT 0,
    total_tokens BIGINT DEFAULT 0,
    error_summary TEXT
);

CREATE TABLE IF NOT EXISTS discovered_tweets (
    tweet_id BIGINT PRIMARY KEY,
    first_seen_post BIGINT,
    url TEXT,
    discovered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ============================================================
-- Reddit tables
-- ============================================================

CREATE TABLE IF NOT EXISTS subreddits (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT UNIQUE NOT NULL,
    display_name TEXT,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS reddit_posts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title TEXT,
    author TEXT,
    subreddit TEXT,
    permalink TEXT UNIQUE,
    url TEXT,
    created_utc FLOAT,
    upvotes INT DEFAULT 0,
    num_comments INT DEFAULT 0,
    selftext TEXT,
    time_period TEXT DEFAULT 'daily',
    source TEXT DEFAULT 'monitored',
    engagement_score INT DEFAULT 0,
    is_archived BOOLEAN DEFAULT FALSE,
    fetched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS reddit_tweets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    post_id UUID REFERENCES reddit_posts(id),
    tweet1 TEXT,
    tweet2 TEXT,
    rejection_reason TEXT,
    was_forced BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS reddit_keywords (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    keyword TEXT UNIQUE NOT NULL,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ============================================================
-- Performance indexes
-- ============================================================

CREATE INDEX IF NOT EXISTS idx_x_articles_source ON x_articles(source);
CREATE INDEX IF NOT EXISTS idx_x_articles_subreddit ON x_articles(subreddit);
CREATE INDEX IF NOT EXISTS idx_x_articles_final_score ON x_articles(final_score DESC);
CREATE INDEX IF NOT EXISTS idx_tweet_decisions_status ON tweet_decisions(status);
CREATE INDEX IF NOT EXISTS idx_tweet_decisions_start_time ON tweet_decisions(start_time);
CREATE INDEX IF NOT EXISTS idx_tweet_decisions_status_start ON tweet_decisions(status, start_time);
CREATE INDEX IF NOT EXISTS idx_tweet_metrics_tweetid ON tweet_metrics(tweetid);
CREATE INDEX IF NOT EXISTS idx_tweet_metrics_timestamp ON tweet_metrics(tweetid, timestamp);
CREATE INDEX IF NOT EXISTS idx_tweet_velocities_tweetid ON tweet_velocities(tweetid);
CREATE INDEX IF NOT EXISTS idx_x_user_interactions_user ON x_user_interactions(user_id);
CREATE INDEX IF NOT EXISTS idx_x_job_runs_type_timestamp ON x_job_runs(type, timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_scrape_runs_timestamp ON scrape_runs(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_reddit_posts_time_period ON reddit_posts(time_period, engagement_score DESC);
CREATE INDEX IF NOT EXISTS idx_reddit_posts_subreddit ON reddit_posts(subreddit);
CREATE INDEX IF NOT EXISTS idx_reddit_posts_permalink ON reddit_posts(permalink);
CREATE INDEX IF NOT EXISTS idx_reddit_tweets_post_id ON reddit_tweets(post_id);
CREATE INDEX IF NOT EXISTS idx_reddit_keywords_active ON reddit_keywords(is_active);
