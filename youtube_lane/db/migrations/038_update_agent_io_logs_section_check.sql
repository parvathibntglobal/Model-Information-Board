-- Migration 038: Drop agent_io_logs section check constraint
-- The section column is free-text; a CHECK constraint breaks every time a new
-- agent section is added.  Just drop it and rely on application-level validation.

BEGIN;

ALTER TABLE agent_io_logs
DROP CONSTRAINT IF EXISTS agent_io_logs_section_check;

COMMIT;
