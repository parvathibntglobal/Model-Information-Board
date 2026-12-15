-- Migration 136: Create feed_categories and topic_categories tables
-- Provides domain-level categorisation for topics (Finance, AI Research, etc.)
-- Topics can belong to multiple categories via the junction table.

CREATE TABLE IF NOT EXISTS feed_categories (
    id          SERIAL PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    slug        TEXT NOT NULL UNIQUE,
    icon        TEXT,
    sort_order  INT DEFAULT 0,
    active      BOOLEAN DEFAULT TRUE,
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

COMMENT ON TABLE feed_categories IS 'Master list of domain categories used in the user-app feeds page';

-- Seed initial categories
INSERT INTO feed_categories (name, slug, icon, sort_order) VALUES
    ('Finance',      'finance',      NULL, 1),
    ('Marketing',    'marketing',    NULL, 2),
    ('Robotics',     'robotics',     NULL, 3),
    ('AI Research',  'ai-research',  NULL, 4),
    ('Software',     'software',     NULL, 5),
    ('Healthcare',   'healthcare',   NULL, 6),
    ('Startups',     'startups',     NULL, 7)
ON CONFLICT (slug) DO NOTHING;

CREATE TABLE IF NOT EXISTS topic_categories (
    topic_id    BIGINT NOT NULL REFERENCES topics(topic_id) ON DELETE CASCADE,
    category_id INT    NOT NULL REFERENCES feed_categories(id) ON DELETE CASCADE,
    confidence  REAL   DEFAULT 1.0,
    created_at  TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (topic_id, category_id)
);

COMMENT ON TABLE topic_categories IS 'Many-to-many: topics can belong to multiple feed categories';

CREATE INDEX IF NOT EXISTS idx_topic_categories_category ON topic_categories (category_id);
CREATE INDEX IF NOT EXISTS idx_topic_categories_topic    ON topic_categories (topic_id);
