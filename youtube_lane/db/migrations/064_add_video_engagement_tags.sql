-- 064_add_video_engagement_tags.sql
-- Adds engagement tagging to videos and a trigger to compute tags on insert/update.

BEGIN;

-- 1) Add required columns to videos
ALTER TABLE videos
    ADD COLUMN IF NOT EXISTS engagement_tag TEXT,
    ADD COLUMN IF NOT EXISTS tags TEXT[] DEFAULT '{}'::text[],
    ADD COLUMN IF NOT EXISTS like_count INTEGER,
    ADD COLUMN IF NOT EXISTS comment_count INTEGER,
    ADD COLUMN IF NOT EXISTS prev_view_count INTEGER,
    ADD COLUMN IF NOT EXISTS prev_view_checked_at TIMESTAMPTZ;

-- 2) Trigger function to compute main engagement_tag and tags[]
CREATE OR REPLACE FUNCTION trg_videos_engagement_tags() RETURNS trigger AS $$
DECLARE
    v_now TIMESTAMPTZ := NOW();
    v_views BIGINT := COALESCE(NEW.view_count, 0);
    v_prev BIGINT := COALESCE(COALESCE(NEW.prev_view_count, OLD.view_count), 0);
    v_hours_since_pub DOUBLE PRECISION := NULL;
    v_hours_since_last DOUBLE PRECISION := NULL;
    v_vph DOUBLE PRECISION := NULL;
    v_trend DOUBLE PRECISION := NULL;
    v_tags TEXT[] := COALESCE(NEW.tags, '{}'::text[]);
    v_like INTEGER := COALESCE(NEW.like_count, 0);
    v_comment INTEGER := COALESCE(NEW.comment_count, 0);
BEGIN
    -- Maintain previous view checkpoint on change
    IF TG_OP = 'UPDATE' AND (NEW.view_count IS DISTINCT FROM OLD.view_count) THEN
        NEW.prev_view_count := OLD.view_count;
        NEW.prev_view_checked_at := v_now;
    END IF;

    -- Compute hours since published and VPH
    IF NEW.published_at IS NOT NULL THEN
        v_hours_since_pub := GREATEST(EXTRACT(EPOCH FROM (v_now - NEW.published_at)) / 3600.0, 0.01);
        v_vph := v_views / v_hours_since_pub;
    END IF;

    -- Compute trend velocity (for existing videos) using previous checkpoint
    IF TG_OP = 'UPDATE' AND COALESCE(NEW.prev_view_count, OLD.view_count) IS NOT NULL THEN
        v_hours_since_last := GREATEST(EXTRACT(EPOCH FROM (v_now - COALESCE(NEW.prev_view_checked_at, OLD.updated_at, v_now))) / 3600.0, 0.01);
        v_trend := (v_views - v_prev) / v_hours_since_last;
    END IF;

    -- Primary tag:
    -- For existing videos (trend present): use trend_velocity thresholds
    -- Else (new videos): use VPH thresholds
    IF v_trend IS NOT NULL THEN
        IF v_trend >= 3000 THEN NEW.engagement_tag := 'viral_trending';
        ELSIF v_trend >= 800 THEN NEW.engagement_tag := 'trending';
        ELSIF v_trend >= 300 THEN NEW.engagement_tag := 'rising';
        ELSIF v_trend >= 50 THEN NEW.engagement_tag := 'moderate';
        ELSE NEW.engagement_tag := 'declining';
        END IF;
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

-- 3) Hook the trigger on insert/update of relevant columns
DROP TRIGGER IF EXISTS before_videos_engagement_tags ON videos;
CREATE TRIGGER before_videos_engagement_tags
BEFORE INSERT OR UPDATE OF view_count, published_at, like_count, comment_count ON videos
FOR EACH ROW EXECUTE FUNCTION trg_videos_engagement_tags();

-- 4) Best-effort backfill: compute primary tag via VPH and 'fresh_content' tag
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
    ELSE engagement_tag
END,
tags = (
    SELECT array(
        SELECT DISTINCT unnest(
            COALESCE(tags, '{}'::text[]) ||
            CASE
                WHEN published_at IS NOT NULL
                 AND (EXTRACT(EPOCH FROM (NOW() - published_at))/3600.0) <= 24
                THEN ARRAY['fresh_content']
                ELSE ARRAY[]::text[]
            END
        )
    )
)
WHERE TRUE;

COMMIT;