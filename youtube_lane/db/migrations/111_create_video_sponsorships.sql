-- Migration 111: Create video_sponsorships table
-- Addresses: T2-8 — store confirmed/detected sponsorship data per video
-- Audit §8: sponsorship detection is used to add a bias signal to topic selection.

BEGIN;

CREATE TABLE IF NOT EXISTS video_sponsorships (
  id              SERIAL      PRIMARY KEY,
  yt_video_id     TEXT        NOT NULL,
  detection_method TEXT       NOT NULL CHECK (detection_method IN (
                                'transcript_pattern',   -- regex/pattern match in transcript
                                'metadata_flag',        -- YouTube paid-promotion disclosure label
                                'llm_detected',         -- LLM classification
                                'manual'                -- human-added
                              )),
  sponsor_name    TEXT,                                 -- extracted sponsor name if identifiable
  segment_index   INTEGER,                             -- first segment index where sponsorship was detected
  confidence      NUMERIC(3,2) CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1)),
  raw_match       TEXT,                                 -- snippet of text that triggered the detection
  created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT fk_video_sponsorships_video
    FOREIGN KEY (yt_video_id) REFERENCES videos(yt_video_id) ON DELETE CASCADE,
  -- one row per video per detection method; LLM may refine or confirm transcript_pattern
  CONSTRAINT uq_video_sponsorships_video_method
    UNIQUE (yt_video_id, detection_method)
);

CREATE INDEX IF NOT EXISTS idx_video_sponsorships_video
  ON video_sponsorships (yt_video_id);

CREATE INDEX IF NOT EXISTS idx_video_sponsorships_method
  ON video_sponsorships (detection_method);

COMMENT ON TABLE video_sponsorships IS
  'Records sponsorship / paid-promotion signals detected for each video. '
  'Multiple rows per video are allowed (one per detection_method). '
  'Used by channel-type-aware selection (T4-10) and content quality filters (T3-8, T3-9).';

COMMIT;
