-- Migration 100: Create candidate_keywords holding table
-- Addresses: D4 — staging area for NER-mined, topic-mined, and LLM-expanded keyword candidates
-- Candidates are reviewed by a human before being promoted to relevance_keywords.

BEGIN;

CREATE TABLE IF NOT EXISTS candidate_keywords (
  id           SERIAL      PRIMARY KEY,
  keyword      TEXT        NOT NULL,
  source       TEXT        NOT NULL
                           CHECK (source IN ('ner_entities', 'topic_titles', 'llm_expansion', 'manual')),
  frequency    INTEGER,
  reviewed     BOOLEAN     NOT NULL DEFAULT FALSE,
  accepted     BOOLEAN,
  notes        TEXT,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_candidate_keywords_keyword_unique
  ON candidate_keywords (LOWER(keyword));

CREATE INDEX IF NOT EXISTS idx_candidate_keywords_reviewed
  ON candidate_keywords (reviewed)
  WHERE reviewed = FALSE;

CREATE INDEX IF NOT EXISTS idx_candidate_keywords_source
  ON candidate_keywords (source);

COMMENT ON TABLE candidate_keywords IS
  'Staging table for keyword candidates discovered automatically (NER entities, topic titles, '
  'LLM expansion). Candidates must be reviewed and accepted before being added to relevance_keywords.';

COMMENT ON COLUMN candidate_keywords.source IS
  'How this candidate was discovered: ner_entities | topic_titles | llm_expansion | manual';

COMMENT ON COLUMN candidate_keywords.frequency IS
  'How many times this term appeared in the source data during the mining run';

COMMENT ON COLUMN candidate_keywords.reviewed IS
  'TRUE once a human has made an accept/reject decision';

COMMENT ON COLUMN candidate_keywords.accepted IS
  'TRUE if accepted into relevance_keywords, FALSE if rejected, NULL if not yet reviewed';

COMMIT;
