-- 031_switch_collections_category_to_text.sql: Switch collections.category to TEXT for personas-driven categories
-- Requires prior existence of table 'collections' with category of type 'collection_category'

BEGIN;

-- Change column type from enum to TEXT; existing values are preserved via ::text cast
ALTER TABLE collections
    ALTER COLUMN category TYPE TEXT USING category::text;

-- Optional cleanup: drop the enum type if no longer referenced anywhere
-- (kept commented to avoid breaking environments still referencing it)
-- DROP TYPE IF EXISTS collection_category;

COMMIT;