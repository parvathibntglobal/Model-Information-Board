-- Migration 180: an equal-chance sample of SKIPPED videos goes on to captions
-- and an article.
--
-- LANE RULE (youtube_lane, anooj 2026-12-14, #748 review point 2). Not in the
-- team's repo; numbered after 179. Selection decides which videos get captions
-- and an article: a SKIPPED video never does, so selection is a GATE, and its
-- error rate has not been measured (the board's CLAUDE.md rule 8). This sample
-- is what makes a wrong skip visible: each SKIPPED video gets exactly one draw,
-- a share of them (config/selection_audit.yaml, skipped_sample_rate) are drawn,
-- and a drawn video is processed like a SELECTED one, so a person reading its
-- article and marking its verdict sees whether the skip was right.
--
-- One row per SKIPPED video that has had its draw, drawn or not, so the
-- denominator stays with the sample: `drawn` over all rows of one `draw_id` is
-- the rate actually applied to that batch.
-- src/agents/skip_audit.py writes it; src/jobs/srt_backfill_cron.py draws
-- before it picks caption candidates, and reads it.

CREATE TABLE IF NOT EXISTS skip_audit_draw (
    yt_video_id   TEXT        PRIMARY KEY REFERENCES videos (yt_video_id) ON DELETE CASCADE,
    draw_id       TEXT        NOT NULL,          -- one per batch drawn together
    drawn         BOOLEAN     NOT NULL,          -- true: processed like SELECTED
    rate          NUMERIC(5,4) NOT NULL CHECK (rate > 0 AND rate <= 1),
    batch_size    INTEGER     NOT NULL CHECK (batch_size >= 1),
    seed          BIGINT      NOT NULL,          -- re-draws the same batch exactly
    status_at_draw TEXT       NOT NULL,          -- videos.status when drawn
    skip_reason   TEXT,                          -- videos.skip_reason when drawn
    drawn_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS skip_audit_draw_drawn_idx
    ON skip_audit_draw (yt_video_id) WHERE drawn;
