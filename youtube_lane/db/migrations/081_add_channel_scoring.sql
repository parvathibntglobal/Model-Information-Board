-- Migration 081: Add channel scoring system (idempotent)
-- Adds score column and scoring calculation view/function

BEGIN;

-- Add score column to channels table
ALTER TABLE channels 
ADD COLUMN IF NOT EXISTS score NUMERIC(5,2) DEFAULT NULL;

-- Add component score columns for transparency
ALTER TABLE channels 
ADD COLUMN IF NOT EXISTS score_trust NUMERIC(5,2) DEFAULT NULL,
ADD COLUMN IF NOT EXISTS score_selection NUMERIC(5,2) DEFAULT NULL,
ADD COLUMN IF NOT EXISTS score_subscribers NUMERIC(5,2) DEFAULT NULL,
ADD COLUMN IF NOT EXISTS score_engagement NUMERIC(5,2) DEFAULT NULL,
ADD COLUMN IF NOT EXISTS score_consistency NUMERIC(5,2) DEFAULT NULL,
ADD COLUMN IF NOT EXISTS score_updated_at TIMESTAMPTZ DEFAULT NULL;

-- Create score calculation function
CREATE OR REPLACE FUNCTION calculate_channel_score(
    p_yt_channel_id TEXT
) RETURNS TABLE (
    total_score NUMERIC,
    trust_score NUMERIC,
    selection_score NUMERIC,
    subscriber_score NUMERIC,
    engagement_score NUMERIC,
    consistency_score NUMERIC
) AS $$
DECLARE
    v_trust_tag TEXT;
    v_subscribers_est BIGINT;
    v_total_views BIGINT;
    v_videos_count INT;
    v_selected_count INT;
    v_skipped_count INT;
    v_trust NUMERIC := 0;
    v_selection NUMERIC := 0;
    v_subscribers NUMERIC := 0;
    v_engagement NUMERIC := 0;
    v_consistency NUMERIC := 0;
BEGIN
    -- Get channel data
    SELECT 
        c.trust_tag,
        COALESCE(c.subscribers_est, 0),
        COALESCE(c.total_views, 0),
        COALESCE(c.videos_count, 0)
    INTO v_trust_tag, v_subscribers_est, v_total_views, v_videos_count
    FROM channels c
    WHERE c.yt_channel_id = p_yt_channel_id;
    
    -- Get video selection stats
    SELECT 
        COUNT(*) FILTER (WHERE v.status = 'SELECTED'),
        COUNT(*) FILTER (WHERE v.status = 'SKIPPED')
    INTO v_selected_count, v_skipped_count
    FROM videos v
    WHERE v.yt_channel_id = p_yt_channel_id;
    
    -- 1. Trust Score (0-35)
    v_trust := CASE COALESCE(v_trust_tag, 'unknown')
        WHEN 'trusted' THEN 35
        WHEN 'reliable' THEN 28
        WHEN 'mixed' THEN 17
        WHEN 'dubious' THEN 8
        WHEN 'untrusted' THEN 0
        ELSE 12  -- 'unknown' or NULL
    END;
    
    -- 2. Selection Score (0-30)
    IF (v_selected_count + v_skipped_count) > 0 THEN
        v_selection := (v_selected_count::NUMERIC / (v_selected_count + v_skipped_count)) * 30;
    ELSE
        v_selection := 15.0;  -- Neutral for unevaluated channels
    END IF;
    
    -- 3. Subscriber Score (0-15, logarithmic)
    IF v_subscribers_est > 0 THEN
        v_subscribers := LEAST(15, LOG(10, v_subscribers_est) * 2.5);
    END IF;
    
    -- 4. Engagement Score (0-12)
    IF v_videos_count > 0 THEN
        v_engagement := LEAST(12, (v_total_views::NUMERIC / v_videos_count / 50000.0) * 12);
    END IF;
    
    -- 5. Consistency Score (0-8)
    IF v_videos_count > 0 THEN
        v_consistency := LEAST(8, (v_videos_count::NUMERIC / 250.0) * 8);
    END IF;
    
    -- Return scores
    RETURN QUERY SELECT
        ROUND(v_trust + v_selection + v_subscribers + v_engagement + v_consistency, 2),
        ROUND(v_trust, 2),
        ROUND(v_selection, 2),
        ROUND(v_subscribers, 2),
        ROUND(v_engagement, 2),
        ROUND(v_consistency, 2);
END;
$$ LANGUAGE plpgsql STABLE;

-- Create materialized view for efficient score queries
CREATE MATERIALIZED VIEW IF NOT EXISTS channel_scores AS
WITH channel_video_stats AS (
    SELECT 
        c.yt_channel_id,
        c.name,
        c.trust_tag,
        COALESCE(c.subscribers_est, 0) AS subscribers_est,
        COALESCE(c.total_views, 0) AS total_views,
        COALESCE(c.videos_count, 0) AS videos_count,
        COUNT(*) FILTER (WHERE v.status = 'SELECTED') AS selected_count,
        COUNT(*) FILTER (WHERE v.status = 'SKIPPED') AS skipped_count
    FROM channels c
    LEFT JOIN videos v ON v.yt_channel_id = c.yt_channel_id
    GROUP BY c.yt_channel_id, c.name, c.trust_tag, 
             c.subscribers_est, c.total_views, c.videos_count
)
SELECT 
    yt_channel_id,
    name,
    -- 1. Trust Score (0-35)
    CASE COALESCE(trust_tag, 'unknown')
        WHEN 'trusted' THEN 35
        WHEN 'reliable' THEN 28
        WHEN 'mixed' THEN 17
        WHEN 'dubious' THEN 8
        WHEN 'untrusted' THEN 0
        ELSE 12
    END AS trust_score,
    
    -- 2. Selection Score (0-30)
    CASE 
        WHEN (selected_count + skipped_count) > 0 
        THEN ROUND((selected_count::NUMERIC / (selected_count + skipped_count)) * 30, 2)
        ELSE 15.0
    END AS selection_score,
    
    -- 3. Subscriber Score (0-15)
    CASE
        WHEN subscribers_est > 0
        THEN ROUND(LEAST(15, LOG(10, subscribers_est) * 2.5), 2)
        ELSE 0
    END AS subscriber_score,
    
    -- 4. Engagement Score (0-12)
    CASE 
        WHEN videos_count > 0 
        THEN ROUND(LEAST(12, (total_views::NUMERIC / videos_count / 50000.0) * 12), 2)
        ELSE 0 
    END AS engagement_score,
    
    -- 5. Consistency Score (0-8)
    CASE
        WHEN videos_count > 0
        THEN ROUND(LEAST(8, (videos_count::NUMERIC / 250.0) * 8), 2)
        ELSE 0
    END AS consistency_score,
    
    -- Total Score (0-100)
    ROUND(
        CASE COALESCE(trust_tag, 'unknown')
            WHEN 'trusted' THEN 35
            WHEN 'reliable' THEN 28
            WHEN 'mixed' THEN 17
            WHEN 'dubious' THEN 8
            WHEN 'untrusted' THEN 0
            ELSE 12
        END +
        CASE 
            WHEN (selected_count + skipped_count) > 0 
            THEN (selected_count::NUMERIC / (selected_count + skipped_count)) * 30
            ELSE 15.0
        END +
        CASE
            WHEN subscribers_est > 0
            THEN LEAST(15, LOG(10, subscribers_est) * 2.5)
            ELSE 0
        END +
        CASE 
            WHEN videos_count > 0 
            THEN LEAST(12, (total_views::NUMERIC / videos_count / 50000.0) * 12)
            ELSE 0 
        END +
        CASE
            WHEN videos_count > 0
            THEN LEAST(8, (videos_count::NUMERIC / 250.0) * 8)
            ELSE 0
        END,
        2
    ) AS total_score,
    
    -- Include raw stats for reference
    selected_count,
    skipped_count,
    subscribers_est,
    total_views,
    videos_count,
    NOW() AS calculated_at
FROM channel_video_stats;

-- Create unique index on materialized view for efficient refresh
CREATE UNIQUE INDEX IF NOT EXISTS idx_channel_scores_channel_id 
ON channel_scores (yt_channel_id);

-- Create index on score for sorting
CREATE INDEX IF NOT EXISTS idx_channel_scores_total_score 
ON channel_scores (total_score DESC);

-- Create index on channels.score for direct queries
CREATE INDEX IF NOT EXISTS idx_channels_score 
ON channels (score DESC NULLS LAST);

-- Procedure to refresh channel scores (updates both materialized view and channels table)
CREATE OR REPLACE PROCEDURE refresh_channel_scores()
LANGUAGE plpgsql
AS $$
BEGIN
    -- Refresh materialized view
    REFRESH MATERIALIZED VIEW CONCURRENTLY channel_scores;
    
    -- Update channels table with latest scores
    UPDATE channels c
    SET 
        score = cs.total_score,
        score_trust = cs.trust_score,
        score_selection = cs.selection_score,
        score_subscribers = cs.subscriber_score,
        score_engagement = cs.engagement_score,
        score_consistency = cs.consistency_score,
        score_updated_at = NOW()
    FROM channel_scores cs
    WHERE c.yt_channel_id = cs.yt_channel_id;
    
    RAISE NOTICE 'Channel scores refreshed at %', NOW();
END;
$$;

-- Initial score calculation
CALL refresh_channel_scores();

COMMIT;
