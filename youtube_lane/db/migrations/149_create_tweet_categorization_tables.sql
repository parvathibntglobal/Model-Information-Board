-- Migration 149: Create tweet categorization tables
-- Adds category definitions + tweet-to-category mappings for the tweet categorization agent.

-- ============================================================
-- Category definitions (editable via admin)
-- ============================================================

CREATE TABLE IF NOT EXISTS tweet_category_definitions (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    description TEXT,
    active BOOLEAN DEFAULT TRUE,
    sort_order INT DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ============================================================
-- Tweet-to-category mappings
-- ============================================================

CREATE TABLE IF NOT EXISTS tweet_categories (
    id SERIAL PRIMARY KEY,
    tweet_id TEXT NOT NULL,
    category_id INT NOT NULL REFERENCES tweet_category_definitions(id),
    is_primary BOOLEAN DEFAULT FALSE,
    confidence FLOAT,
    classified_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT unique_tweet_category UNIQUE (tweet_id, category_id)
);

CREATE INDEX IF NOT EXISTS idx_tweet_categories_tweet_id ON tweet_categories(tweet_id);
CREATE INDEX IF NOT EXISTS idx_tweet_categories_category_id ON tweet_categories(category_id);
CREATE INDEX IF NOT EXISTS idx_tweet_categories_primary ON tweet_categories(tweet_id, is_primary) WHERE is_primary = TRUE;

-- ============================================================
-- Seed initial 17 categories
-- ============================================================

INSERT INTO tweet_category_definitions (name, sort_order) VALUES
    ('Foundation Models and Applied Research', 1),
    ('Silicon War: Hardware and Infrastructure', 2),
    ('Venture Capital and Startup Movements', 3),
    ('Enterprise Integration and Big Tech Pivot', 4),
    ('Robotics, Automation and Physical AI', 5),
    ('Global Policy and Ethical Frameworks', 6),
    ('Open Source Progress and Developer Tools', 7),
    ('Consumer Devices and Next Gen Interfaces', 8),
    ('BioPharma and Health Intelligence', 9),
    ('Fintech, Quantum Finance and Digital Trust', 10),
    ('Sustainable Tech and Green Infrastructure', 11),
    ('Synthetic Media and the New Entertainment Stack', 12),
    ('Industrial AI and Smart Manufacturing', 13),
    ('Cybersecurity and Preemptive Defense', 14),
    ('Retail, E-commerce and Hyper-personalization', 15),
    ('AgTech and Autonomous Farming', 16),
    ('AI Ethics and Regulatory Frameworks', 17)
ON CONFLICT (name) DO NOTHING;
