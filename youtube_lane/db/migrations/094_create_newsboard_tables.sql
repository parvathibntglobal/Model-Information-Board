-- Newsboard minimal schema: runs, persona matches, headlines
-- 1) newsboard_runs
-- 2) newsboard_persona_matches
-- 3) newsboard_headlines

-- Ensure UUID generation is available (pgcrypto provides gen_random_uuid())
DO $$
BEGIN
  PERFORM 1 FROM pg_extension WHERE extname = 'pgcrypto';
  IF NOT FOUND THEN
    CREATE EXTENSION IF NOT EXISTS pgcrypto;
  END IF;
END$$;

-- 1) Runs
CREATE TABLE IF NOT EXISTS newsboard_runs (
  id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  feed_identifier   TEXT UNIQUE,
  profile_name      TEXT NOT NULL,
  profile_snapshot  JSONB,
  prompt_version    TEXT,
  model             TEXT,
  status            TEXT NOT NULL DEFAULT 'NOT_STARTED',
  error             TEXT,
  started_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  completed_at      TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_newsboard_runs_profile_name ON newsboard_runs (profile_name);
CREATE INDEX IF NOT EXISTS idx_newsboard_runs_status ON newsboard_runs (status);
CREATE INDEX IF NOT EXISTS idx_newsboard_runs_started_at ON newsboard_runs (started_at DESC);

-- 2) Persona matches
CREATE TABLE IF NOT EXISTS newsboard_persona_matches (
  id             BIGSERIAL PRIMARY KEY,
  run_id         UUID NOT NULL REFERENCES newsboard_runs(id) ON DELETE CASCADE,
  persona_slug   TEXT NOT NULL,
  score          NUMERIC(4,3),
  reasoning      JSONB,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (run_id, persona_slug)
);

CREATE INDEX IF NOT EXISTS idx_newsboard_persona_matches_run_id ON newsboard_persona_matches (run_id);
CREATE INDEX IF NOT EXISTS idx_newsboard_persona_matches_score ON newsboard_persona_matches (score DESC);

-- 3) Headlines (optional selection/ranking artifacts per run)
CREATE TABLE IF NOT EXISTS newsboard_headlines (
  id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id         UUID NOT NULL REFERENCES newsboard_runs(id) ON DELETE CASCADE,
  title          TEXT NOT NULL,
  summary        TEXT,
  source_type    TEXT,
  source_ref     TEXT,
  ranking_score  NUMERIC(6,3),
  reasoning      JSONB,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_newsboard_headlines_run_id ON newsboard_headlines (run_id);
CREATE INDEX IF NOT EXISTS idx_newsboard_headlines_ranking ON newsboard_headlines (ranking_score DESC);

