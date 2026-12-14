-- Migration 131: Add data_window_start/end columns to ai_pis_query_suggestions
-- Tracks which content time window each suggestion was generated from,
-- so the agent doesn't regenerate from the same data range.

BEGIN;

ALTER TABLE ai_pis_query_suggestions
    ADD COLUMN IF NOT EXISTS data_window_start TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS data_window_end   TIMESTAMPTZ;

COMMENT ON COLUMN ai_pis_query_suggestions.data_window_start IS
    'Start of the content/data time window used to generate this suggestion. '
    'Prevents regenerating suggestions from the same data range.';

COMMENT ON COLUMN ai_pis_query_suggestions.data_window_end IS
    'End of the content/data time window. Together with data_window_start, '
    'identifies exactly which period of topics/queries informed this suggestion.';

COMMIT;
