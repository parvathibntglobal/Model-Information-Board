-- Migration 101: Create keyword_sets and keyword_set_members tables
-- Addresses: E5 — enables grouping keywords into named sets (workflow Sets A–L equivalent)
-- Each set has a source_scope so sets can be dispatched to specific collectors.

BEGIN;

CREATE TABLE IF NOT EXISTS keyword_sets (
  id           SERIAL      PRIMARY KEY,
  name         TEXT        NOT NULL UNIQUE,
  description  TEXT,
  source_scope TEXT        NOT NULL DEFAULT 'youtube_search'
                           CHECK (source_scope IN ('all', 'youtube_search', 'home_feed', 'rapidapi', 'internal_db')),
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS keyword_set_members (
  keyword_set_id INTEGER NOT NULL REFERENCES keyword_sets(id) ON DELETE CASCADE,
  keyword_id     INTEGER NOT NULL REFERENCES relevance_keywords(id) ON DELETE CASCADE,
  PRIMARY KEY (keyword_set_id, keyword_id)
);

CREATE INDEX IF NOT EXISTS idx_keyword_set_members_keyword_id
  ON keyword_set_members (keyword_id);

COMMENT ON TABLE keyword_sets IS
  'Named keyword groups (e.g. ''competitor_specific'', ''technical_methods'', ''data_partnerships''). '
  'Enables dispatching different keyword sets to different collectors or agents.';

COMMENT ON TABLE keyword_set_members IS
  'Junction table mapping keywords to sets. A keyword may belong to multiple sets.';

COMMIT;
