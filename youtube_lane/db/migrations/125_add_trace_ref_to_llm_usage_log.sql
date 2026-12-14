-- Add trace_ref column to llm_usage_log
-- Points to the per-query JSONL trace file: logs/ai_pis_traces/{query_id}.jsonl
-- Allows the admin dashboard to link usage rows to full prompt/response traces.
ALTER TABLE llm_usage_log ADD COLUMN IF NOT EXISTS trace_ref VARCHAR(255);
