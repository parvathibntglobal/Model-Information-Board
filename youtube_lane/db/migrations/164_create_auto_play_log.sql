BEGIN;

CREATE TABLE IF NOT EXISTS auto_play_log (
    id              BIGSERIAL       PRIMARY KEY,
    yt_video_id     TEXT            NOT NULL,
    title           TEXT,
    duration_sec    INTEGER,
    started_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    watched_seconds INTEGER,
    watch_pct       NUMERIC(5,2),
    playback_verified BOOLEAN       DEFAULT FALSE,
    blocked         BOOLEAN         DEFAULT FALSE,
    error           TEXT,
    navigation_method TEXT          DEFAULT 'direct',
    created_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_auto_play_log_video
    ON auto_play_log (yt_video_id);
CREATE INDEX IF NOT EXISTS idx_auto_play_log_started
    ON auto_play_log (started_at DESC);

COMMIT;
