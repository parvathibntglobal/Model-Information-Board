CREATE TABLE IF NOT EXISTS x_pipeline_log_entries (
    id          BIGSERIAL       PRIMARY KEY,
    run_id      INTEGER         NOT NULL REFERENCES x_pipeline_runs(id) ON DELETE CASCADE,
    step        TEXT            NOT NULL,
    status      TEXT            NOT NULL DEFAULT 'STARTED',
    message     TEXT,
    detail      JSONB,
    created_at  TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_xple_run_id ON x_pipeline_log_entries (run_id, id);
