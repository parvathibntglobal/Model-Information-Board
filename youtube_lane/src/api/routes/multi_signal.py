"""
Multi-Signal Scoring API Routes

Provides endpoints to trigger and monitor the multi-signal importance scoring system.
Register this router in your FastAPI app to expose these endpoints.

Endpoints:
  POST /api/v1/multi-signal/run          Run scoring on unscored videos
  POST /api/v1/multi-signal/rescore      Re-score already scored videos
  GET  /api/v1/multi-signal/status       Get scoring stats
  GET  /api/v1/multi-signal/results      Get scored videos with breakdown

To register (add to your FastAPI app):
  from src.api.routes.multi_signal import router as multi_signal_router
  app.include_router(multi_signal_router)
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query, HTTPException
from pydantic import BaseModel

logger = logging.getLogger("yt.api.multi_signal")

router = APIRouter(prefix="/api/v1/multi-signal", tags=["multi-signal-scoring"])


# ---------------------------------------------------------------------------
# Auth dependency (reuse existing)
# ---------------------------------------------------------------------------

def _require_auth():
    """Reuse the existing auth dependency if available."""
    try:
        from src.api.utils import require_auth
        return Depends(require_auth)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------

class RunRequest(BaseModel):
    limit: int = 50
    status_filter: Optional[str] = None
    dry_run: bool = False


class RescoreRequest(BaseModel):
    limit: int = 500


# ---------------------------------------------------------------------------
# DB helper
# ---------------------------------------------------------------------------

def _get_conn():
    from src.db_pool import _get_bg_pool
    return _get_bg_pool().getconn()


def _put_conn(conn):
    from src.db_pool import _get_bg_pool
    _get_bg_pool().putconn(conn)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("/run")
def run_scoring(req: RunRequest):
    """
    Run multi-signal scoring on unscored videos.

    Body:
      limit: max videos to score (default 50)
      status_filter: only score this status (e.g., "NEW", "SKIPPED")
      dry_run: if true, compute but don't save to DB
    """
    os.environ["ENABLE_MULTI_SIGNAL_SCORING"] = "true"

    try:
        from src.agents.multi_signal_selection_agent import run_multi_signal_selection
        result = run_multi_signal_selection(
            limit=req.limit,
            status_filter=req.status_filter or None,
            dry_run=req.dry_run,
        )
        return result
    except Exception as exc:
        logger.exception("Multi-signal scoring failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/rescore")
def rescore_videos(req: RescoreRequest):
    """
    Re-score already scored videos (resets importance_score to NULL first).
    Useful after changing weights or prompt.
    """
    os.environ["ENABLE_MULTI_SIGNAL_SCORING"] = "true"

    try:
        from src.jobs.multi_signal_scoring_job import run_rescore_all
        result = run_rescore_all(limit=req.limit)
        return result
    except Exception as exc:
        logger.exception("Re-scoring failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/status")
def get_scoring_status():
    """
    Get current scoring statistics.

    Returns counts of scored vs unscored videos, avg importance, distribution.
    """
    conn = _get_conn()
    try:
        from psycopg.rows import dict_row
        with conn.cursor(row_factory=dict_row) as cur:
            # Total counts
            cur.execute("""
                SELECT
                    COUNT(*) AS total_videos,
                    COUNT(importance_score) AS scored,
                    COUNT(*) - COUNT(importance_score) AS unscored,
                    ROUND(AVG(importance_score), 1) AS avg_importance,
                    ROUND(AVG(virality_score), 1) AS avg_virality,
                    ROUND(AVG(user_interest_score), 1) AS avg_interest,
                    COUNT(CASE WHEN importance_score >= 40 THEN 1 END) AS would_select,
                    COUNT(CASE WHEN importance_score < 40 AND importance_score IS NOT NULL THEN 1 END) AS would_skip
                FROM videos
            """)
            stats = cur.fetchone()

            # Distribution by importance range
            cur.execute("""
                SELECT
                    CASE
                        WHEN importance_score >= 80 THEN '80-100 (excellent)'
                        WHEN importance_score >= 60 THEN '60-80 (high)'
                        WHEN importance_score >= 40 THEN '40-60 (selected)'
                        WHEN importance_score >= 20 THEN '20-40 (borderline)'
                        WHEN importance_score >= 0 THEN '0-20 (low)'
                        ELSE 'unscored'
                    END AS range,
                    COUNT(*) AS count
                FROM videos
                GROUP BY 1
                ORDER BY 1
            """)
            distribution = {r["range"]: r["count"] for r in cur.fetchall()}

            # Top 5 by importance
            cur.execute("""
                SELECT yt_video_id, title, importance_score, virality_score,
                       user_interest_score, status::text, engagement_tag
                FROM videos
                WHERE importance_score IS NOT NULL
                ORDER BY importance_score DESC
                LIMIT 5
            """)
            top_videos = [dict(r) for r in cur.fetchall()]

            return {
                "stats": dict(stats) if stats else {},
                "distribution": distribution,
                "top_videos": top_videos,
            }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    finally:
        _put_conn(conn)


@router.get("/results")
def get_scoring_results(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    min_score: float = Query(0, ge=0),
    status: Optional[str] = Query(None),
    sort: str = Query("importance_desc"),
):
    """
    Get scored videos with full breakdown.

    Query params:
      limit: max results (default 50)
      offset: pagination offset
      min_score: minimum importance_score
      status: filter by video status (SELECTED, SKIPPED, etc.)
      sort: importance_desc (default), importance_asc, virality_desc, interest_desc
    """
    conn = _get_conn()
    try:
        from psycopg.rows import dict_row
        with conn.cursor(row_factory=dict_row) as cur:
            where_clauses = ["importance_score IS NOT NULL"]
            params: list = []

            if min_score > 0:
                where_clauses.append("importance_score >= %s")
                params.append(min_score)

            if status:
                where_clauses.append("status::text = %s")
                params.append(status)

            where = " AND ".join(where_clauses)

            sort_map = {
                "importance_desc": "importance_score DESC",
                "importance_asc": "importance_score ASC",
                "virality_desc": "virality_score DESC NULLS LAST",
                "interest_desc": "user_interest_score DESC NULLS LAST",
            }
            order = sort_map.get(sort, "importance_score DESC")

            params.extend([limit, offset])

            cur.execute(f"""
                SELECT yt_video_id, title, status::text AS status,
                       importance_score, virality_score, user_interest_score,
                       importance_breakdown, engagement_tag, relevance_score,
                       reason, skip_reason, view_count, published_at,
                       feed_type
                FROM videos
                WHERE {where}
                ORDER BY {order}
                LIMIT %s OFFSET %s
            """, params)
            items = []
            for r in cur.fetchall():
                row = dict(r)
                # Parse JSONB breakdown
                bd = row.get("importance_breakdown")
                if isinstance(bd, str):
                    try:
                        row["importance_breakdown"] = json.loads(bd)
                    except Exception:
                        pass
                # Convert datetime
                if row.get("published_at"):
                    row["published_at"] = row["published_at"].isoformat()
                items.append(row)

            # Total count
            count_params = params[:-2]  # remove limit/offset
            cur.execute(f"SELECT COUNT(*) AS cnt FROM videos WHERE {where}", count_params)
            total = cur.fetchone()["cnt"]

            return {
                "items": items,
                "total": total,
                "limit": limit,
                "offset": offset,
            }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    finally:
        _put_conn(conn)
