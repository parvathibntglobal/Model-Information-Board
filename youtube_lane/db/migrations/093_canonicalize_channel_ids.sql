-- Canonicalize channel IDs to UC… format, stage mappings, and add audit infra
-- Idempotent migration: safe to re-run

BEGIN;

-- 1) Staging table to hold mappings from @/legacy ids to canonical UC ids
CREATE TABLE IF NOT EXISTS channel_id_map (
    source_id     TEXT PRIMARY KEY,
    target_uc_id  TEXT NOT NULL,
    resolved_by   TEXT,
    confidence    NUMERIC,
    note          TEXT,
    resolved_at   TIMESTAMPTZ DEFAULT NOW()
);

-- 2) Ensure handle column exists
ALTER TABLE channels ADD COLUMN IF NOT EXISTS handle TEXT;

-- 3) Helper to normalize a handle to a single leading '@'
CREATE OR REPLACE FUNCTION canonical_handle(h TEXT)
RETURNS TEXT
LANGUAGE SQL
IMMUTABLE
AS $$
    SELECT CASE
        WHEN h IS NULL OR btrim(h) = '' THEN NULL
        ELSE '@' || ltrim(btrim(h), '@')
    END
$$;

-- 4) Normalize existing handles to single-leading-@ form
UPDATE channels
SET handle = canonical_handle(handle),
    updated_at = NOW()
WHERE handle IS NOT NULL
  AND handle <> canonical_handle(handle);

-- 5) Deduplicate case-insensitive handle collisions by nullifying losers
--    Keep one row per LOWER(handle) preferring UC… ids and latest updated_at
CREATE TABLE IF NOT EXISTS channel_handle_conflicts (
    handle_lower        TEXT NOT NULL,
    original_handle     TEXT,
    yt_channel_id       TEXT NOT NULL,
    keeper_channel_id   TEXT NOT NULL,
    resolved_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_channel_handle_conflicts_uniq
    ON channel_handle_conflicts(handle_lower, yt_channel_id);

-- Record conflicts (losers) for audit (idempotent via UNIQUE index)
WITH ranked AS (
    SELECT id,
           yt_channel_id,
           handle,
           LOWER(handle) AS hl,
           ROW_NUMBER() OVER (
               PARTITION BY LOWER(handle)
               ORDER BY (yt_channel_id ~ '^[Uu][Cc]') DESC,
                        updated_at DESC NULLS LAST
           ) AS rn
    FROM channels
    WHERE handle IS NOT NULL AND btrim(handle) <> ''
), losers AS (
    SELECT * FROM ranked WHERE rn > 1
), keepers AS (
    SELECT hl, id AS keeper_id FROM ranked WHERE rn = 1
)
INSERT INTO channel_handle_conflicts (handle_lower, original_handle, yt_channel_id, keeper_channel_id)
SELECT l.hl,
       c.handle,
       c.yt_channel_id,
        (SELECT kc.yt_channel_id FROM channels kc WHERE kc.id = k.keeper_id)
FROM losers l
JOIN channels c ON c.id = l.id
JOIN keepers k ON k.hl = l.hl
ON CONFLICT DO NOTHING;

-- Nullify duplicate handles on loser rows to allow unique index creation
WITH ranked AS (
    SELECT id,
           yt_channel_id,
           handle,
           LOWER(handle) AS hl,
           ROW_NUMBER() OVER (
               PARTITION BY LOWER(handle)
               ORDER BY (yt_channel_id ~ '^[Uu][Cc]') DESC,
                        updated_at DESC NULLS LAST
           ) AS rn
    FROM channels
    WHERE handle IS NOT NULL AND btrim(handle) <> ''
)
UPDATE channels c
SET handle = NULL,
    updated_at = NOW()
FROM ranked r
WHERE c.id = r.id
  AND r.rn > 1;

-- 6) Unique index on normalized handle to prevent future duplicates
CREATE UNIQUE INDEX IF NOT EXISTS idx_channels_lower_handle
    ON channels (LOWER(handle))
    WHERE handle IS NOT NULL;

-- Optional: index to speed case-insensitive custom_url matching
CREATE INDEX IF NOT EXISTS idx_channels_lower_custom_url
    ON channels (LOWER(custom_url))
    WHERE custom_url IS NOT NULL AND custom_url <> '';

-- 7) Audit tables to track merges and per-table dependency updates
CREATE TABLE IF NOT EXISTS merge_audit (
    id            BIGSERIAL PRIMARY KEY,
    source_id     TEXT NOT NULL,
    target_uc_id  TEXT NOT NULL,
    started_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at   TIMESTAMPTZ,
    status        TEXT,
    message       TEXT
);

CREATE TABLE IF NOT EXISTS merge_audit_dependencies (
    id               BIGSERIAL PRIMARY KEY,
    merge_id         BIGINT NOT NULL REFERENCES merge_audit(id) ON DELETE CASCADE,
    table_name       TEXT NOT NULL,
    column_name      TEXT NOT NULL,
    moved_rows       BIGINT,
    pre_source_rows  BIGINT,
    post_source_rows BIGINT,
    post_target_rows BIGINT
);

-- 8) Views for auditing duplicates and orphan handle rows
CREATE OR REPLACE VIEW v_channel_duplicates AS
WITH base AS (
    SELECT
        c.*,
        LOWER(COALESCE(NULLIF(c.custom_url, ''), NULLIF(c.handle, ''), c.yt_channel_id)) AS dedupe_key
    FROM channels c
), groups AS (
    SELECT dedupe_key
    FROM base
    GROUP BY dedupe_key
    HAVING COUNT(*) > 1
)
SELECT b.*
FROM base b
JOIN groups g ON g.dedupe_key = b.dedupe_key
ORDER BY g.dedupe_key, (b.yt_channel_id ~ '^[Uu][Cc]') DESC, b.updated_at DESC NULLS LAST;

CREATE OR REPLACE VIEW v_orphan_handle_channels AS
SELECT c.*
FROM channels c
LEFT JOIN channels uc
  ON (
      (uc.handle IS NOT NULL AND c.handle IS NOT NULL AND LOWER(uc.handle) = LOWER(c.handle))
      OR (uc.custom_url IS NOT NULL AND c.custom_url IS NOT NULL AND LOWER(uc.custom_url) = LOWER(c.custom_url))
     )
 AND uc.yt_channel_id ~ '^[Uu][Cc]'
WHERE c.yt_channel_id LIKE '@%'
  AND uc.id IS NULL
ORDER BY c.updated_at DESC NULLS LAST;

COMMIT;

