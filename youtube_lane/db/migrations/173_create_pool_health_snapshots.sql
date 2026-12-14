-- Migration 173: pool_health_snapshots — periodic samples of psycopg pool,
-- PgBouncer admin counts, and pg_stat_activity rollups. Written by the
-- in-process sampler in src/db_pool.py and read by the watchdog cron
-- (src/jobs/pool_health_watchdog_cron.py) plus /api/v1/admin/pool/health.

CREATE TABLE IF NOT EXISTS pool_health_snapshots (
    snapshot_id           BIGSERIAL PRIMARY KEY,
    recorded_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    pool_name             TEXT NOT NULL,                  -- 'api' | 'bg'
    -- psycopg ConnectionPool.get_stats()
    pool_size             INT,
    pool_max              INT,
    pool_available        INT,
    requests_waiting      INT,
    requests_num          BIGINT,
    requests_errors       BIGINT,
    usage_ms              BIGINT,
    requests_wait_ms      BIGINT,
    connections_errors    BIGINT,
    -- PgBouncer admin SHOW POOLS (per-database row for our app)
    pgb_active            INT,
    pgb_waiting           INT,
    pgb_idle              INT,
    pgb_used              INT,
    -- pg_stat_activity rollup, scoped to our application_name
    pg_total              INT,
    pg_active             INT,
    pg_idle               INT,
    pg_idle_in_tx         INT,
    pg_max_age_sec        INT,                            -- oldest live connection
    pg_max_idle_in_tx_sec INT                             -- longest currently-open idle-in-tx
);

CREATE INDEX IF NOT EXISTS idx_pool_snapshots_recorded
    ON pool_health_snapshots (recorded_at DESC);

CREATE INDEX IF NOT EXISTS idx_pool_snapshots_pool_recorded
    ON pool_health_snapshots (pool_name, recorded_at DESC);
