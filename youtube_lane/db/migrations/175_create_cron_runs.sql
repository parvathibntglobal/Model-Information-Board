-- Migration 175: Create cron_runs table for processing-cron observability.
--
-- Background: until now, the article-generation / SRT backfill / transcription
-- crons only emitted JSONL log files. There was no DB-queryable surface for
-- "what cron ran when, how many videos did it process, how many failed and
-- why" -- so admins had to grep log files to answer those questions.
--
-- This table records ONE row per cron tick: start/end timestamps, status,
-- counters (JSONB so each cron can add its own keys), and an optional
-- error_summary. Per-video outcomes (skip/fail reasons) stay in the existing
-- JSONL files under logs/<cron_name>/{YYYY-MM-DD}.jsonl -- this DB layer is
-- summary-only.
--
-- Deliberately kept separate from `ingestion_runs` (which is about video
-- collection, not processing) so /api/v1/jobs/runs is unaffected.

CREATE TABLE IF NOT EXISTS cron_runs (
    id            BIGSERIAL PRIMARY KEY,
    cron_name     TEXT NOT NULL,
    started_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ended_at      TIMESTAMPTZ,
    status        TEXT NOT NULL DEFAULT 'IN_PROGRESS',
    counters      JSONB NOT NULL DEFAULT '{}'::jsonb,
    error_summary TEXT
);

-- cron_name values:    'article_generation' | 'srt_backfill' | 'transcription'
-- status values:       'IN_PROGRESS' | 'SUCCESS' | 'PARTIAL' | 'FAILED'

CREATE INDEX IF NOT EXISTS idx_cron_runs_started_at
    ON cron_runs (started_at DESC);

CREATE INDEX IF NOT EXISTS idx_cron_runs_name_started
    ON cron_runs (cron_name, started_at DESC);
