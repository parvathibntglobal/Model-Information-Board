-- Migration 109: Rework channel scoring formula
--
-- Changes vs migration 081:
--   Trust Score       35 → 25  (reduce dominance; unknown tag 12 → 8)
--   Selection Score   30 → 30  (unchanged — most reliable signal)
--   Subscriber Score  15 → 10  (reduce weight; fix LOG10(0) crash via GREATEST guard)
--   Engagement Score  12 → 15  (increase; better differentiation)
--   Consistency Score  8 → 10  (replace videos_count/250 with videos_per_month over last 6 months)
--   Recency Score   (new) 10   (days since last uploaded video; penalises >90 days inactive)
--   TOTAL           100 = 100
--
-- Recency steps: ≤7d→10, ≤30d→8, ≤60d→6, ≤90d→3, >90d→0
-- Consistency:   LEAST(10, (videos_in_last_180d / 6.0 / 4.0) * 10)  → full marks at ≥4 videos/month

BEGIN;

-- 1. Add recency score component column
ALTER TABLE channels
    ADD COLUMN IF NOT EXISTS score_recency NUMERIC(5,2) DEFAULT NULL;

-- 2. Replace calculate_channel_score function
DROP FUNCTION IF EXISTS calculate_channel_score(TEXT);
CREATE OR REPLACE FUNCTION calculate_channel_score(
    p_yt_channel_id TEXT
) RETURNS TABLE (
    total_score      NUMERIC,
    trust_score      NUMERIC,
    selection_score  NUMERIC,
    subscriber_score NUMERIC,
    engagement_score NUMERIC,
    consistency_score NUMERIC,
    recency_score    NUMERIC
) AS $$
DECLARE
    v_trust_tag              TEXT;
    v_subscribers_est        BIGINT;
    v_total_views            BIGINT;
    v_videos_count           INT;
    v_selected_count         INT;
    v_skipped_count          INT;
    v_recent_video_count     INT;
    v_last_published         TIMESTAMPTZ;
    v_days_since_last        NUMERIC;
    v_trust    NUMERIC := 0;
    v_selection NUMERIC := 0;
    v_subscribers NUMERIC := 0;
    v_engagement  NUMERIC := 0;
    v_consistency NUMERIC := 0;
    v_recency     NUMERIC := 0;
BEGIN
    SELECT
        c.trust_tag,
        COALESCE(c.subscribers_est, 0),
        COALESCE(c.total_views, 0),
        COALESCE(c.videos_count, 0)
    INTO v_trust_tag, v_subscribers_est, v_total_views, v_videos_count
    FROM channels c
    WHERE c.yt_channel_id = p_yt_channel_id;

    SELECT
        COUNT(*) FILTER (WHERE v.status = 'SELECTED'),
        COUNT(*) FILTER (WHERE v.status = 'SKIPPED'),
        COUNT(*) FILTER (WHERE v.published_at >= NOW() - INTERVAL '180 days'),
        MAX(v.published_at)
    INTO v_selected_count, v_skipped_count, v_recent_video_count, v_last_published
    FROM videos v
    WHERE v.yt_channel_id = p_yt_channel_id;

    -- 1. Trust Score (0–25)
    v_trust := CASE COALESCE(v_trust_tag, 'unknown')
        WHEN 'trusted'   THEN 25
        WHEN 'reliable'  THEN 20
        WHEN 'mixed'     THEN 12
        WHEN 'dubious'   THEN 5
        WHEN 'untrusted' THEN 0
        ELSE 8  -- 'unknown' or NULL
    END;

    -- 2. Selection Score (0–30)
    IF (v_selected_count + v_skipped_count) > 0 THEN
        v_selection := (v_selected_count::NUMERIC / (v_selected_count + v_skipped_count)) * 30;
    ELSE
        v_selection := 15.0;  -- neutral for unevaluated channels
    END IF;

    -- 3. Subscriber Score (0–10, LOG10 guarded)
    v_subscribers := LEAST(10, GREATEST(0, LOG(10, GREATEST(v_subscribers_est, 1)) * 1.667));

    -- 4. Engagement Score (0–15)
    IF v_videos_count > 0 THEN
        v_engagement := LEAST(15, (v_total_views::NUMERIC / v_videos_count / 50000.0) * 15);
    END IF;

    -- 5. Consistency Score (0–10): recency-weighted upload frequency
    --    Full marks at ≥4 videos/month over last 6 months
    v_consistency := LEAST(10, (COALESCE(v_recent_video_count, 0)::NUMERIC / 6.0 / 4.0) * 10);

    -- 6. Recency Score (0–10): days since last uploaded video
    IF v_last_published IS NOT NULL THEN
        v_days_since_last := EXTRACT(EPOCH FROM (NOW() - v_last_published)) / 86400.0;
        v_recency := CASE
            WHEN v_days_since_last <=  7 THEN 10
            WHEN v_days_since_last <= 30 THEN 8
            WHEN v_days_since_last <= 60 THEN 6
            WHEN v_days_since_last <= 90 THEN 3
            ELSE 0
        END;
    END IF;

    RETURN QUERY SELECT
        ROUND(v_trust + v_selection + v_subscribers + v_engagement + v_consistency + v_recency, 2),
        ROUND(v_trust, 2),
        ROUND(v_selection, 2),
        ROUND(v_subscribers, 2),
        ROUND(v_engagement, 2),
        ROUND(v_consistency, 2),
        ROUND(v_recency, 2);
END;
$$ LANGUAGE plpgsql STABLE;

-- 3. Rebuild channel_scores materialized view with new formula and columns
DROP MATERIALIZED VIEW IF EXISTS channel_scores;

CREATE MATERIALIZED VIEW channel_scores AS
WITH channel_video_stats AS (
    SELECT
        c.yt_channel_id,
        c.name,
        c.trust_tag,
        COALESCE(c.subscribers_est, 0)  AS subscribers_est,
        COALESCE(c.total_views, 0)      AS total_views,
        COALESCE(c.videos_count, 0)     AS videos_count,
        COUNT(*) FILTER (WHERE v.status = 'SELECTED')                              AS selected_count,
        COUNT(*) FILTER (WHERE v.status = 'SKIPPED')                               AS skipped_count,
        COUNT(*) FILTER (WHERE v.published_at >= NOW() - INTERVAL '180 days')      AS recent_video_count,
        MAX(v.published_at)                                                         AS last_video_published_at
    FROM channels c
    LEFT JOIN videos v ON v.yt_channel_id = c.yt_channel_id
    GROUP BY c.yt_channel_id, c.name, c.trust_tag,
             c.subscribers_est, c.total_views, c.videos_count
)
SELECT
    yt_channel_id,
    name,

    -- 1. Trust Score (0–25)
    CASE COALESCE(trust_tag, 'unknown')
        WHEN 'trusted'   THEN 25
        WHEN 'reliable'  THEN 20
        WHEN 'mixed'     THEN 12
        WHEN 'dubious'   THEN 5
        WHEN 'untrusted' THEN 0
        ELSE 8
    END AS trust_score,

    -- 2. Selection Score (0–30)
    CASE
        WHEN (selected_count + skipped_count) > 0
        THEN ROUND((selected_count::NUMERIC / (selected_count + skipped_count)) * 30, 2)
        ELSE 15.0
    END AS selection_score,

    -- 3. Subscriber Score (0–10, LOG10(0) crash-proof)
    ROUND(LEAST(10, GREATEST(0, LOG(10, GREATEST(subscribers_est, 1)) * 1.667)), 2) AS subscriber_score,

    -- 4. Engagement Score (0–15)
    CASE
        WHEN videos_count > 0
        THEN ROUND(LEAST(15, (total_views::NUMERIC / videos_count / 50000.0) * 15), 2)
        ELSE 0
    END AS engagement_score,

    -- 5. Consistency Score (0–10): videos per month over last 6 months, target 4/month
    ROUND(LEAST(10, (recent_video_count::NUMERIC / 6.0 / 4.0) * 10), 2) AS consistency_score,

    -- 6. Recency Score (0–10): days since last upload
    CASE
        WHEN last_video_published_at IS NULL                                      THEN 0
        WHEN last_video_published_at >= NOW() - INTERVAL '7 days'                 THEN 10
        WHEN last_video_published_at >= NOW() - INTERVAL '30 days'                THEN 8
        WHEN last_video_published_at >= NOW() - INTERVAL '60 days'                THEN 6
        WHEN last_video_published_at >= NOW() - INTERVAL '90 days'                THEN 3
        ELSE 0
    END AS recency_score,

    -- Total Score (0–100)
    ROUND(
        CASE COALESCE(trust_tag, 'unknown')
            WHEN 'trusted'   THEN 25
            WHEN 'reliable'  THEN 20
            WHEN 'mixed'     THEN 12
            WHEN 'dubious'   THEN 5
            WHEN 'untrusted' THEN 0
            ELSE 8
        END +
        CASE
            WHEN (selected_count + skipped_count) > 0
            THEN (selected_count::NUMERIC / (selected_count + skipped_count)) * 30
            ELSE 15.0
        END +
        LEAST(10, GREATEST(0, LOG(10, GREATEST(subscribers_est, 1)) * 1.667)) +
        CASE
            WHEN videos_count > 0
            THEN LEAST(15, (total_views::NUMERIC / videos_count / 50000.0) * 15)
            ELSE 0
        END +
        LEAST(10, (recent_video_count::NUMERIC / 6.0 / 4.0) * 10) +
        CASE
            WHEN last_video_published_at IS NULL                             THEN 0
            WHEN last_video_published_at >= NOW() - INTERVAL '7 days'        THEN 10
            WHEN last_video_published_at >= NOW() - INTERVAL '30 days'       THEN 8
            WHEN last_video_published_at >= NOW() - INTERVAL '60 days'       THEN 6
            WHEN last_video_published_at >= NOW() - INTERVAL '90 days'       THEN 3
            ELSE 0
        END,
        2
    ) AS total_score,

    -- Raw stats
    selected_count,
    skipped_count,
    subscribers_est,
    total_views,
    videos_count,
    recent_video_count,
    last_video_published_at,
    NOW() AS calculated_at

FROM channel_video_stats;

-- Re-create indexes on materialized view
CREATE UNIQUE INDEX idx_channel_scores_channel_id  ON channel_scores (yt_channel_id);
CREATE INDEX        idx_channel_scores_total_score ON channel_scores (total_score DESC);

-- 4. Update refresh procedure to write score_recency
CREATE OR REPLACE PROCEDURE refresh_channel_scores()
LANGUAGE plpgsql
AS $$
BEGIN
    REFRESH MATERIALIZED VIEW CONCURRENTLY channel_scores;

    UPDATE channels c
    SET
        score             = cs.total_score,
        score_trust       = cs.trust_score,
        score_selection   = cs.selection_score,
        score_subscribers = cs.subscriber_score,
        score_engagement  = cs.engagement_score,
        score_consistency = cs.consistency_score,
        score_recency     = cs.recency_score,
        score_updated_at  = NOW()
    FROM channel_scores cs
    WHERE c.yt_channel_id = cs.yt_channel_id;

    RAISE NOTICE 'Channel scores refreshed at %', NOW();
END;
$$;

-- 5. Initial refresh with new formula
CALL refresh_channel_scores();

COMMIT;
