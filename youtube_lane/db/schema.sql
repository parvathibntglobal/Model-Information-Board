-- Base schema for YouTube Video Collection & Processing backend
-- Target database: PostgreSQL 14+

BEGIN;

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

CREATE TYPE ingestion_source AS ENUM (
  'SUBSCRIPTIONS',
  'HOME',
  'KEYWORDS',
  'AI_FILTERED',
  'NEW_TO_YOU',
  'CHANNEL_HISTORY'
);
CREATE TYPE ingestion_status AS ENUM ('SUCCESS', 'PARTIAL', 'FAILED');
CREATE TYPE ranking_decision AS ENUM ('INCLUDED', 'WATCHLIST', 'EXCLUDED');
CREATE TYPE video_status AS ENUM (
'NEW',
'SELECTED',
'SKIPPED',
'METADATA_FETCHING_STARTED',
'METADATA_FETCHED',
'METADATA_FETCHING_FAILED',
'DOWNLOAD_STARTED',
'DOWNLOADED',
'DOWNLOAD_FAILED',
'DIARIZATION_STARTED',
'DIARIZED',
'DIARIZATION_FAILED',
'TRANSCRIPTION_STARTED',
'TRANSCRIBED',
'TRANSCRIPTION_FAILED',
'NER_STARTED',
'NER_COMPLETED',
'NER_FAILED',
'COMPLETED',
'FAILED'
);

CREATE TABLE channels (
    id SERIAL PRIMARY KEY,
    yt_channel_id TEXT NOT NULL UNIQUE,
    name TEXT,
    custom_url TEXT,
    subscribers_est BIGINT,
    country TEXT,
    initial_full_scrape_completed BOOLEAN DEFAULT FALSE NOT NULL,
    is_subscribed BOOLEAN DEFAULT FALSE NOT NULL,
    initial_scraped_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW() NOT NULL,
    updated_at TIMESTAMPTZ DEFAULT NOW() NOT NULL
);

CREATE TABLE videos (
    id BIGSERIAL PRIMARY KEY,
    yt_video_id TEXT NOT NULL UNIQUE,
    yt_channel_id TEXT NOT NULL,
    title TEXT NOT NULL,
    watch_url TEXT NOT NULL,
    description TEXT,
    published_at TIMESTAMPTZ,
    duration_sec INT,
    view_count BIGINT,
    like_count BIGINT,
    comment_count BIGINT,
    is_live BOOLEAN DEFAULT FALSE,
    language TEXT,
    category TEXT,
    thumbnail_url TEXT,
    thumb_object_key TEXT,
    raw_payload JSONB,
    created_at TIMESTAMPTZ DEFAULT NOW() NOT NULL,
    updated_at TIMESTAMPTZ DEFAULT NOW() NOT NULL,
    status video_status NOT NULL DEFAULT 'NEW',
    CONSTRAINT fk_videos_channel
        FOREIGN KEY (yt_channel_id)
        REFERENCES channels (yt_channel_id)
        ON UPDATE CASCADE
);

CREATE TABLE recommendations (
    id BIGSERIAL PRIMARY KEY,
    yt_video_id TEXT NOT NULL,
    discovered_at TIMESTAMPTZ NOT NULL,
    surface TEXT,
    feed_type TEXT NOT NULL DEFAULT 'UNKNOWN',
    rank_position INT,
    context JSONB,
    CONSTRAINT fk_recommendations_video
        FOREIGN KEY (yt_video_id)
        REFERENCES videos (yt_video_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE
);

CREATE TABLE keyword_queries (
    id BIGSERIAL PRIMARY KEY,
    keyword TEXT NOT NULL,
    run_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    filter JSONB,
    result_count INT
);

CREATE TABLE keyword_results (
    id BIGSERIAL PRIMARY KEY,
    keyword_query_id BIGINT NOT NULL,
    yt_video_id TEXT NOT NULL,
    rank_position INT,
    matched_terms TEXT[],
    CONSTRAINT fk_kw_results_query
        FOREIGN KEY (keyword_query_id)
        REFERENCES keyword_queries (id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,
    CONSTRAINT fk_kw_results_video
        FOREIGN KEY (yt_video_id)
        REFERENCES videos (yt_video_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE
);

CREATE TABLE tags (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    type TEXT DEFAULT 'topic'
);

CREATE TABLE video_tags (
    yt_video_id TEXT NOT NULL,
    tag_id INT NOT NULL,
    PRIMARY KEY (yt_video_id, tag_id),
    CONSTRAINT fk_video_tags_video
        FOREIGN KEY (yt_video_id)
        REFERENCES videos (yt_video_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,
    CONSTRAINT fk_video_tags_tag
        FOREIGN KEY (tag_id)
        REFERENCES tags (id)
        ON UPDATE CASCADE
        ON DELETE CASCADE
);

CREATE TABLE rankings (
    id BIGSERIAL PRIMARY KEY,
    yt_video_id TEXT NOT NULL,
    run_date DATE NOT NULL,
    score NUMERIC(6, 3) NOT NULL,
    reasons JSONB,
    decision ranking_decision NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW() NOT NULL,
    UNIQUE (yt_video_id, run_date),
    CONSTRAINT fk_rankings_video
        FOREIGN KEY (yt_video_id)
        REFERENCES videos (yt_video_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE
);

CREATE TABLE ingestion_runs (
    id BIGSERIAL PRIMARY KEY,
    source ingestion_source NOT NULL,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ended_at TIMESTAMPTZ,
    status ingestion_status NOT NULL,
    counters JSONB,
    error_summary TEXT
);

CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    email TEXT NOT NULL UNIQUE,
    full_name TEXT,
    password_hash TEXT NOT NULL,
    is_admin BOOLEAN NOT NULL DEFAULT FALSE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    is_guest BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE auth_tokens (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    token_label TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ,
    last_used_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ
);

CREATE INDEX idx_channels_custom_url ON channels (custom_url);
CREATE INDEX idx_videos_channel_published ON videos (yt_channel_id, published_at DESC);
CREATE INDEX idx_recommendations_surface_time ON recommendations (surface, discovered_at DESC);
CREATE INDEX idx_keyword_queries_run_at ON keyword_queries (run_at DESC);
CREATE INDEX idx_keyword_results_query_rank ON keyword_results (keyword_query_id, rank_position);
CREATE INDEX idx_rankings_run_date_decision ON rankings (run_date, decision);
CREATE INDEX idx_ingestion_runs_source_started ON ingestion_runs (source, started_at DESC);
CREATE INDEX idx_auth_tokens_user_id ON auth_tokens (user_id);
CREATE INDEX idx_auth_tokens_hash ON auth_tokens (token_hash);
CREATE INDEX idx_users_is_guest ON users (is_guest);

COMMIT;
