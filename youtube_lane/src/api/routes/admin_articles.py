"""
Admin Articles Router
======================
CRUD endpoints for managing video articles.

Endpoints:
  GET    /api/v1/admin/articles                              List all articles (with filters)
  GET    /api/v1/admin/articles/{article_id}                  Get single article
  POST   /api/v1/admin/articles                              Create an article
  POST   /api/v1/admin/articles/generate/{yt_video_id}       Generate article via LLM (requires transcription)
  PATCH  /api/v1/admin/articles/{article_id}                  Update an article
  DELETE /api/v1/admin/articles/{article_id}                  Delete an article
"""

import json
import logging
from datetime import date
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from psycopg.rows import dict_row

from src.api.utils import API_PREFIX, get_db_connection, require_auth
from src.auth_service import AuthenticatedUser
from src.api.models.admin_articles import (
    AdminArticleItem,
    AdminArticleListResponse,
    AdminArticleCreateRequest,
    AdminArticleUpdateRequest,
)

router = APIRouter(prefix=f"{API_PREFIX}/admin/articles", tags=["admin.articles"])
logger = logging.getLogger("yt.api.admin.articles")


# ---------------------------------------------------------------------------
# Auth helper
# ---------------------------------------------------------------------------

def _require_admin(user: AuthenticatedUser) -> None:
    role = (user.role or "").lower() if user else ""
    if role not in {"admin", "super_admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"error": "Admin privileges required"})


# ---------------------------------------------------------------------------
# Row → model helper
# ---------------------------------------------------------------------------

def _parse_jsonb(val, default):
    if val is None:
        return default
    if isinstance(val, (list, dict)):
        return val
    if isinstance(val, str):
        try:
            return json.loads(val)
        except Exception:
            return default
    return default


def _row_to_article(row: dict) -> AdminArticleItem:
    smap = _parse_jsonb(row.get("speaker_map"), {})
    return AdminArticleItem(
        article_id=row["article_id"],
        yt_video_id=row["yt_video_id"],
        title=row["title"],
        summary=row.get("summary") or "",
        body=row.get("body", ""),
        key_takeaways=_parse_jsonb(row.get("key_takeaways"), []),
        tags=_parse_jsonb(row.get("tags"), []),
        speakers=_parse_jsonb(row.get("speakers"), []),
        speaker_map=smap,
        status=row.get("status", "completed"),
        channel_name=row.get("channel_name"),
        published_at=row.get("published_at"),
        created_at=row.get("created_at"),
        updated_at=row.get("updated_at"),
    )


# ---------------------------------------------------------------------------
# 1. GET / — List articles
# ---------------------------------------------------------------------------

@router.get("", response_model=AdminArticleListResponse)
def list_articles(
    status_filter: Optional[str] = Query(None, alias="status", description="Filter by status: completed, pending, failed"),
    search: Optional[str] = Query(None, description="Keyword search in title"),
    speaker_id: Optional[int] = Query(None, description="Filter by speaker ID"),
    system_topic_id: Optional[int] = Query(None, description="Filter by system topic ID"),
    category_id: Optional[int] = Query(None, description="Filter by feed category ID"),
    from_date: Optional[date] = Query(None, description="Articles for videos published on or after this date"),
    to_date: Optional[date] = Query(None, description="Articles for videos published on or before this date"),
    limit: int = Query(20, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: AuthenticatedUser = Depends(require_auth),
):
    _require_admin(current_user)
    conn = get_db_connection()
    try:
        where = ["1=1"]
        joins: list[str] = []
        params: list = []

        if status_filter:
            where.append("va.status = %s")
            params.append(status_filter)

        if search:
            where.append("va.title ILIKE %s")
            params.append(f"%{search.strip()}%")

        if speaker_id is not None:
            joins.append(
                "JOIN video_speaker_assignments vsa ON vsa.yt_video_id = va.yt_video_id"
            )
            where.append("vsa.speaker_id = %s")
            params.append(speaker_id)

        if system_topic_id is not None:
            joins.append(
                "JOIN video_system_topic_mappings vstm ON vstm.yt_video_id = va.yt_video_id"
            )
            where.append("vstm.system_topic_id = %s")
            params.append(system_topic_id)

        if category_id is not None:
            joins.append(
                "JOIN topics t_cat ON t_cat.source_id = va.yt_video_id AND t_cat.source = 'youtube'"
            )
            joins.append(
                "JOIN topic_categories tc ON tc.topic_id = t_cat.topic_id"
            )
            where.append("tc.category_id = %s")
            params.append(category_id)

        if from_date:
            where.append("v.published_at >= %s")
            params.append(from_date)

        if to_date:
            where.append("v.published_at < (%s::date + INTERVAL '1 day')")
            params.append(to_date)

        where_clause = " AND ".join(where)
        join_clause = "\n                ".join(joins)

        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                f"""
                SELECT COUNT(DISTINCT va.article_id) AS total
                FROM video_articles va
                JOIN videos v ON v.yt_video_id = va.yt_video_id
                {join_clause}
                WHERE {where_clause}
                """,
                params,
            )
            total = cur.fetchone()["total"]

            cur.execute(
                f"""
                SELECT DISTINCT ON (va.article_id)
                    va.*, c.name AS channel_name, v.published_at
                FROM video_articles va
                JOIN videos v ON v.yt_video_id = va.yt_video_id
                LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
                {join_clause}
                WHERE {where_clause}
                ORDER BY va.article_id, va.created_at DESC
                """,
                params,
            )
            all_rows = cur.fetchall()

        # Apply offset/limit in Python after DISTINCT ON (Postgres requires ORDER BY
        # to start with the DISTINCT ON column)
        paged_rows = all_rows[offset: offset + limit]

        return AdminArticleListResponse(
            items=[_row_to_article(r) for r in paged_rows],
            total=total,
            limit=limit,
            offset=offset,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("list_articles: %s", exc)
        raise HTTPException(status_code=500, detail={"error": str(exc)})
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 2. GET /{article_id} — Single article
# ---------------------------------------------------------------------------

@router.get("/{article_id}")
def get_article(
    article_id: int,
    current_user: AuthenticatedUser = Depends(require_auth),
):
    _require_admin(current_user)
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT va.*, c.name AS channel_name, v.published_at
                FROM video_articles va
                JOIN videos v ON v.yt_video_id = va.yt_video_id
                LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
                WHERE va.article_id = %s
                """,
                (article_id,),
            )
            row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "Article not found"})
        return {"ok": True, "item": _row_to_article(row)}
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("get_article: %s", exc)
        raise HTTPException(status_code=500, detail={"error": str(exc)})
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 3. POST / — Create article
# ---------------------------------------------------------------------------

@router.post("", status_code=status.HTTP_201_CREATED)
def create_article(
    req: AdminArticleCreateRequest,
    current_user: AuthenticatedUser = Depends(require_auth),
):
    _require_admin(current_user)
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            # Check video exists
            cur.execute("SELECT yt_video_id FROM videos WHERE yt_video_id = %s", (req.yt_video_id,))
            if not cur.fetchone():
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": f"Video {req.yt_video_id} not found"})

            cur.execute(
                """
                INSERT INTO video_articles (yt_video_id, title, body, speaker_map, status, updated_at)
                VALUES (%s, %s, %s, %s, %s, NOW())
                ON CONFLICT (yt_video_id) DO UPDATE
                    SET title = EXCLUDED.title, body = EXCLUDED.body,
                        speaker_map = EXCLUDED.speaker_map, status = EXCLUDED.status,
                        updated_at = NOW()
                RETURNING *
                """,
                (req.yt_video_id, req.title, req.body, json.dumps(req.speaker_map), req.status),
            )
            row = cur.fetchone()
        conn.commit()
        return {"ok": True, "item": _row_to_article(row)}
    except HTTPException:
        raise
    except Exception as exc:
        conn.rollback()
        logger.exception("create_article: %s", exc)
        raise HTTPException(status_code=500, detail={"error": str(exc)})
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 3b. POST /generate/{yt_video_id} — Generate article via LLM
# ---------------------------------------------------------------------------

@router.post(
    "/generate/{yt_video_id}",
    summary="Generate article from video transcription",
    description="Triggers LLM article generation for a video. Requires transcription (merged_text) to exist.",
)
async def generate_article(
    yt_video_id: str,
    refresh: bool = Query(False, description="Re-generate even if article already exists"),
    background_tasks: BackgroundTasks = BackgroundTasks(),
    current_user: AuthenticatedUser = Depends(require_auth),
):
    _require_admin(current_user)
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            # Check video exists
            cur.execute("SELECT yt_video_id FROM videos WHERE yt_video_id = %s", (yt_video_id,))
            if not cur.fetchone():
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"error": f"Video {yt_video_id} not found"},
                )

            # Check transcription exists
            cur.execute(
                "SELECT yt_video_id FROM video_texts WHERE yt_video_id = %s AND merged_text IS NOT NULL AND merged_text != ''",
                (yt_video_id,),
            )
            if not cur.fetchone():
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail={"error": f"No transcription found for video {yt_video_id}. Transcription must exist before generating an article."},
                )

            # Check if article already exists (unless refresh)
            if not refresh:
                cur.execute(
                    "SELECT article_id FROM video_articles WHERE yt_video_id = %s AND status = 'completed'",
                    (yt_video_id,),
                )
                existing = cur.fetchone()
                if existing:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={"error": f"Article already exists (article_id={existing['article_id']}). Use ?refresh=true to re-generate."},
                    )
    finally:
        conn.close()

    # Run generation in background
    from src.agents.article_generation_agent import generate_article_for_video

    async def _run_generation():
        try:
            await generate_article_for_video(yt_video_id, refresh=refresh)
        except Exception as exc:
            logger.error("Background article generation failed for %s: %s", yt_video_id, exc)

    background_tasks.add_task(_run_generation)

    return {
        "ok": True,
        "message": f"Article generation started for video {yt_video_id}",
        "yt_video_id": yt_video_id,
        "refresh": refresh,
    }


# ---------------------------------------------------------------------------
# 4. PATCH /{article_id} — Update article
# ---------------------------------------------------------------------------

@router.patch("/{article_id}")
def update_article(
    article_id: int,
    req: AdminArticleUpdateRequest,
    current_user: AuthenticatedUser = Depends(require_auth),
):
    _require_admin(current_user)

    updates = req.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail={"error": "No fields to update"})

    set_parts: list[str] = []
    params: list = []
    for key, value in updates.items():
        if key == "speaker_map":
            set_parts.append("speaker_map = %s")
            params.append(json.dumps(value))
        else:
            set_parts.append(f"{key} = %s")
            params.append(value)

    set_parts.append("updated_at = NOW()")

    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                f"""
                UPDATE video_articles
                SET {', '.join(set_parts)}
                WHERE article_id = %s
                RETURNING *
                """,
                params + [article_id],
            )
            row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "Article not found"})
        conn.commit()
        return {"ok": True, "item": _row_to_article(row)}
    except HTTPException:
        raise
    except Exception as exc:
        conn.rollback()
        logger.exception("update_article: %s", exc)
        raise HTTPException(status_code=500, detail={"error": str(exc)})
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 5. DELETE /{article_id} — Delete article
# ---------------------------------------------------------------------------

@router.delete("/{article_id}")
def delete_article(
    article_id: int,
    current_user: AuthenticatedUser = Depends(require_auth),
):
    _require_admin(current_user)
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM video_articles WHERE article_id = %s RETURNING article_id",
                (article_id,),
            )
            row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "Article not found"})
        conn.commit()
        return {"ok": True, "message": f"Article {article_id} deleted"}
    except HTTPException:
        raise
    except Exception as exc:
        conn.rollback()
        logger.exception("delete_article: %s", exc)
        raise HTTPException(status_code=500, detail={"error": str(exc)})
    finally:
        conn.close()
