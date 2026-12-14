-- Fix tweet_decisions rows that have placeholder "List <id>" names
-- by looking up the actual name from twitter_lists
UPDATE tweet_decisions t
SET list_name = l.name
FROM twitter_lists l
WHERE t.list_name = 'List ' || CAST(l.list_id AS TEXT)
  AND l.name IS NOT NULL
  AND l.name != ''
  AND l.name NOT LIKE 'List %';
