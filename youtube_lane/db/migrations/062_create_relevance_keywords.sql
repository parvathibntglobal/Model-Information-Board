-- 062_create_relevance_keywords.sql
-- Create a structured relevance keyword library for AI-related video scoring and filtering.

-- Table: relevance_keywords
-- Fields:
--   id             - surrogate primary key
--   keyword        - the keyword/phrase
--   category       - domain category (default 'AI')
--   priority_type  - one of ('primary', 'secondary', 'contextual', 'negative')
--   weight         - numeric weight (positive for relevance, negative for penalty)
--   created_at     - audit timestamp

CREATE TABLE IF NOT EXISTS relevance_keywords (
  id SERIAL PRIMARY KEY,
  keyword TEXT NOT NULL,
  category TEXT NOT NULL DEFAULT 'AI',
  priority_type TEXT NOT NULL CHECK (priority_type IN ('primary', 'secondary', 'contextual', 'negative')),
  weight NUMERIC NOT NULL DEFAULT 1.0,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Unique constraint (case-insensitive) on keyword
CREATE UNIQUE INDEX IF NOT EXISTS idx_relevance_keywords_keyword_unique
  ON relevance_keywords (LOWER(keyword));

-- Helpful indexes for filtering
CREATE INDEX IF NOT EXISTS idx_relevance_keywords_category
  ON relevance_keywords (category);

CREATE INDEX IF NOT EXISTS idx_relevance_keywords_priority_type
  ON relevance_keywords (priority_type);
 
