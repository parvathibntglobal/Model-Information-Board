-- Migration 133: Add pre-generated output columns to ai_pis_query_suggestions
-- Suggestions now carry a pre-generated text output (like a mini newsletter)
-- so users can view content immediately on click, before entering chat.
-- Generation runs in the background so it doesn't block the main process.

BEGIN;

ALTER TABLE ai_pis_query_suggestions
    ADD COLUMN IF NOT EXISTS output_text      TEXT,
    ADD COLUMN IF NOT EXISTS output_status    TEXT NOT NULL DEFAULT 'pending'
        CHECK (output_status IN ('pending', 'generating', 'completed', 'failed')),
    ADD COLUMN IF NOT EXISTS output_error     TEXT,
    ADD COLUMN IF NOT EXISTS output_generated_at TIMESTAMPTZ;

COMMENT ON COLUMN ai_pis_query_suggestions.output_text IS
    'Pre-generated text content (markdown) for this suggestion. '
    'Displayed when user clicks the card — like a mini newsletter/briefing.';

COMMENT ON COLUMN ai_pis_query_suggestions.output_status IS
    'Generation status: pending → generating → completed/failed. '
    'Background task fills this after the suggestion row is created.';

COMMENT ON COLUMN ai_pis_query_suggestions.output_error IS
    'Error message if output generation failed.';

COMMENT ON COLUMN ai_pis_query_suggestions.output_generated_at IS
    'Timestamp when output_text was successfully generated.';

COMMIT;
