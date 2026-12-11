-- Migration 178: re-derive stored engagement tags after the trend fix (177).
--
-- PORT FIX (youtube_lane, team defect #20). Not in the team's repo.
--
-- Background: every tag that 064's function derived from a trend is wrong. A
-- rewrite of an unchanged count gave 'declining', and a real change was divided
-- by the 0.01-hour floor (see 177). Migration 177 keeps an existing tag when
-- nothing new is measured, so these wrong tags would otherwise stay until the
-- video's count next changes. A stored tag does not record whether it came
-- from a trend or from views per hour, so all of them are re-derived.
--
-- Same method as 064's backfill (section 4): views per hour since publishing,
-- same thresholds. One difference: a row without view_count or published_at
-- cannot have a views-per-hour tag, so any tag it holds came from a trend; it
-- is set to NULL (no measurement), not kept.
-- Updating engagement_tag alone does not fire the trigger (it fires on
-- view_count, published_at, like_count, comment_count).

UPDATE videos
SET engagement_tag = CASE
    WHEN published_at IS NOT NULL AND view_count IS NOT NULL THEN
        CASE
            WHEN (view_count / GREATEST(EXTRACT(EPOCH FROM (NOW() - published_at))/3600.0, 0.01)) >= 5000 THEN 'viral_trending'
            WHEN (view_count / GREATEST(EXTRACT(EPOCH FROM (NOW() - published_at))/3600.0, 0.01)) >= 1000 THEN 'trending'
            WHEN (view_count / GREATEST(EXTRACT(EPOCH FROM (NOW() - published_at))/3600.0, 0.01)) >= 500 THEN 'rising'
            WHEN (view_count / GREATEST(EXTRACT(EPOCH FROM (NOW() - published_at))/3600.0, 0.01)) >= 100 THEN 'moderate'
            ELSE 'low_engagement'
        END
    ELSE NULL
END
WHERE engagement_tag IS NOT NULL
   OR (published_at IS NOT NULL AND view_count IS NOT NULL);
