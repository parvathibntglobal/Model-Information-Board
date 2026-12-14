-- Migration 129: No-op — constraint already dropped in 038.

BEGIN;

ALTER TABLE agent_io_logs
DROP CONSTRAINT IF EXISTS agent_io_logs_section_check;

COMMIT;
