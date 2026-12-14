-- Migration 102: Create keyword_channel_targets junction table
-- Addresses: E4 — links specific keywords to specific channels
-- When a keyword search runs, its linked channels are also fetched for recent videos.

BEGIN;

CREATE TABLE IF NOT EXISTS keyword_channel_targets (
  keyword_id    INTEGER NOT NULL REFERENCES relevance_keywords(id) ON DELETE CASCADE,
  yt_channel_id TEXT    NOT NULL REFERENCES channels(yt_channel_id) ON DELETE CASCADE,
  PRIMARY KEY (keyword_id, yt_channel_id)
);

CREATE INDEX IF NOT EXISTS idx_keyword_channel_targets_channel
  ON keyword_channel_targets (yt_channel_id);

COMMENT ON TABLE keyword_channel_targets IS
  'Links keywords to specific YouTube channels that should always be checked when that keyword runs. '
  'Enables competitor-specific keyword sets (e.g. keyword ''LLM training data'' → channels '
  'Meta AI, Anthropic, Google DeepMind).';

COMMIT;
