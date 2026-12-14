"""
API routes for channel history collection and AI classification system.
Per docs/ai_video_sampling_channel_classification_logic.md
"""
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Query
from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any
import logging
import os
import json
from urllib.parse import unquote

from src.api.utils import require_auth, API_PREFIX
from src.channel_history_collector import (
    run_channel_history_collection,
    refresh_channel_history_metrics,
    refresh_ai_flags_from_status,
)

router = APIRouter(prefix=f"{API_PREFIX}/channel-history", tags=["channel-history"])
logger = logging.getLogger("yt.api.channel_history")
DEFAULT_SAMPLE_SIZE = int(os.getenv("CHANNEL_HISTORY_SAMPLE_SIZE", "100"))


class ChannelHistoryRequest(BaseModel):
    """Request model for channel history collection"""
    channel_ids: Optional[List[str]] = Field(
        None, 
        description="Specific channel IDs to process. If empty, processes all subscribed channels"
    )
    sample_size: Optional[int] = Field(
        None,
        ge=2,
        le=500, 
        description=f"Number of videos to sample per channel. If omitted, uses env CHANNEL_HISTORY_SAMPLE_SIZE (default {DEFAULT_SAMPLE_SIZE}). Min 2, Max 500."
    )


class ChannelHistoryResponse(BaseModel):
    """Response model for channel history collection"""
    success: bool
    run_id: Optional[int]
    message: Optional[str]
    counters: Optional[Dict[str, int]]
    channel_metrics: Optional[List[Dict[str, Any]]]


class ChannelMetricsSummary(BaseModel):
    """Summary of channel AI metrics from a specific run"""
    run_id: int
    total_channels: int
    total_videos: int
    ai_videos: int
    non_ai_videos: int
    overall_ai_ratio: float
    top_ai_channels: List[Dict[str, Any]]


class RefreshMetricsResponse(BaseModel):
    """Response model for metrics refresh trigger"""
    success: bool
    updated: int
    channels: int
    message: Optional[str] = None


class RefreshAiFlagsResponse(BaseModel):
    """Response model for AI-flag refresh from status, with metrics recompute"""
    success: bool
    updated: int  # number of videos updated for is_ai_related
    channels: int  # number of channels affected in flag update scope
    metrics_updated: Optional[int] = None  # number of channels whose metrics were updated
    message: Optional[str] = None


def _parse_channel_ids_param(raw: Optional[str]) -> Optional[List[str]]:
    """
    Parse channel_ids provided via GET query param.
    Accepts either:
      - URL-encoded JSON array string: ["UC...","UC..."]
      - Comma-separated list: UC...,UC...
    Returns a list of non-empty trimmed strings or None.
    """
    if not raw:
        return None
    try:
        s = raw
        try:
            s = unquote(s)
        except Exception:
            pass
        data = json.loads(s)
        if isinstance(data, list):
            out: List[str] = []
            for item in data:
                if isinstance(item, str):
                    t = item.strip().strip('"').strip("'")
                    if t:
                        out.append(t)
            return out or None
    except Exception:
        # Fallback to CSV parsing
        pass
    parts = [p.strip().strip('"').strip("'") for p in str(raw).split(",")]
    items = [p for p in parts if p]
    return items or None


@router.post("/collect", response_model=ChannelHistoryResponse)
async def collect_channel_history(
    request: ChannelHistoryRequest,
    background_tasks: BackgroundTasks,
    auth: None = Depends(require_auth)
):
    """
    Trigger channel history collection and AI classification.
    
    This endpoint implements the full pipeline:
    1. Per-channel sampling up to sample_size per channel (default from env CHANNEL_HISTORY_SAMPLE_SIZE)
    2. RapidAPI channel video collection with pagination
    3. LLM-based AI classification
    4. Channel metrics calculation
    
    Returns immediately with background processing.
    """
    try:
        logger.info(f"Starting channel history collection for {len(request.channel_ids) if request.channel_ids else 'all'} channels")

        # Resolve sample size from request or env, and clamp to [2, 500]
        sample_size = request.sample_size if request.sample_size is not None else DEFAULT_SAMPLE_SIZE
        if sample_size < 2:
            sample_size = 2
        elif sample_size > 500:
            sample_size = 500

        # For testing, run synchronously. In production, use background_tasks
        result = await run_channel_history_collection(request.channel_ids, sample_size=sample_size)
        
        response = ChannelHistoryResponse(
            success=result["success"],
            run_id=result.get("run_id"),
            message=result.get("message"),
            counters=result.get("counters"),
            channel_metrics=result.get("channel_metrics", [])
        )
        
        logger.info(f"Channel history collection completed: run_id={response.run_id}")
        return response
        
    except Exception as e:
        logger.exception(f"Channel history collection failed: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Channel history collection failed: {str(e)}"
        )


@router.post("/collect-async", response_model=Dict[str, str])
async def collect_channel_history_async(
    request: ChannelHistoryRequest,
    background_tasks: BackgroundTasks,
    auth: None = Depends(require_auth)
):
    """
    Trigger channel history collection in the background.
    Returns immediately with a message.
    """
    def run_collection():
        import asyncio
        try:
            sample_sz = request.sample_size if request.sample_size is not None else DEFAULT_SAMPLE_SIZE
            if sample_sz < 2:
                sample_sz = 2
            elif sample_sz > 500:
                sample_sz = 500
            result = asyncio.run(run_channel_history_collection(request.channel_ids, sample_size=sample_sz))
            logger.info(f"Background collection completed: {result}")
        except Exception as e:
            logger.exception(f"Background collection failed: {e}")
    
    background_tasks.add_task(run_collection)
    
    return {
        "message": f"Channel history collection started for {len(request.channel_ids) if request.channel_ids else 'all subscribed'} channels",
        "status": "running"
    }


@router.get("/collect", response_model=ChannelHistoryResponse)
async def collect_channel_history_via_get(
    channel_ids: Optional[str] = Query(
        None,
        description="JSON array (URL-encoded) or comma-separated list of channel IDs",
    ),
    sample_size: Optional[int] = Query(
        None,
        ge=2,
        le=500,
        description="Number of videos to sample per channel (min 2, max 500)",
    ),
    auth: None = Depends(require_auth),
):
    """
    GET alias for /collect to support query param calls.

    Example:
      /api/v1/channel-history/collect?channel_ids=%5B%22UC_x...%22%2C%22UC29...%22%5D&sample_size=120
      /api/v1/channel-history/collect?channel_ids=UC_x...,UC29...,UCBR8-60-B28hp2BmDPdntcQ
    """
    try:
        ids = _parse_channel_ids_param(channel_ids)
        # Resolve and clamp sample size
        ssz = sample_size if sample_size is not None else DEFAULT_SAMPLE_SIZE
        # Align GET behavior with POST: clamp to [2, 500]
        if ssz < 2:
            ssz = 2
        elif ssz > 500:
            ssz = 500

        logger.info(
            "Starting channel history collection via GET for %s channels",
            len(ids) if ids else "all",
        )

        result = await run_channel_history_collection(ids, sample_size=ssz)

        response = ChannelHistoryResponse(
            success=result.get("success", False),
            run_id=result.get("run_id"),
            message=result.get("message"),
            counters=result.get("counters"),
            channel_metrics=result.get("channel_metrics", []),
        )
        logger.info(f"Channel history collection (GET) completed: run_id={response.run_id}")
        return response
    except Exception as e:
        logger.exception(f"Channel history collection (GET) failed: {e}")
        raise HTTPException(status_code=500, detail=f"Channel history collection failed: {str(e)}")


@router.post("/refresh-metrics", response_model=RefreshMetricsResponse)
async def refresh_history_metrics_post(
    request: ChannelHistoryRequest,
    auth: None = Depends(require_auth),
):
    """
    Trigger recomputation of channel history metrics without running collection.
    Accepts the same channel_ids parameter; if empty, processes all channels.
    """
    try:
        res = refresh_channel_history_metrics(request.channel_ids)
        return RefreshMetricsResponse(success=True, updated=int(res.get("updated", 0)), channels=int(res.get("channels", 0)), message=res.get("message"))
    except Exception as e:
        logger.exception("History metrics refresh failed: %s", e)
        raise HTTPException(status_code=500, detail=f"Metrics refresh failed: {str(e)}")


@router.get("/refresh-metrics", response_model=RefreshMetricsResponse)
async def refresh_history_metrics_get(
    channel_ids: Optional[str] = Query(
        None,
        description="JSON array (URL-encoded) or comma-separated list of channel IDs",
    ),
    auth: None = Depends(require_auth),
):
    """
    GET alias for /refresh-metrics to support query param calls.
    """
    try:
        ids = _parse_channel_ids_param(channel_ids)
        res = refresh_channel_history_metrics(ids)
        return RefreshMetricsResponse(success=True, updated=int(res.get("updated", 0)), channels=int(res.get("channels", 0)), message=res.get("message"))
    except Exception as e:
        logger.exception("History metrics refresh (GET) failed: %s", e)
        raise HTTPException(status_code=500, detail=f"Metrics refresh failed: {str(e)}")


@router.post("/refresh-ai-flags", response_model=RefreshAiFlagsResponse)
async def refresh_ai_flags_post(
    request: ChannelHistoryRequest,
    auth: None = Depends(require_auth),
):
    """
    Re-derive videos.is_ai_related solely from status using the unified negative set
    {NEW, SKIPPED, REJECTED} for the specified channels (or all if omitted),
    and then recompute channel history metrics. Does not collect new videos or call LLMs.
    """
    try:
        flags_res = refresh_ai_flags_from_status(request.channel_ids)
        metrics_res = refresh_channel_history_metrics(request.channel_ids)
        return RefreshAiFlagsResponse(
            success=True,
            updated=int(flags_res.get("updated", 0)),
            channels=int(flags_res.get("channels", 0)),
            metrics_updated=int(metrics_res.get("updated", 0)),
            message="AI flags refreshed from status and metrics recomputed",
        )
    except Exception as e:
        logger.exception("AI flags refresh failed: %s", e)
        raise HTTPException(status_code=500, detail=f"AI flags refresh failed: {str(e)}")


@router.get("/refresh-ai-flags", response_model=RefreshAiFlagsResponse)
async def refresh_ai_flags_get(
    channel_ids: Optional[str] = Query(
        None,
        description="JSON array (URL-encoded) or comma-separated list of channel IDs",
    ),
    auth: None = Depends(require_auth),
):
    """
    GET alias for /refresh-ai-flags to support query param calls.
    """
    try:
        ids = _parse_channel_ids_param(channel_ids)
        flags_res = refresh_ai_flags_from_status(ids)
        metrics_res = refresh_channel_history_metrics(ids)
        return RefreshAiFlagsResponse(
            success=True,
            updated=int(flags_res.get("updated", 0)),
            channels=int(flags_res.get("channels", 0)),
            metrics_updated=int(metrics_res.get("updated", 0)),
            message="AI flags refreshed from status and metrics recomputed",
        )
    except Exception as e:
        logger.exception("AI flags refresh (GET) failed: %s", e)
        raise HTTPException(status_code=500, detail=f"AI flags refresh failed: {str(e)}")

@router.get("/metrics/{run_id}", response_model=ChannelMetricsSummary)
async def get_channel_metrics(
    run_id: int,
    auth: None = Depends(require_auth)
):
    """
    Get channel AI metrics from a specific collection run.
    """
    import psycopg
    from psycopg.rows import dict_row
    from src.db_pool import get_connection

    try:
        with get_connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                # Verify run exists
                cur.execute("""
                    SELECT id, source, status, counters, started_at, ended_at
                    FROM ingestion_runs
                    WHERE id = %s AND source = 'CHANNEL_HISTORY'
                """, (run_id,))

                run_info = cur.fetchone()
                if not run_info:
                    raise HTTPException(
                        status_code=404,
                        detail=f"Channel history run {run_id} not found"
                    )

                # Get channel metrics
                cur.execute("""
                    SELECT
                        v.yt_channel_id,
                        c.name AS channel_name,
                        COUNT(*) AS sampled_video_count,
                        COUNT(*) FILTER (WHERE v.is_ai_related = true) AS ai_video_count,
                        COUNT(*) FILTER (WHERE v.is_ai_related = false) AS non_ai_video_count,
                        ROUND(
                            COUNT(*) FILTER (WHERE v.is_ai_related = true)::NUMERIC / NULLIF(COUNT(*), 0),
                            3
                        ) AS ai_ratio,
                        COALESCE(SUM(v.view_count) FILTER (WHERE v.is_ai_related = true), 0) AS ai_total_views,
                        COALESCE(SUM(v.view_count), 0) AS total_views
                    FROM channel_history_run_items chr
                    JOIN videos v ON v.yt_video_id = chr.yt_video_id
                    LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
                    WHERE chr.run_id = %s
                      AND v.is_ai_related IS NOT NULL
                    GROUP BY v.yt_channel_id, c.name
                    ORDER BY ai_ratio DESC, ai_total_views DESC
                """, (run_id,))

                channel_metrics = cur.fetchall()

                if not channel_metrics:
                    raise HTTPException(
                        status_code=404,
                        detail=f"No classified videos found for run {run_id}"
                    )

                # Calculate summary stats
                total_videos = sum(m["sampled_video_count"] for m in channel_metrics)
                ai_videos = sum(m["ai_video_count"] for m in channel_metrics)
                non_ai_videos = sum(m["non_ai_video_count"] for m in channel_metrics)
                overall_ai_ratio = ai_videos / total_videos if total_videos > 0 else 0

                return ChannelMetricsSummary(
                    run_id=run_id,
                    total_channels=len(channel_metrics),
                    total_videos=total_videos,
                    ai_videos=ai_videos,
                    non_ai_videos=non_ai_videos,
                    overall_ai_ratio=overall_ai_ratio,
                    top_ai_channels=list(channel_metrics[:10])  # Top 10 by AI ratio
                )

    except psycopg.Error as e:
        logger.exception(f"Database error fetching metrics for run {run_id}: {e}")
        raise HTTPException(status_code=500, detail="Database error")


@router.get("/runs")
async def list_collection_runs(
    limit: int = 20,
    auth: None = Depends(require_auth)
):
    """
    List recent channel history collection runs.
    """
    import psycopg
    from psycopg.rows import dict_row
    from src.db_pool import get_connection

    try:
        with get_connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute("""
                    SELECT
                        r.id,
                        r.source,
                        r.status,
                        r.started_at,
                        r.ended_at,
                        r.counters,
                        COUNT(chr.id) AS collected_videos
                    FROM ingestion_runs r
                    LEFT JOIN channel_history_run_items chr ON chr.run_id = r.id
                    WHERE r.source = 'CHANNEL_HISTORY'
                    GROUP BY r.id, r.source, r.status, r.started_at, r.ended_at, r.counters
                    ORDER BY r.started_at DESC
                    LIMIT %s
                """, (limit,))

                return {"runs": cur.fetchall()}

    except psycopg.Error as e:
        logger.exception(f"Database error listing runs: {e}")
        raise HTTPException(status_code=500, detail="Database error")


@router.get("/trends/{channel_id}")
async def get_channel_history_trends(
    channel_id: str,
    months: int = Query(6, ge=1, le=24, description="Number of months to look back"),
    limit: int = Query(50, ge=1, le=200, description="Maximum number of data points to return"),
    auth: None = Depends(require_auth),
):
    """
    Return time-series data points for a specific channel based on
    ingestion_runs + channel_history_run_items.  Each data point represents
    one collection run and includes per-channel video / AI metrics for
    that run.

    GET /api/v1/channel-history/trends/{channel_id}?months=6&limit=50
    """
    import psycopg
    from psycopg.rows import dict_row
    from src.db_pool import get_connection
    from datetime import datetime, timedelta, timezone, date as date_type

    cutoff = datetime.now(timezone.utc) - timedelta(days=months * 30)

    try:
        with get_connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                # Verify channel exists and grab its name
                cur.execute(
                    """
                    SELECT yt_channel_id, name
                    FROM channels
                    WHERE yt_channel_id = %s
                    LIMIT 1
                    """,
                    (channel_id,),
                )
                channel_row = cur.fetchone()
                if not channel_row:
                    raise HTTPException(
                        status_code=404,
                        detail=f"Channel {channel_id} not found",
                    )

                # Fetch per-run metrics for this channel
                cur.execute(
                    """
                    SELECT
                        r.id AS run_id,
                        r.started_at::date AS run_date,
                        COUNT(*) AS videos_count,
                        COUNT(*) FILTER (WHERE v.is_ai_related = true) AS ai_related_count,
                        COUNT(*) FILTER (WHERE v.is_ai_related = false) AS non_ai_count,
                        COUNT(*) FILTER (
                            WHERE NOT (v.status::text = ANY(ARRAY['NEW','SKIPPED','REJECTED']))
                        ) AS positive_count,
                        COALESCE(SUM(v.view_count), 0) AS total_views,
                        COALESCE(SUM(v.view_count) FILTER (WHERE v.is_ai_related = true), 0) AS ai_views,
                        COALESCE(SUM(v.view_count) FILTER (
                            WHERE NOT (v.status::text = ANY(ARRAY['NEW','SKIPPED','REJECTED']))
                        ), 0) AS positive_views,
                        ROUND(
                            COUNT(*) FILTER (WHERE v.is_ai_related = true)::NUMERIC
                            / NULLIF(COUNT(*), 0), 4
                        ) AS ai_ratio
                    FROM channel_history_run_items chr
                    JOIN ingestion_runs r
                        ON r.id = chr.run_id
                       AND r.source = 'CHANNEL_HISTORY'
                    JOIN videos v
                        ON v.yt_video_id = chr.yt_video_id
                    WHERE chr.yt_channel_id = %s
                      AND r.started_at >= %s
                    GROUP BY r.id, r.started_at
                    ORDER BY r.started_at ASC
                    LIMIT %s
                    """,
                    (channel_id, cutoff, limit),
                )
                rows = cur.fetchall() or []

                data_points = []
                for row in rows:
                    rd = row["run_date"]
                    date_str = rd.isoformat() if isinstance(rd, (datetime, date_type)) else str(rd)
                    data_points.append({
                        "date": date_str,
                        "runId": row["run_id"],
                        "videosCount": int(row["videos_count"]),
                        "aiRelatedCount": int(row["ai_related_count"]),
                        "nonAiCount": int(row["non_ai_count"]),
                        "positiveCount": int(row["positive_count"]),
                        "totalViews": int(row["total_views"]),
                        "aiViews": int(row["ai_views"]),
                        "positiveViews": int(row["positive_views"]),
                        "aiRatio": float(row["ai_ratio"]) if row["ai_ratio"] is not None else 0.0,
                    })

                # Determine actual period bounds from the data
                if data_points:
                    period_from = data_points[0]["date"]
                    period_to = data_points[-1]["date"]
                else:
                    period_from = cutoff.date().isoformat()
                    period_to = datetime.now(timezone.utc).date().isoformat()

                return {
                    "channelId": channel_id,
                    "channelName": channel_row["name"],
                    "period": {
                        "from": period_from,
                        "to": period_to,
                    },
                    "dataPoints": data_points,
                    "totalDataPoints": len(data_points),
                }

    except psycopg.Error as e:
        logger.exception(f"Database error fetching trends for channel {channel_id}: {e}")
        raise HTTPException(status_code=500, detail="Database error")


@router.get("/test")
async def test_endpoint():
    """Test endpoint to verify the module is working"""
    return {
        "message": "Channel History API is working",
        "endpoints": [
            "POST /channel-history/collect - Run collection synchronously",
            "POST /channel-history/collect-async - Run collection in background",
            "GET /channel-history/metrics/{run_id} - Get metrics from specific run",
            "GET /channel-history/runs - List recent collection runs",
            "GET /channel-history/trends/{channel_id} - Get per-channel history trends time-series"
        ]
    }
