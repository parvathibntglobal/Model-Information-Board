-- Migration 177: measure the engagement trend between two real view counts.
--
-- PORT FIX (youtube_lane, team defect #20). Not in the team's repo; numbered
-- after their last migration (176). Replaces the trigger function from
-- migration 064; the trigger itself (before_videos_engagement_tags) and
-- every threshold are unchanged.
--
-- Background: 064's function measured the trend wrongly in two ways.
--   1. It fires on any UPDATE that names view_count (or published_at,
--      like_count, comment_count), even when the count did not change, and
--      then computed a trend of 0 views/hour, so a rewrite of the same count
--      re-tagged the video 'declining'. Enrichment and persistence rewrite the
--      count in the same run, which left every Home video 'declining'.
--   2. On a real change it first moved prev_view_checked_at to NOW() and then
--      divided by the hours since prev_view_checked_at, i.e. by the 0.01-hour
--      floor, so a gain of 30 views over a day read as 3,000 views/hour
--      ('viral_trending'). It also took the count from two checks back
--      (NEW.prev_view_count is still OLD's at that point).
-- Both were reproduced on 2026-12-11 in a rolled-back transaction; the
-- regression test is tests/integration/test_engagement_tag_trigger_db.py.
--
-- Now:
--   - A trend is computed only when view_count really changed and the
--     previous count is known: (new count - OLD.view_count) / hours since
--     OLD.view_count was recorded, which is OLD.prev_view_checked_at (set when
--     that count arrived), else OLD.created_at (the count has not changed since
--     the row was inserted), else OLD.updated_at.
--   - The checkpoint (prev_view_count, prev_view_checked_at) moves AFTER the
--     trend is measured, as before only on a real change.
--   - An update that measures nothing new (count unchanged) keeps the existing
--     engagement_tag; with no existing tag, the views-per-hour tag is used, as
--     064 does for a new video.
--   - Additional tags (fresh_content, high_engagement, highly_rated) as in 064.

CREATE OR REPLACE FUNCTION trg_videos_engagement_tags() RETURNS trigger AS $$
DECLARE
    v_now TIMESTAMPTZ := NOW();
    v_views BIGINT := COALESCE(NEW.view_count, 0);
    v_views_changed BOOLEAN := (TG_OP = 'UPDATE' AND NEW.view_count IS DISTINCT FROM OLD.view_count);
    v_hours_since_pub DOUBLE PRECISION := NULL;
    v_hours_since_last DOUBLE PRECISION := NULL;
    v_vph DOUBLE PRECISION := NULL;
    v_trend DOUBLE PRECISION := NULL;
    v_tags TEXT[] := COALESCE(NEW.tags, '{}'::text[]);
    v_like INTEGER := COALESCE(NEW.like_count, 0);
    v_comment INTEGER := COALESCE(NEW.comment_count, 0);
BEGIN
    -- Trend velocity: only between two real counts
    IF v_views_changed AND OLD.view_count IS NOT NULL AND NEW.view_count IS NOT NULL THEN
        v_hours_since_last := GREATEST(
            EXTRACT(EPOCH FROM (v_now - COALESCE(OLD.prev_view_checked_at, OLD.created_at, OLD.updated_at, v_now))) / 3600.0,
            0.01
        );
        v_trend := (v_views - OLD.view_count) / v_hours_since_last;
    END IF;

    -- Maintain previous view checkpoint on change (after the trend is measured)
    IF v_views_changed THEN
        NEW.prev_view_count := OLD.view_count;
        NEW.prev_view_checked_at := v_now;
    END IF;

    -- Compute hours since published and VPH
    IF NEW.published_at IS NOT NULL THEN
        v_hours_since_pub := GREATEST(EXTRACT(EPOCH FROM (v_now - NEW.published_at)) / 3600.0, 0.01);
        v_vph := v_views / v_hours_since_pub;
    END IF;

    -- Primary tag (thresholds as in 064)
    IF v_trend IS NOT NULL THEN
        IF v_trend >= 3000 THEN NEW.engagement_tag := 'viral_trending';
        ELSIF v_trend >= 800 THEN NEW.engagement_tag := 'trending';
        ELSIF v_trend >= 300 THEN NEW.engagement_tag := 'rising';
        ELSIF v_trend >= 50 THEN NEW.engagement_tag := 'moderate';
        ELSE NEW.engagement_tag := 'declining';
        END IF;
    ELSIF TG_OP = 'UPDATE' AND NOT v_views_changed AND OLD.engagement_tag IS NOT NULL THEN
        -- Nothing new was measured: keep the tag the last measurement gave.
        NEW.engagement_tag := OLD.engagement_tag;
    ELSIF v_vph IS NOT NULL THEN
        IF v_vph >= 5000 THEN NEW.engagement_tag := 'viral_trending';
        ELSIF v_vph >= 1000 THEN NEW.engagement_tag := 'trending';
        ELSIF v_vph >= 500 THEN NEW.engagement_tag := 'rising';
        ELSIF v_vph >= 100 THEN NEW.engagement_tag := 'moderate';
        ELSE NEW.engagement_tag := 'low_engagement';
        END IF;
    ELSE
        NEW.engagement_tag := NULL;
    END IF;

    -- Additional tags
    IF v_hours_since_pub IS NOT NULL AND v_hours_since_pub <= 24 THEN
        v_tags := array(SELECT DISTINCT UNNEST(v_tags || ARRAY['fresh_content']));
    END IF;

    IF v_views > 0 AND (v_comment::double precision / v_views) > 0.01 THEN
        v_tags := array(SELECT DISTINCT UNNEST(v_tags || ARRAY['high_engagement']));
    END IF;

    IF v_views > 0 AND (v_like::double precision / v_views) > 0.05 THEN
        v_tags := array(SELECT DISTINCT UNNEST(v_tags || ARRAY['highly_rated']));
    END IF;

    NEW.tags := v_tags;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
