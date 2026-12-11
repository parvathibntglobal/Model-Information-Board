-- Migration 129: Create news-ai-publisher tables (MongoDB → PostgreSQL)
-- These tables support the news pipeline: scraping, curation, content generation, publishing

BEGIN;

-- 1. Pipeline runs
CREATE TABLE IF NOT EXISTS news_pipeline_runs (
    id          BIGSERIAL PRIMARY KEY,
    run_id      UUID NOT NULL UNIQUE,
    topics      TEXT[] NOT NULL DEFAULT '{}',
    platforms   TEXT[] NOT NULL DEFAULT '{}',
    dry_run     BOOLEAN NOT NULL DEFAULT FALSE,
    status      TEXT NOT NULL DEFAULT 'running',
    started_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    articles_found   INT NOT NULL DEFAULT 0,
    articles_curated INT NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_news_pipeline_runs_started
    ON news_pipeline_runs (started_at DESC);

-- 2. Articles (raw scraped)
CREATE TABLE IF NOT EXISTS news_articles (
    id              BIGSERIAL PRIMARY KEY,
    run_id          UUID NOT NULL REFERENCES news_pipeline_runs (run_id) ON DELETE CASCADE,
    topic           TEXT NOT NULL,
    url             TEXT NOT NULL,
    title           TEXT NOT NULL DEFAULT '',
    source          TEXT NOT NULL DEFAULT '',
    description     TEXT DEFAULT '',
    author          TEXT DEFAULT '',
    published_at    TIMESTAMPTZ,
    full_content    TEXT DEFAULT '',
    has_full_content BOOLEAN NOT NULL DEFAULT FALSE,
    content_length  INT NOT NULL DEFAULT 0,
    content_score   DOUBLE PRECISION DEFAULT 0,
    keyword_score   DOUBLE PRECISION DEFAULT 0,
    recency_score   DOUBLE PRECISION DEFAULT 0,
    source_score    DOUBLE PRECISION DEFAULT 0,
    depth_score     DOUBLE PRECISION DEFAULT 0,
    entities        JSONB DEFAULT '{}',
    highlights      JSONB DEFAULT '[]',
    keyword_mentions JSONB DEFAULT '{}',
    virality_score  DOUBLE PRECISION DEFAULT 0,
    virality_label  TEXT,
    virality_dimensions JSONB DEFAULT '{}',
    scraped_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_news_articles_run_topic
    ON news_articles (run_id, topic);
CREATE INDEX IF NOT EXISTS idx_news_articles_url
    ON news_articles (url);
CREATE INDEX IF NOT EXISTS idx_news_articles_scraped
    ON news_articles (scraped_at DESC);
CREATE INDEX IF NOT EXISTS idx_news_articles_content_score
    ON news_articles (content_score DESC);
CREATE INDEX IF NOT EXISTS idx_news_articles_fts
    ON news_articles USING gin (
        to_tsvector('english',
            coalesce(title, '') || ' ' ||
            coalesce(description, '') || ' ' ||
            coalesce(topic, '') || ' ' ||
            coalesce(source, '')
        )
    );

-- 3. Curated articles
CREATE TABLE IF NOT EXISTS news_curated_articles (
    id              BIGSERIAL PRIMARY KEY,
    run_id          UUID NOT NULL REFERENCES news_pipeline_runs (run_id) ON DELETE CASCADE,
    topic           TEXT NOT NULL,
    url             TEXT NOT NULL,
    title           TEXT NOT NULL DEFAULT '',
    source          TEXT DEFAULT '',
    author          TEXT DEFAULT '',
    description     TEXT DEFAULT '',
    full_content    TEXT DEFAULT '',
    relevance_score DOUBLE PRECISION DEFAULT 0,
    curation_summary TEXT DEFAULT '',
    rank            INT NOT NULL DEFAULT 0,
    total_candidates INT NOT NULL DEFAULT 0,
    virality_score  DOUBLE PRECISION DEFAULT 0,
    virality_label  TEXT,
    curated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_news_curated_run_topic
    ON news_curated_articles (run_id, topic);

-- 4. Generated content
CREATE TABLE IF NOT EXISTS news_generated_content (
    id              BIGSERIAL PRIMARY KEY,
    run_id          UUID NOT NULL REFERENCES news_pipeline_runs (run_id) ON DELETE CASCADE,
    topic           TEXT NOT NULL,
    linkedin_post   TEXT DEFAULT '',
    linkedin_hashtags TEXT[] DEFAULT '{}',
    linkedin_chars  INT DEFAULT 0,
    medium_title    TEXT DEFAULT '',
    medium_body     TEXT DEFAULT '',
    medium_word_count INT DEFAULT 0,
    substack_subject TEXT DEFAULT '',
    substack_body   TEXT DEFAULT '',
    substack_chars  INT DEFAULT 0,
    generated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (run_id, topic)
);

-- 5. Publish results
CREATE TABLE IF NOT EXISTS news_publish_results (
    id          BIGSERIAL PRIMARY KEY,
    run_id      UUID NOT NULL REFERENCES news_pipeline_runs (run_id) ON DELETE CASCADE,
    topic       TEXT NOT NULL,
    platform    TEXT NOT NULL,
    success     BOOLEAN NOT NULL DEFAULT FALSE,
    url         TEXT DEFAULT '',
    post_id     TEXT DEFAULT '',
    error       TEXT DEFAULT '',
    published_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_news_publish_run_topic
    ON news_publish_results (run_id, topic);

-- 6. Engagement metrics
CREATE TABLE IF NOT EXISTS news_engagement_metrics (
    id              BIGSERIAL PRIMARY KEY,
    run_id          UUID NOT NULL REFERENCES news_pipeline_runs (run_id) ON DELETE CASCADE,
    topic           TEXT NOT NULL,
    platform        TEXT NOT NULL,
    post_id         TEXT DEFAULT '',
    post_url        TEXT DEFAULT '',
    published_at    TIMESTAMPTZ,
    predicted_score DOUBLE PRECISION DEFAULT 0,
    predicted_label TEXT DEFAULT '',
    checkpoints     JSONB DEFAULT '{}',
    normalized_score DOUBLE PRECISION DEFAULT 0,
    k_factor        DOUBLE PRECISION DEFAULT 0,
    prediction_error DOUBLE PRECISION DEFAULT 0,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (run_id, platform, topic)
);

-- 7. Schedules
CREATE TABLE IF NOT EXISTS news_schedules (
    id          BIGSERIAL PRIMARY KEY,
    topic       TEXT NOT NULL UNIQUE,
    frequency   TEXT NOT NULL DEFAULT 'daily',
    label       TEXT DEFAULT '',
    dry_run     BOOLEAN NOT NULL DEFAULT FALSE,
    enabled     BOOLEAN NOT NULL DEFAULT TRUE,
    next_run    TIMESTAMPTZ,
    last_run_at TIMESTAMPTZ,
    last_run_status TEXT,
    last_articles_found   INT DEFAULT 0,
    last_articles_curated INT DEFAULT 0,
    run_count   INT DEFAULT 0,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 8. User interests
CREATE TABLE IF NOT EXISTS news_user_interests (
    id          BIGSERIAL PRIMARY KEY,
    industries  JSONB DEFAULT '[]',
    companies   JSONB DEFAULT '[]',
    people      JSONB DEFAULT '[]',
    technologies JSONB DEFAULT '[]',
    content_preferences JSONB DEFAULT '{}',
    accepted_topics JSONB DEFAULT '[]',
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 9. Scraper sources
CREATE TABLE IF NOT EXISTS news_scraper_sources (
    id          BIGSERIAL PRIMARY KEY,
    source_id   TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    enabled     BOOLEAN NOT NULL DEFAULT TRUE,
    builtin     BOOLEAN NOT NULL DEFAULT FALSE,
    url_template TEXT DEFAULT '',
    priority    INT DEFAULT 0,
    icon        TEXT DEFAULT '',
    color       TEXT DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 10. Publish platforms
CREATE TABLE IF NOT EXISTS news_publish_platforms (
    id          BIGSERIAL PRIMARY KEY,
    platform_id TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    enabled     BOOLEAN NOT NULL DEFAULT TRUE,
    icon        TEXT DEFAULT '',
    color       TEXT DEFAULT '',
    description TEXT DEFAULT '',
    config_keys JSONB DEFAULT '[]',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

COMMIT;
