-- A DELETED FILTERED-OUT POST, WITHOUT ITS TEXT (#720 review, Parvathi,
-- 2026-12-07; feat/iai-keep-only-kept). When `retention.delete_dropped` deletes a
-- dropped row from iai_item, collect/industry_ai/store.py `delete_dropped` keeps
-- one row here in the same statement: the post's id, platform, link, the queries
-- that found it, when it was posted, the stage and reason it was dropped for, the
-- agent, the rules version and a sha256 of its text. Never the text itself.
--
-- WHY: deleting the row was the only copy (`discovery_ref` is never set), so a
-- filter's population could no longer be counted after it (rules 4, 7, 8). AI
-- Watch's per-source yield counts these with the stored rows.
--
-- One row per post: a post found again and deleted again updates its row
-- (`last_deleted_at`, `times_deleted`).
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR that carries it
-- (#720), immediately after the merge and before any Industry AI run, announced
-- the same day (CLAUDE.md, Conventions). A run checks for the table before any
-- request (store.missing_columns) and refuses without it.
-- No transaction control here: the runner owns the transaction.

CREATE TABLE IF NOT EXISTS iai_dropped (
  id               text PRIMARY KEY,
  platform         text NOT NULL,
  url              text NOT NULL,
  query_keys       text[] NOT NULL DEFAULT '{}',
  created_at       timestamptz,
  drop_stage       text NOT NULL,
  drop_reason      text,
  arm              text NOT NULL,
  pipeline_version text NOT NULL,
  text_sha256      text,
  first_deleted_at timestamptz NOT NULL,
  last_deleted_at  timestamptz NOT NULL,
  times_deleted    integer NOT NULL DEFAULT 1
);
