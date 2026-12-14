-- Migration 096: Create ai_pis_user_profiles table (Module 9.1 — User Understanding Module)
-- Stores the AI Personal Intelligence System profile for each user.
-- Loaded as a snapshot on every query submission (Module 9.9).

BEGIN;

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

CREATE TABLE IF NOT EXISTS ai_pis_user_profiles (
    user_id          UUID        PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    role             TEXT,
    industry         TEXT,
    goals            JSONB       NOT NULL DEFAULT '[]',
    known_competitors JSONB      NOT NULL DEFAULT '[]',
    interests        JSONB       NOT NULL DEFAULT '[]',
    tracked_entities JSONB       NOT NULL DEFAULT '[]',
    progress_graph   JSONB       NOT NULL DEFAULT '{}',
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE ai_pis_user_profiles IS
    'AI PIS Module 9.1 — stores per-user intelligence profile: role, industry, goals, '
    'tracked competitors and entities, and a progress graph of topics researched.';

COMMENT ON COLUMN ai_pis_user_profiles.goals IS
    'List of user goal strings, e.g. ["build competitive AI model", "understand data moats"]';

COMMENT ON COLUMN ai_pis_user_profiles.known_competitors IS
    'List of company names the user tracks, e.g. ["OpenAI", "Anthropic"]';

COMMENT ON COLUMN ai_pis_user_profiles.interests IS
    'Inferred and explicit interest tags, e.g. ["LLM training", "data pipelines"]';

COMMENT ON COLUMN ai_pis_user_profiles.tracked_entities IS
    'Datasets, tools, methods, or people to monitor, e.g. ["Common Crawl", "Scale AI"]';

COMMENT ON COLUMN ai_pis_user_profiles.progress_graph IS
    'Map of topic → coverage status, e.g. {"competitive_intelligence": "researched"}';

COMMIT;
