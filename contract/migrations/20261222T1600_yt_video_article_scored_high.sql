-- WHETHER THE LANE SCORED A VIDEO HIGHLY, ON THE BOARD'S COPY OF A LANE ARTICLE
-- (PROPOSED 2026-12-22, anooj, feat/home-high-score; for Parvathi's review).
--
-- `scored_high` is the answer to one question asked on the lane's machine: is
-- the video's lane importance score at least
-- contract/video_articles.yaml `home_first.scored_high.min_importance`? TRUE or
-- FALSE, and NULL when the lane has no score for the video (rule 6: unknown,
-- never low). The score itself is never copied to the board (rule 3).
--
-- Read by judge/video_articles.py (the cards) and the home page's video section,
-- which shows videos scored highly after podcasts and interviews and before the
-- rest. Written only by scripts/sync_yt_video_articles.py; the first sync after
-- this fills it on every row the lane still offers (they count as `updated`).
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR adding it, immediately
-- after the merge and BEFORE the deploy branch is pushed (the board's card query
-- reads this column), announced the same day (CLAUDE.md, Conventions). Run twice,
-- it changes nothing. No transaction control here: the runner owns it.

ALTER TABLE yt_video_article ADD COLUMN IF NOT EXISTS scored_high boolean;
