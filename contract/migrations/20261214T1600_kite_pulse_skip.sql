-- A KITE PULSE SLOT SKIPPED, ON THE RECORD (#752, Parvathi's review point 4, 2026-12-14).
--
-- contract/kite_pulse_mix.yaml asks for 1-2 Kite Pulse pieces in every 5 a section
-- stores. When the last 4 hold none, the next piece must be one, or it is refused. On a
-- week whose sources carry no real problem Kite Pulse solves, that pressure would push
-- a writer to stretch a problem to fit the product, and code cannot check that fit. So
-- the writer may SKIP the slot instead, and say why: one row here. The window counts a
-- skip like a Kite Pulse piece toward its minimum and never toward its maximum
-- (judge/kite_pulse_mix.py, recent and window_problem). A skip is refused unless the
-- next piece must be a Kite Pulse piece (scripts/kite_pulse_skip.py).
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges #752, immediately after the merge,
-- announced the same day (CLAUDE.md, Conventions). Until it is applied, every ingest
-- that checks the mix stops with "relation kite_pulse_skip does not exist" - pull,
-- then migrate, then ingest.
-- Run twice, it changes nothing. No transaction control here: the runner owns it.

CREATE TABLE IF NOT EXISTS kite_pulse_skip (
  id         bigserial PRIMARY KEY,
  -- The content section, as contract/kite_pulse_mix.yaml `sections` names it.
  section    text NOT NULL,
  -- When the skip was recorded; it takes its place in the section's sequence here.
  at         timestamptz NOT NULL DEFAULT clock_timestamp(),
  -- Why no real problem from the sources fitted. Never empty.
  reason     text NOT NULL,
  -- Who skipped (the writer or the person running it).
  skipped_by text NOT NULL,
  CONSTRAINT kite_pulse_skip_section_ck
    CHECK (section IN ('blogs', 'industry_blogs', 'news_reports')),
  CONSTRAINT kite_pulse_skip_reason_ck CHECK (length(btrim(reason)) > 0),
  CONSTRAINT kite_pulse_skip_skipped_by_ck CHECK (length(btrim(skipped_by)) > 0)
);

CREATE INDEX IF NOT EXISTS kite_pulse_skip_section_at_idx ON kite_pulse_skip (section, at);
