-- Migration 143: Create system_topics table
-- System-defined topic categories for classifying videos

CREATE TABLE IF NOT EXISTS system_topics (
    id              SERIAL PRIMARY KEY,
    name            TEXT NOT NULL UNIQUE,
    slug            TEXT NOT NULL UNIQUE,
    description     TEXT,
    icon            TEXT,
    sort_order      INT DEFAULT 0,
    active          BOOLEAN DEFAULT TRUE,
    time_sensitive  BOOLEAN DEFAULT FALSE,
    freshness_days  INT DEFAULT 90,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_system_topics_active_sort
    ON system_topics (sort_order) WHERE active = TRUE;

COMMENT ON TABLE system_topics IS 'System-defined topic categories used to classify videos. time_sensitive topics hide videos older than freshness_days.';

-- Seed initial system topics
INSERT INTO system_topics (name, slug, sort_order, time_sensitive, freshness_days) VALUES
    ('Latest Breakthrough',              'latest-breakthrough',              1, TRUE,  90),
    ('Philosophical Discussion',         'philosophical-discussion',         2, FALSE, 90),
    ('Ideas, Opportunities & Money-Making', 'ideas-opportunities-money-making', 3, FALSE, 90),
    ('Ethical & Regulatory',             'ethical-regulatory',               4, FALSE, 90),
    ('Funding & Investment Patterns',    'funding-investment-patterns',      5, TRUE,  120),
    ('Contrarian & Skeptical Views',     'contrarian-skeptical-views',       6, FALSE, 90),
    ('Industry Analysis',               'industry-analysis',                7, FALSE, 90),
    ('How-To & Tutorials',              'how-to-tutorials',                 8, FALSE, 90)
ON CONFLICT DO NOTHING;
