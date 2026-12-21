-- THE VIDEO'S FORMAT ON THE BOARD'S COPY OF A LANE ARTICLE (PROPOSED 2026-12-17,
-- anooj, feat/home-podcasts-first; for Parvathi's review).
--
-- `video_format` is the lane's selection answer for the video: podcast,
-- interview, educational or other (youtube_lane/src/agents/lane_rules.py, lane
-- rule 4, stored in the lane's videos.importance_breakdown->>'format'). It is a
-- model's reading of the video, never a title match. NULL when the selection
-- gave no format or one outside the four (rule 6): unknown, never "other".
--
-- Read by judge/video_articles.py (the cards) and the home page's video section,
-- which shows podcasts and interviews first under the rule in
-- contract/video_articles.yaml (`home_first`). Written only by
-- scripts/sync_yt_video_articles.py; the first sync after this fills it on every
-- row the lane still offers (they count as `updated`).
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR adding it, immediately
-- after the merge and BEFORE the deploy branch is pushed (the board's card query
-- reads this column), announced the same day (CLAUDE.md, Conventions). Run twice,
-- it changes nothing. No transaction control here: the runner owns it.

ALTER TABLE yt_video_article ADD COLUMN IF NOT EXISTS video_format text;

DO $$
BEGIN
    -- Scoped to THIS table (conrelid): a constraint name is not unique across
    -- schemas, so a bare conname test finds another schema's copy and skips.
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                    WHERE conname = 'yt_video_article_format_ck'
                      AND conrelid = 'yt_video_article'::regclass) THEN
        ALTER TABLE yt_video_article ADD CONSTRAINT yt_video_article_format_ck
            CHECK (video_format IS NULL
                   OR video_format IN ('podcast', 'interview', 'educational', 'other'));
    END IF;
END $$;
