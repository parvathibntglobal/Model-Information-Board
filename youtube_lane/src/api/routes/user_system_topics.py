"""
User System Topics API Router — Browse system topics and their videos.
"""
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from psycopg.rows import dict_row

from src.api.utils import API_PREFIX, get_db_connection, require_auth
from src.auth_service import AuthenticatedUser
from src.api.models.system_topics import (
    ArticleItem,
    ArticleListResponse,
    SystemTopicItem,
    SystemTopicListResponse,
)

router = APIRouter(
    prefix=f"{API_PREFIX}/user-app/system-topics",
    tags=["user-app.system-topics"],
)
logger = logging.getLogger("user_system_topics.routes")


# ── Endpoints ──────────────────────────────────────────────────


@router.get(
    "/",
    summary="List active system topics for filter chips",
    response_model=SystemTopicListResponse,
)
def list_system_topics(user: AuthenticatedUser = Depends(require_auth)):
    """Return all active system topics ordered by sort_order."""
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT id, name, slug, description, icon, sort_order,
                       time_sensitive, freshness_days
                FROM system_topics
                WHERE active = TRUE
                ORDER BY sort_order
                """
            )
            rows = cur.fetchall() or []

        items = [
            SystemTopicItem(
                id=r["id"],
                name=r["name"],
                slug=r["slug"],
                description=r.get("description"),
                icon=r.get("icon"),
                sort_order=r.get("sort_order", 0),
                active=True,
                time_sensitive=bool(r.get("time_sensitive", False)),
                freshness_days=r.get("freshness_days", 90),
            )
            for r in rows
        ]
        return SystemTopicListResponse(items=items)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to list system topics: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "Database error listing system topics"},
        )
    finally:
        try:
            conn.close()
        except Exception:
            pass


@router.get(
    "/{slug}/videos",
    summary="List videos under a system topic",
    response_model=ArticleListResponse,
)
def list_system_topic_videos(
    slug: str,
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    user: AuthenticatedUser = Depends(require_auth),
):
    """
    Return videos mapped to a system topic identified by slug.

    When the system topic is time-sensitive, only videos published within
    the configured freshness_days window are returned.
    """
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            # Resolve system topic by slug
            cur.execute(
                """
                SELECT id, name, slug, time_sensitive, freshness_days
                FROM system_topics
                WHERE slug = %s AND active = TRUE
                LIMIT 1
                """,
                (slug,),
            )
            topic_row = cur.fetchone()
            if not topic_row:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"error": f"System topic '{slug}' not found"},
                )

            system_topic_id = topic_row["id"]
            system_topic_name = topic_row["name"]
            time_sensitive = bool(topic_row.get("time_sensitive", False))
            freshness_days = int(topic_row.get("freshness_days", 90))

            # Build query with optional freshness filter
            base_sql = """
                SELECT v.yt_video_id,
                       v.title,
                       v.published_at,
                       v.thumbnail_url,
                       vt.summary,
                       vt.key_insights,
                       m.confidence
                FROM video_system_topic_mappings m
                JOIN videos v ON v.yt_video_id = m.yt_video_id
                LEFT JOIN video_texts vt ON vt.yt_video_id = v.yt_video_id
                WHERE m.system_topic_id = %s
            """
            params: list = [system_topic_id]

            if time_sensitive:
                base_sql += " AND v.published_at >= NOW() - INTERVAL '%s days'"
                params.append(freshness_days)

            # Count total matching rows
            count_sql = f"SELECT COUNT(*) AS cnt FROM ({base_sql}) sub"
            cur.execute(count_sql, params)
            total = (cur.fetchone() or {}).get("cnt", 0)

            # Fetch paginated results
            base_sql += " ORDER BY v.published_at DESC LIMIT %s OFFSET %s"
            params.extend([limit, offset])
            cur.execute(base_sql, params)
            rows = cur.fetchall() or []

        items = []
        for r in rows:
            published_at = r.get("published_at")
            if published_at is not None:
                published_at = str(published_at)

            key_insights = r.get("key_insights")
            if key_insights and not isinstance(key_insights, list):
                key_insights = None

            items.append(
                ArticleItem(
                    yt_video_id=r["yt_video_id"],
                    title=r.get("title") or "",
                    published_at=published_at,
                    thumbnail_url=r.get("thumbnail_url"),
                    summary=r.get("summary"),
                    key_insights=key_insights,
                    confidence=float(r.get("confidence", 0)),
                )
            )

        return ArticleListResponse(ok=True, items=items, total=total)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to list videos for system topic '%s': %s", slug, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "Database error listing system topic videos"},
        )
    finally:
        try:
            conn.close()
        except Exception:
            pass
