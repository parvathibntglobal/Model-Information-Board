-- Migration 141: Widen topics.source_id from VARCHAR to TEXT
-- Reddit permalinks exceed the original VARCHAR(11) / VARCHAR(25) limit.
-- source_id now stores YouTube video IDs, tweet IDs, and Reddit permalinks.

ALTER TABLE topics ALTER COLUMN source_id TYPE TEXT;
