-- Migration 098: Enhance relevance_keywords with source routing, lifecycle, and yield metrics
-- Addresses: A1 (source_scope), A2 (is_active), A3 (last_triggered_at), A4 (notes),
--            A8 (aliases), A9 (language), A10 (yield counters)

BEGIN;

ALTER TABLE relevance_keywords
  ADD COLUMN IF NOT EXISTS source_scope TEXT NOT NULL DEFAULT 'all'
    CHECK (source_scope IN ('all', 'youtube_search', 'home_feed', 'rapidapi', 'internal_db')),
  ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE,
  ADD COLUMN IF NOT EXISTS last_triggered_at TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS notes TEXT,
  ADD COLUMN IF NOT EXISTS aliases JSONB NOT NULL DEFAULT '[]',
  ADD COLUMN IF NOT EXISTS language CHAR(5) NOT NULL DEFAULT 'en',
  ADD COLUMN IF NOT EXISTS total_videos_found INTEGER NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS total_selected INTEGER NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS total_skipped INTEGER NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS idx_relevance_keywords_is_active
  ON relevance_keywords (is_active);

CREATE INDEX IF NOT EXISTS idx_relevance_keywords_source_scope
  ON relevance_keywords (source_scope);

CREATE INDEX IF NOT EXISTS idx_relevance_keywords_language
  ON relevance_keywords (language);

CREATE INDEX IF NOT EXISTS idx_relevance_keywords_last_triggered_at
  ON relevance_keywords (last_triggered_at DESC NULLS LAST);

COMMENT ON COLUMN relevance_keywords.source_scope IS
  'Which collector(s) should use this keyword: all | youtube_search | home_feed | rapidapi | internal_db';

COMMENT ON COLUMN relevance_keywords.is_active IS
  'Set FALSE to pause a keyword without deleting it';

COMMENT ON COLUMN relevance_keywords.last_triggered_at IS
  'Timestamp of the most recent search run for this keyword. Used for cooldown enforcement.';

COMMENT ON COLUMN relevance_keywords.notes IS
  'Human-readable explanation of why this keyword exists or what it targets';

COMMENT ON COLUMN relevance_keywords.aliases IS
  'JSONB array of variant phrasings expanded as OR terms in the search query, e.g. ["LLMs", "large language models"]';

COMMENT ON COLUMN relevance_keywords.language IS
  'Target language code for this keyword, e.g. ''en'', ''de''. Default ''en''.';

COMMENT ON COLUMN relevance_keywords.total_videos_found IS
  'Cumulative count of videos discovered by this keyword across all runs';

COMMENT ON COLUMN relevance_keywords.total_selected IS
  'Cumulative count of videos SELECTED from this keyword';

COMMENT ON COLUMN relevance_keywords.total_skipped IS
  'Cumulative count of videos SKIPPED from this keyword';

COMMIT;
