import json
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from psycopg.rows import dict_row

from src.api.utils import API_PREFIX, get_db_connection, require_auth
from src.auth_service import AuthenticatedUser

router = APIRouter(prefix=f"{API_PREFIX}/admin/relevance-keywords", tags=["admin", "relevance_keywords"])
candidate_router = APIRouter(prefix=f"{API_PREFIX}/admin/candidate-keywords", tags=["admin", "relevance_keywords"])

ALLOWED_PRIORITY = {"primary", "secondary", "contextual", "negative"}
ALLOWED_SOURCE_SCOPE = {"all", "youtube_search", "home_feed", "rapidapi", "internal_db"}


def require_admin(user: AuthenticatedUser = Depends(require_auth)) -> AuthenticatedUser:
    try:
        role = (user.role or "").strip().lower()
    except Exception:
        role = ""
    user_id = ""
    try:
        user_id = str(getattr(user, "id", "") or "").strip()
    except Exception:
        user_id = ""
    if role not in {"admin", "super_admin"} and user_id != "legacy-admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"error": "Admin access required"})
    return user


def _serialize_row(row: Dict[str, Any]) -> Dict[str, Any]:
    aliases = row.get("aliases")
    if isinstance(aliases, str):
        try:
            aliases = json.loads(aliases)
        except Exception:
            aliases = []
    if not isinstance(aliases, list):
        aliases = []
    return {
        "id": int(row["id"]),
        "keyword": str(row["keyword"]),
        "category": str(row.get("category") or "AI"),
        "priorityType": str(row.get("priority_type")),
        "weight": float(row.get("weight") or 0.0),
        "targetDailyCount": int(row.get("target_daily_count") or 5),
        "sourceScope": str(row.get("source_scope") or "all"),
        "isActive": bool(row.get("is_active") if row.get("is_active") is not None else True),
        "lastTriggeredAt": row["last_triggered_at"].isoformat() if row.get("last_triggered_at") else None,
        "notes": row.get("notes"),
        "aliases": aliases,
        "language": str(row.get("language") or "en"),
        "totalVideosFound": int(row.get("total_videos_found") or 0),
        "totalSelected": int(row.get("total_selected") or 0),
        "totalSkipped": int(row.get("total_skipped") or 0),
        "createdAt": row["created_at"].isoformat() if row.get("created_at") else None,
    }


_FULL_COLUMNS = """
    id, keyword, category, priority_type, weight, target_daily_count,
    source_scope, is_active, last_triggered_at, notes, aliases, language,
    total_videos_found, total_selected, total_skipped, created_at
"""


@router.get("/changes")
def list_keyword_changes(
    action: Optional[str] = Query(None, description="promoted|demoted|deactivated"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    _: AuthenticatedUser = Depends(require_admin),
):
    """
    List recent automated keyword priority changes (promotions, demotions, deactivations)
    recorded by the weekly keyword_performance_cron D1 job.
    """
    allowed_actions = {"promoted", "demoted", "deactivated"}
    action_filter = action.strip().lower() if action else None
    if action_filter and action_filter not in allowed_actions:
        raise HTTPException(status_code=400, detail={"error": "action must be promoted|demoted|deactivated"})

    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            where = "WHERE action = %s" if action_filter else ""
            params: List[Any] = ([action_filter] if action_filter else []) + [limit, offset]
            cur.execute(
                f"""
                SELECT id, keyword_id, keyword, action, from_priority, to_priority, reason, changed_at
                FROM keyword_changes_log
                {where}
                ORDER BY changed_at DESC
                LIMIT %s OFFSET %s
                """,
                params,
            )
            rows = cur.fetchall() or []
            cur.execute(
                f"SELECT COUNT(*) AS total FROM keyword_changes_log {where}",
                [action_filter] if action_filter else [],
            )
            total = int((cur.fetchone() or {}).get("total") or 0)
        items = [
            {
                "id": int(r["id"]),
                "keywordId": r["keyword_id"],
                "keyword": str(r["keyword"]),
                "action": str(r["action"]),
                "fromPriority": r.get("from_priority"),
                "toPriority": r.get("to_priority"),
                "reason": r.get("reason"),
                "changedAt": r["changed_at"].isoformat() if r.get("changed_at") else None,
            }
            for r in rows
        ]
        return {"items": items, "total": total, "limit": limit, "offset": offset}
    finally:
        conn.close()


@router.post("/actions/promote-demote")
def run_promote_demote(
    _: AuthenticatedUser = Depends(require_admin),
):
    """
    Manually trigger D1: auto-promote high-velocity secondaries, demote low-yield
    primaries, and deactivate stale keywords. Results are written to keyword_changes_log.
    """
    try:
        from src.jobs.keyword_performance_cron import promote_demote_keywords as _run  # type: ignore
        result = _run()
        return result
    except Exception as exc:
        raise HTTPException(status_code=500, detail={"error": str(exc)})


@router.post("", status_code=status.HTTP_201_CREATED)
def create_keyword(
    payload: Dict[str, Any] = Body(...),
    _: AuthenticatedUser = Depends(require_admin),
):
    kw = str(payload.get("keyword") or "").strip()
    if not kw:
        raise HTTPException(status_code=400, detail={"error": "keyword is required"})
    category = str(payload.get("category") or "AI").strip() or "AI"
    prio = str(payload.get("priorityType") or "").strip().lower()
    if prio not in ALLOWED_PRIORITY:
        raise HTTPException(status_code=400, detail={"error": f"priorityType must be one of {sorted(ALLOWED_PRIORITY)}"})
    try:
        weight = float(payload.get("weight") if payload.get("weight") is not None else
                       (3.0 if prio == "primary" else 2.0 if prio == "secondary" else 1.5 if prio == "contextual" else -2.0))
    except Exception:
        weight = 1.0
    try:
        target = int(payload.get("targetDailyCount") if payload.get("targetDailyCount") is not None else 5)
        if target < 1:
            target = 1
    except Exception:
        target = 5
    scope = str(payload.get("sourceScope") or "all").strip().lower()
    if scope not in ALLOWED_SOURCE_SCOPE:
        scope = "all"
    is_active = bool(payload.get("isActive") if payload.get("isActive") is not None else True)
    notes = payload.get("notes")
    notes_val = str(notes).strip() or None if notes else None
    lang = str(payload.get("language") or "en").strip()[:5] or "en"
    aliases_raw = payload.get("aliases") or []
    aliases_val = json.dumps([str(a).strip() for a in aliases_raw if a]) if isinstance(aliases_raw, list) else "[]"

    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT id FROM relevance_keywords WHERE LOWER(keyword) = LOWER(%s) LIMIT 1", (kw,))
            exists = cur.fetchone()
            if exists:
                raise HTTPException(status_code=409, detail={"error": "Keyword already exists", "id": int(exists["id"])})
            cur.execute(
                f"""
                INSERT INTO relevance_keywords
                    (keyword, category, priority_type, weight, target_daily_count,
                     source_scope, is_active, notes, aliases, language)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s)
                RETURNING {_FULL_COLUMNS}
                """,
                (kw, category, prio, weight, target, scope, is_active, notes_val, aliases_val, lang),
            )
            row = cur.fetchone()
            conn.commit()
        return {"item": _serialize_row(row)}
    finally:
        conn.close()


@router.get("")
def list_keywords(
    category: Optional[str] = Query(None, description="Filter by category (e.g., AI)"),
    priorityType: Optional[str] = Query(None, description="primary|secondary|contextual|negative"),
    sourceScope: Optional[str] = Query(None, description="all|youtube_search|home_feed|rapidapi|internal_db"),
    isActive: Optional[bool] = Query(None, description="Filter by active status"),
    q: Optional[str] = Query(None, description="Search substring in keyword"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    _: AuthenticatedUser = Depends(require_admin),
):
    prio = (priorityType or "").strip().lower() if priorityType else None
    if prio and prio not in ALLOWED_PRIORITY:
        raise HTTPException(status_code=400, detail={"error": f"Invalid priorityType; expected {sorted(ALLOWED_PRIORITY)}"})
    scope = (sourceScope or "").strip().lower() if sourceScope else None
    if scope and scope not in ALLOWED_SOURCE_SCOPE:
        raise HTTPException(status_code=400, detail={"error": f"Invalid sourceScope; expected {sorted(ALLOWED_SOURCE_SCOPE)}"})

    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            where = []
            params: List[Any] = []
            if category:
                where.append("category = %s")
                params.append(category)
            if prio:
                where.append("priority_type = %s")
                params.append(prio)
            if scope:
                where.append("source_scope = %s")
                params.append(scope)
            if isActive is not None:
                where.append("is_active = %s")
                params.append(isActive)
            if q:
                where.append("keyword ILIKE %s")
                params.append(f"%{q}%")
            where_sql = ("WHERE " + " AND ".join(where)) if where else ""

            cur.execute(f"SELECT COUNT(*) AS total FROM relevance_keywords {where_sql}", params)
            total = int((cur.fetchone() or {}).get("total") or 0)

            cur.execute(
                f"""
                SELECT {_FULL_COLUMNS}
                FROM relevance_keywords
                {where_sql}
                ORDER BY weight DESC, keyword ASC, id ASC
                LIMIT %s OFFSET %s
                """,
                [*params, limit, offset],
            )
            rows = cur.fetchall() or []

        return {
            "items": [_serialize_row(r) for r in rows],
            "totalCount": total,
            "pagination": {"limit": limit, "offset": offset},
        }
    finally:
        conn.close()


@router.get("/{keywordId}")
def get_keyword(
    keywordId: int,
    _: AuthenticatedUser = Depends(require_admin),
):
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(f"SELECT {_FULL_COLUMNS} FROM relevance_keywords WHERE id = %s", (keywordId,))
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail={"error": "Keyword not found"})
        return {"item": _serialize_row(row)}
    finally:
        conn.close()


@router.patch("/{keywordId}")
def update_keyword(
    keywordId: int,
    payload: Dict[str, Any] = Body(...),
    _: AuthenticatedUser = Depends(require_admin),
):
    fields: List[str] = []
    values: List[Any] = []

    if "keyword" in payload:
        kw = str(payload.get("keyword") or "").strip()
        if not kw:
            raise HTTPException(status_code=400, detail={"error": "keyword cannot be empty"})
        fields.append("keyword = %s")
        values.append(kw)

    if "category" in payload:
        cat = str(payload.get("category") or "").strip() or "AI"
        fields.append("category = %s")
        values.append(cat)

    if "priorityType" in payload:
        prio = str(payload.get("priorityType") or "").strip().lower()
        if prio not in ALLOWED_PRIORITY:
            raise HTTPException(status_code=400, detail={"error": f"priorityType must be one of {sorted(ALLOWED_PRIORITY)}"})
        fields.append("priority_type = %s")
        values.append(prio)

    if "weight" in payload:
        try:
            w = float(payload.get("weight"))
        except Exception:
            raise HTTPException(status_code=400, detail={"error": "weight must be numeric"})
        fields.append("weight = %s")
        values.append(w)

    if "targetDailyCount" in payload:
        try:
            tdc = int(payload.get("targetDailyCount"))
            if tdc < 1:
                raise ValueError("targetDailyCount must be >= 1")
        except Exception:
            raise HTTPException(status_code=400, detail={"error": "targetDailyCount must be integer >= 1"})
        fields.append("target_daily_count = %s")
        values.append(tdc)

    if "sourceScope" in payload:
        sc = str(payload.get("sourceScope") or "all").strip().lower()
        if sc not in ALLOWED_SOURCE_SCOPE:
            raise HTTPException(status_code=400, detail={"error": f"sourceScope must be one of {sorted(ALLOWED_SOURCE_SCOPE)}"})
        fields.append("source_scope = %s")
        values.append(sc)

    if "isActive" in payload:
        fields.append("is_active = %s")
        values.append(bool(payload.get("isActive")))

    if "notes" in payload:
        n = payload.get("notes")
        fields.append("notes = %s")
        values.append(str(n).strip() or None if n else None)

    if "aliases" in payload:
        raw = payload.get("aliases") or []
        if not isinstance(raw, list):
            raise HTTPException(status_code=400, detail={"error": "aliases must be a list"})
        fields.append("aliases = %s::jsonb")
        values.append(json.dumps([str(a).strip() for a in raw if a]))

    if "language" in payload:
        lg = str(payload.get("language") or "en").strip()[:5] or "en"
        fields.append("language = %s")
        values.append(lg)

    if not fields:
        raise HTTPException(status_code=400, detail={"error": "No updatable fields provided"})

    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            if any(f.startswith("keyword = ") for f in fields):
                new_kw = values[fields.index("keyword = %s")]
                cur.execute("SELECT id FROM relevance_keywords WHERE LOWER(keyword) = LOWER(%s) AND id <> %s LIMIT 1", (new_kw, keywordId))
                dup = cur.fetchone()
                if dup:
                    raise HTTPException(status_code=409, detail={"error": "Keyword already exists", "id": int(dup["id"])})
            set_sql = ", ".join(fields)
            values.append(keywordId)
            cur.execute(
                f"""
                UPDATE relevance_keywords
                SET {set_sql}
                WHERE id = %s
                RETURNING {_FULL_COLUMNS}
                """,
                values,
            )
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail={"error": "Keyword not found"})
            conn.commit()
        return {"item": _serialize_row(row)}
    finally:
        conn.close()


@router.delete("/{keywordId}")
def delete_keyword(
    keywordId: int,
    _: AuthenticatedUser = Depends(require_admin),
):
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("DELETE FROM relevance_keywords WHERE id = %s RETURNING id", (keywordId,))
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail={"error": "Keyword not found"})
            conn.commit()
        return {"ok": True, "deleted": int(row["id"])}
    finally:
        conn.close()


# ── Content discovery for relevance keywords ─────────────────────────────────

def _load_keyword_with_aliases(keyword_id: int, conn) -> Dict[str, Any]:
    """Load a relevance keyword row and return keyword + alias terms list."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "SELECT id, keyword, aliases FROM relevance_keywords WHERE id = %s",
            (keyword_id,),
        )
        row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail={"error": "Keyword not found"})
    aliases = row.get("aliases") or []
    if isinstance(aliases, str):
        try:
            aliases = json.loads(aliases)
        except Exception:
            aliases = []
    terms = [str(row["keyword"]).lower().strip()]
    for a in aliases:
        t = str(a).lower().strip()
        if t and t not in terms:
            terms.append(t)
    return {"id": int(row["id"]), "keyword": str(row["keyword"]), "terms": terms}


def _serialize_content_row(row: Dict[str, Any]) -> Dict[str, Any]:
    """Serialise a joined segment/topic/video row for API output."""
    return {
        "segmentId": row.get("segment_id"),
        "topicId": row.get("topic_id"),
        "ytVideoId": str(row.get("yt_video_id") or ""),
        "videoTitle": str(row.get("video_title") or ""),
        "channelName": str(row.get("channel_name") or ""),
        "channelScore": float(row["total_score"]) if row.get("total_score") is not None else None,
        "trustTag": str(row.get("trust_tag") or ""),
        "publishedAt": row["published_at"].isoformat() if row.get("published_at") else None,
        "topicTitle": str(row.get("topic_title") or ""),
        "topicSummary": str(row.get("topic_summary") or ""),
        "transcription": str(row.get("transcription") or ""),
        "startTime": str(row.get("start_time") or ""),
        "endTime": str(row.get("end_time") or ""),
        "keyInsights": row.get("key_insights") or [],
        "videoEntities": row.get("video_entities") or [],
        "keywordHits": row.get("keyword_hits") or [],
    }


@router.get("/{keywordId}/content")
def get_keyword_content(
    keywordId: int,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    _: AuthenticatedUser = Depends(require_admin),
):
    """
    Get all videos, topics, and transcribed segments where this keyword was found.

    Uses the pre-computed keyword_hits JSONB index on video_topic_segments (populated
    by keyword_hits_cron). Falls back to ILIKE search for keywords without indexed hits.

    Returns segments joined with topics, videos, channels, channel_scores, and video_texts.
    """
    conn = get_db_connection()
    try:
        kw_info = _load_keyword_with_aliases(keywordId, conn)
        keyword_id_int = kw_info["id"]
        terms = kw_info["terms"]

        with conn.cursor(row_factory=dict_row) as cur:
            # Primary: use GIN-indexed keyword_hits (fast, pre-computed)
            cur.execute(
                """
                SELECT
                    vts.segment_id,
                    vts.topic_id,
                    v.yt_video_id,
                    v.title          AS video_title,
                    v.published_at,
                    c.name           AS channel_name,
                    c.trust_tag,
                    cs.total_score,
                    t.title          AS topic_title,
                    t.summary        AS topic_summary,
                    vts.transcription,
                    vts.start_time,
                    vts.end_time,
                    vts.keyword_hits,
                    vt.key_insights,
                    vt.video_entities
                FROM video_topic_segments vts
                JOIN topics t        ON t.topic_id = vts.topic_id
                JOIN videos v        ON v.yt_video_id = t.source_id
                LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
                LEFT JOIN channel_scores cs ON cs.yt_channel_id = v.yt_channel_id
                LEFT JOIN video_texts vt    ON vt.yt_video_id = v.yt_video_id
                WHERE vts.keyword_hits @> %s::jsonb
                ORDER BY COALESCE(cs.total_score, 0) DESC,
                         v.published_at DESC NULLS LAST
                LIMIT %s OFFSET %s
                """,
                (json.dumps([{"keyword_id": keyword_id_int}]), limit, offset),
            )
            rows = cur.fetchall() or []

            # Count
            cur.execute(
                """
                SELECT COUNT(*) AS total
                FROM video_topic_segments vts
                WHERE vts.keyword_hits @> %s::jsonb
                """,
                (json.dumps([{"keyword_id": keyword_id_int}]),),
            )
            total = int((cur.fetchone() or {}).get("total") or 0)

            # If no indexed hits found, fall back to ILIKE on transcription + topic title
            if total == 0 and terms:
                ilike_conditions = " OR ".join(
                    ["vts.transcription ILIKE %s", "t.title ILIKE %s"] * len(terms)
                )
                ilike_params = []
                for t in terms:
                    ilike_params.extend([f"%{t}%", f"%{t}%"])

                cur.execute(
                    f"""
                    SELECT
                        vts.segment_id,
                        vts.topic_id,
                        v.yt_video_id,
                        v.title          AS video_title,
                        v.published_at,
                        c.name           AS channel_name,
                        c.trust_tag,
                        cs.total_score,
                        t.title          AS topic_title,
                        t.summary        AS topic_summary,
                        vts.transcription,
                        vts.start_time,
                        vts.end_time,
                        vts.keyword_hits,
                        vt.key_insights,
                        vt.video_entities
                    FROM video_topic_segments vts
                    JOIN topics t        ON t.topic_id = vts.topic_id
                    JOIN videos v        ON v.yt_video_id = t.source_id
                    LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
                    LEFT JOIN channel_scores cs ON cs.yt_channel_id = v.yt_channel_id
                    LEFT JOIN video_texts vt    ON vt.yt_video_id = v.yt_video_id
                    WHERE {ilike_conditions}
                    ORDER BY COALESCE(cs.total_score, 0) DESC,
                             v.published_at DESC NULLS LAST
                    LIMIT %s OFFSET %s
                    """,
                    [*ilike_params, limit, offset],
                )
                rows = cur.fetchall() or []

                cur.execute(
                    f"""
                    SELECT COUNT(*) AS total
                    FROM video_topic_segments vts
                    JOIN topics t ON t.topic_id = vts.topic_id
                    WHERE {ilike_conditions}
                    """,
                    ilike_params,
                )
                total = int((cur.fetchone() or {}).get("total") or 0)

        items = [_serialize_content_row(dict(r)) for r in rows]

        # Aggregate unique videos and topics from results
        video_ids = list(dict.fromkeys(i["ytVideoId"] for i in items if i["ytVideoId"]))
        topic_ids = list(dict.fromkeys(i["topicId"] for i in items if i["topicId"]))

        return {
            "keyword": kw_info["keyword"],
            "terms": kw_info["terms"],
            "items": items,
            "totalSegments": total,
            "uniqueVideos": len(video_ids),
            "uniqueTopics": len(topic_ids),
            "pagination": {"limit": limit, "offset": offset},
        }
    finally:
        conn.close()


@router.get("/{keywordId}/videos")
def get_keyword_videos(
    keywordId: int,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    _: AuthenticatedUser = Depends(require_admin),
):
    """
    Get distinct videos where this keyword appears, with hit count per video.

    Uses keyword_hits JSONB index. Each video includes: segment count,
    channel info, channel score, published date, key insights, and entities.
    """
    conn = get_db_connection()
    try:
        kw_info = _load_keyword_with_aliases(keywordId, conn)
        keyword_id_int = kw_info["id"]
        terms = kw_info["terms"]

        with conn.cursor(row_factory=dict_row) as cur:
            # Try indexed path first
            cur.execute(
                """
                SELECT
                    v.yt_video_id,
                    v.title          AS video_title,
                    v.published_at,
                    c.name           AS channel_name,
                    c.trust_tag,
                    cs.total_score,
                    vt.key_insights,
                    vt.video_entities,
                    COUNT(vts.segment_id) AS segment_count
                FROM video_topic_segments vts
                JOIN topics t        ON t.topic_id = vts.topic_id
                JOIN videos v        ON v.yt_video_id = t.source_id
                LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
                LEFT JOIN channel_scores cs ON cs.yt_channel_id = v.yt_channel_id
                LEFT JOIN video_texts vt    ON vt.yt_video_id = v.yt_video_id
                WHERE vts.keyword_hits @> %s::jsonb
                GROUP BY v.yt_video_id, v.title, v.published_at,
                         c.name, c.trust_tag, cs.total_score,
                         vt.key_insights, vt.video_entities
                ORDER BY COALESCE(cs.total_score, 0) DESC,
                         v.published_at DESC NULLS LAST
                LIMIT %s OFFSET %s
                """,
                (json.dumps([{"keyword_id": keyword_id_int}]), limit, offset),
            )
            rows = cur.fetchall() or []

            # Count distinct videos
            cur.execute(
                """
                SELECT COUNT(DISTINCT t.source_id) AS total
                FROM video_topic_segments vts
                JOIN topics t ON t.topic_id = vts.topic_id
                WHERE vts.keyword_hits @> %s::jsonb
                """,
                (json.dumps([{"keyword_id": keyword_id_int}]),),
            )
            total = int((cur.fetchone() or {}).get("total") or 0)

            # Fallback to ILIKE if no indexed hits
            if total == 0 and terms:
                ilike_conditions = " OR ".join(
                    ["vts.transcription ILIKE %s"] * len(terms)
                )
                ilike_params = [f"%{t}%" for t in terms]

                cur.execute(
                    f"""
                    SELECT
                        v.yt_video_id,
                        v.title          AS video_title,
                        v.published_at,
                        c.name           AS channel_name,
                        c.trust_tag,
                        cs.total_score,
                        vt.key_insights,
                        vt.video_entities,
                        COUNT(vts.segment_id) AS segment_count
                    FROM video_topic_segments vts
                    JOIN topics t        ON t.topic_id = vts.topic_id
                    JOIN videos v        ON v.yt_video_id = t.source_id
                    LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
                    LEFT JOIN channel_scores cs ON cs.yt_channel_id = v.yt_channel_id
                    LEFT JOIN video_texts vt    ON vt.yt_video_id = v.yt_video_id
                    WHERE {ilike_conditions}
                    GROUP BY v.yt_video_id, v.title, v.published_at,
                             c.name, c.trust_tag, cs.total_score,
                             vt.key_insights, vt.video_entities
                    ORDER BY COALESCE(cs.total_score, 0) DESC,
                             v.published_at DESC NULLS LAST
                    LIMIT %s OFFSET %s
                    """,
                    [*ilike_params, limit, offset],
                )
                rows = cur.fetchall() or []

                cur.execute(
                    f"""
                    SELECT COUNT(DISTINCT t.source_id) AS total
                    FROM video_topic_segments vts
                    JOIN topics t ON t.topic_id = vts.topic_id
                    WHERE {ilike_conditions}
                    """,
                    ilike_params,
                )
                total = int((cur.fetchone() or {}).get("total") or 0)

        items = [
            {
                "ytVideoId": str(r.get("yt_video_id") or ""),
                "videoTitle": str(r.get("video_title") or ""),
                "publishedAt": r["published_at"].isoformat() if r.get("published_at") else None,
                "channelName": str(r.get("channel_name") or ""),
                "trustTag": str(r.get("trust_tag") or ""),
                "channelScore": float(r["total_score"]) if r.get("total_score") is not None else None,
                "keyInsights": r.get("key_insights") or [],
                "videoEntities": r.get("video_entities") or [],
                "segmentCount": int(r.get("segment_count") or 0),
            }
            for r in rows
        ]
        return {
            "keyword": kw_info["keyword"],
            "terms": kw_info["terms"],
            "items": items,
            "totalVideos": total,
            "pagination": {"limit": limit, "offset": offset},
        }
    finally:
        conn.close()


@router.get("/{keywordId}/topics")
def get_keyword_topics(
    keywordId: int,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    _: AuthenticatedUser = Depends(require_admin),
):
    """
    Get distinct topics where this keyword appears, with segment count per topic.

    Each topic includes: title, summary, parent video info, channel info.
    """
    conn = get_db_connection()
    try:
        kw_info = _load_keyword_with_aliases(keywordId, conn)
        keyword_id_int = kw_info["id"]
        terms = kw_info["terms"]

        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT
                    t.topic_id,
                    t.title          AS topic_title,
                    t.summary        AS topic_summary,
                    v.yt_video_id,
                    v.title          AS video_title,
                    v.published_at,
                    c.name           AS channel_name,
                    c.trust_tag,
                    cs.total_score,
                    COUNT(vts.segment_id) AS segment_count
                FROM video_topic_segments vts
                JOIN topics t        ON t.topic_id = vts.topic_id
                JOIN videos v        ON v.yt_video_id = t.source_id
                LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
                LEFT JOIN channel_scores cs ON cs.yt_channel_id = v.yt_channel_id
                WHERE vts.keyword_hits @> %s::jsonb
                GROUP BY t.topic_id, t.title, t.summary,
                         v.yt_video_id, v.title, v.published_at,
                         c.name, c.trust_tag, cs.total_score
                ORDER BY COALESCE(cs.total_score, 0) DESC,
                         v.published_at DESC NULLS LAST
                LIMIT %s OFFSET %s
                """,
                (json.dumps([{"keyword_id": keyword_id_int}]), limit, offset),
            )
            rows = cur.fetchall() or []

            cur.execute(
                """
                SELECT COUNT(DISTINCT vts.topic_id) AS total
                FROM video_topic_segments vts
                WHERE vts.keyword_hits @> %s::jsonb
                """,
                (json.dumps([{"keyword_id": keyword_id_int}]),),
            )
            total = int((cur.fetchone() or {}).get("total") or 0)

            # Fallback to ILIKE
            if total == 0 and terms:
                ilike_conditions = " OR ".join(["t.title ILIKE %s"] * len(terms))
                ilike_params = [f"%{t}%" for t in terms]

                cur.execute(
                    f"""
                    SELECT
                        t.topic_id,
                        t.title          AS topic_title,
                        t.summary        AS topic_summary,
                        v.yt_video_id,
                        v.title          AS video_title,
                        v.published_at,
                        c.name           AS channel_name,
                        c.trust_tag,
                        cs.total_score,
                        COUNT(vts.segment_id) AS segment_count
                    FROM video_topic_segments vts
                    JOIN topics t        ON t.topic_id = vts.topic_id
                    JOIN videos v        ON v.yt_video_id = t.source_id
                    LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
                    LEFT JOIN channel_scores cs ON cs.yt_channel_id = v.yt_channel_id
                    WHERE {ilike_conditions}
                    GROUP BY t.topic_id, t.title, t.summary,
                             v.yt_video_id, v.title, v.published_at,
                             c.name, c.trust_tag, cs.total_score
                    ORDER BY COALESCE(cs.total_score, 0) DESC,
                             v.published_at DESC NULLS LAST
                    LIMIT %s OFFSET %s
                    """,
                    [*ilike_params, limit, offset],
                )
                rows = cur.fetchall() or []

                cur.execute(
                    f"""
                    SELECT COUNT(DISTINCT vts.topic_id) AS total
                    FROM video_topic_segments vts
                    JOIN topics t ON t.topic_id = vts.topic_id
                    WHERE {ilike_conditions}
                    """,
                    ilike_params,
                )
                total = int((cur.fetchone() or {}).get("total") or 0)

        items = [
            {
                "topicId": r.get("topic_id"),
                "topicTitle": str(r.get("topic_title") or ""),
                "topicSummary": str(r.get("topic_summary") or ""),
                "ytVideoId": str(r.get("yt_video_id") or ""),
                "videoTitle": str(r.get("video_title") or ""),
                "publishedAt": r["published_at"].isoformat() if r.get("published_at") else None,
                "channelName": str(r.get("channel_name") or ""),
                "trustTag": str(r.get("trust_tag") or ""),
                "channelScore": float(r["total_score"]) if r.get("total_score") is not None else None,
                "segmentCount": int(r.get("segment_count") or 0),
            }
            for r in rows
        ]
        return {
            "keyword": kw_info["keyword"],
            "terms": kw_info["terms"],
            "items": items,
            "totalTopics": total,
            "pagination": {"limit": limit, "offset": offset},
        }
    finally:
        conn.close()


# ── Candidate keywords ────────────────────────────────────────────────────────

def _serialize_candidate(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": int(row["id"]),
        "keyword": str(row["keyword"]),
        "source": str(row.get("source") or "manual"),
        "frequency": int(row.get("frequency") or 0),
        "reviewed": bool(row.get("reviewed") or False),
        "accepted": row.get("accepted"),
        "notes": row.get("notes"),
        "createdAt": row["created_at"].isoformat() if row.get("created_at") else None,
    }


@candidate_router.get("/{candidateId}")
def get_candidate(
    candidateId: int,
    _: AuthenticatedUser = Depends(require_admin),
):
    """Fetch a single candidate keyword by ID."""
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT id, keyword, source, frequency, reviewed, accepted, notes, created_at FROM candidate_keywords WHERE id = %s",
                (candidateId,),
            )
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail={"error": "Candidate not found"})
        return {"item": _serialize_candidate(row)}
    finally:
        conn.close()


@candidate_router.get("")
def list_candidates(
    reviewed: Optional[bool] = Query(None, description="Filter by reviewed status"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    _: AuthenticatedUser = Depends(require_admin),
):
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            where = []
            params: List[Any] = []
            if reviewed is not None:
                where.append("reviewed = %s")
                params.append(reviewed)
            where_sql = ("WHERE " + " AND ".join(where)) if where else ""

            cur.execute(f"SELECT COUNT(*) AS total FROM candidate_keywords {where_sql}", params)
            total = int((cur.fetchone() or {}).get("total") or 0)

            cur.execute(
                f"""
                SELECT id, keyword, source, frequency, reviewed, accepted, notes, created_at
                FROM candidate_keywords
                {where_sql}
                ORDER BY frequency DESC, created_at DESC
                LIMIT %s OFFSET %s
                """,
                [*params, limit, offset],
            )
            rows = cur.fetchall() or []
        return {
            "items": [_serialize_candidate(r) for r in rows],
            "totalCount": total,
            "pagination": {"limit": limit, "offset": offset},
        }
    finally:
        conn.close()


@candidate_router.post("/actions/mine-ner")
def mine_ner_candidates(
    _: AuthenticatedUser = Depends(require_admin),
):
    """
    Manually trigger D2: mine frequently-occurring NER entities (ORG/MISC, confidence >0.7)
    from recent transcripts and insert new candidates into candidate_keywords (source='ner_entities').
    """
    try:
        from src.jobs.keyword_performance_cron import mine_ner_candidates as _mine  # type: ignore
        result = _mine()
        return result
    except Exception as exc:
        raise HTTPException(status_code=500, detail={"error": str(exc)})


@candidate_router.post("/actions/mine-topics")
def mine_topic_candidates(
    _: AuthenticatedUser = Depends(require_admin),
):
    """
    Manually trigger D3: mine 2-3 word noun phrases from recent selected video titles
    and insert new candidates into candidate_keywords (source='topic_titles').
    """
    try:
        from src.jobs.keyword_performance_cron import mine_topic_candidates as _mine  # type: ignore
        result = _mine()
        return result
    except Exception as exc:
        raise HTTPException(status_code=500, detail={"error": str(exc)})


@candidate_router.post("/actions/mine-topic-segments")
def mine_topic_segment_candidates(
    _: AuthenticatedUser = Depends(require_admin),
):
    """
    Manually trigger T4-4: mine 2-3 word noun phrases from structured topic titles
    (generated by the topic agent after transcription) and insert new candidates
    into candidate_keywords (source='topic_titles').
    """
    try:
        from src.jobs.keyword_performance_cron import mine_topic_title_keywords as _mine  # type: ignore
        result = _mine()
        return result
    except Exception as exc:
        raise HTTPException(status_code=500, detail={"error": str(exc)})


@candidate_router.patch("/{candidateId}")
def review_candidate(
    candidateId: int,
    payload: Dict[str, Any] = Body(...),
    _: AuthenticatedUser = Depends(require_admin),
):
    """Accept or reject a candidate keyword. If accepted=true, promotes it into relevance_keywords."""
    accepted = payload.get("accepted")
    if accepted is None:
        raise HTTPException(status_code=400, detail={"error": "accepted (bool) is required"})
    accepted_bool = bool(accepted)
    notes = payload.get("notes")
    notes_val = str(notes).strip() or None if notes else None

    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                UPDATE candidate_keywords
                SET reviewed = TRUE, accepted = %s, notes = COALESCE(%s, notes)
                WHERE id = %s
                RETURNING id, keyword, source, frequency, reviewed, accepted, notes, created_at
                """,
                (accepted_bool, notes_val, candidateId),
            )
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail={"error": "Candidate not found"})

            promoted_id: Optional[int] = None
            if accepted_bool:
                kw = str(row["keyword"]).strip()
                # Determine priority/weight from payload or use defaults for contextual
                prio = str(payload.get("priorityType") or "contextual").strip().lower()
                if prio not in ALLOWED_PRIORITY:
                    prio = "contextual"
                try:
                    weight = float(payload.get("weight") if payload.get("weight") is not None else 1.5)
                except Exception:
                    weight = 1.5
                cur.execute(
                    """
                    INSERT INTO relevance_keywords (keyword, category, priority_type, weight, target_daily_count)
                    VALUES (%s, 'AI', %s, %s, 5)
                    ON CONFLICT (id) DO NOTHING
                    RETURNING id
                    """,
                    (kw, prio, weight),
                )
                promo = cur.fetchone()
                if promo:
                    promoted_id = int(promo["id"])

            conn.commit()
        result = {"item": _serialize_candidate(row)}
        if promoted_id is not None:
            result["promotedKeywordId"] = promoted_id
        return result
    finally:
        conn.close()


@candidate_router.get("/{candidateId}/content-preview")
def preview_candidate_content(
    candidateId: int,
    limit: int = Query(30, ge=1, le=100),
    offset: int = Query(0, ge=0),
    _: AuthenticatedUser = Depends(require_admin),
):
    """
    Preview what content matches a candidate keyword before accepting it.

    Runs an ILIKE search on video_topic_segments.transcription and topics.title
    to show videos, segments, and topics that would be associated with this keyword
    if it were promoted to relevance_keywords.

    Helps admins make informed accept/reject decisions.
    """
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT id, keyword FROM candidate_keywords WHERE id = %s",
                (candidateId,),
            )
            cand = cur.fetchone()
            if not cand:
                raise HTTPException(status_code=404, detail={"error": "Candidate not found"})

            term = str(cand["keyword"]).strip()
            if not term:
                return {"keyword": "", "items": [], "totalSegments": 0, "uniqueVideos": 0, "uniqueTopics": 0}

            pattern = f"%{term}%"

            # Search segments and topic titles
            cur.execute(
                """
                SELECT
                    vts.segment_id,
                    vts.topic_id,
                    v.yt_video_id,
                    v.title          AS video_title,
                    v.published_at,
                    c.name           AS channel_name,
                    c.trust_tag,
                    cs.total_score,
                    t.title          AS topic_title,
                    t.summary        AS topic_summary,
                    vts.transcription,
                    vts.start_time,
                    vts.end_time,
                    vts.keyword_hits,
                    vt.key_insights,
                    vt.video_entities
                FROM video_topic_segments vts
                JOIN topics t        ON t.topic_id = vts.topic_id
                JOIN videos v        ON v.yt_video_id = t.source_id
                LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
                LEFT JOIN channel_scores cs ON cs.yt_channel_id = v.yt_channel_id
                LEFT JOIN video_texts vt    ON vt.yt_video_id = v.yt_video_id
                WHERE vts.transcription ILIKE %s
                   OR t.title ILIKE %s
                ORDER BY COALESCE(cs.total_score, 0) DESC,
                         v.published_at DESC NULLS LAST
                LIMIT %s OFFSET %s
                """,
                (pattern, pattern, limit, offset),
            )
            rows = cur.fetchall() or []

            cur.execute(
                """
                SELECT COUNT(*) AS total
                FROM video_topic_segments vts
                JOIN topics t ON t.topic_id = vts.topic_id
                WHERE vts.transcription ILIKE %s
                   OR t.title ILIKE %s
                """,
                (pattern, pattern),
            )
            total = int((cur.fetchone() or {}).get("total") or 0)

        items = [_serialize_content_row(dict(r)) for r in rows]
        video_ids = list(dict.fromkeys(i["ytVideoId"] for i in items if i["ytVideoId"]))
        topic_ids = list(dict.fromkeys(i["topicId"] for i in items if i["topicId"]))

        return {
            "keyword": term,
            "candidateId": int(cand["id"]),
            "items": items,
            "totalSegments": total,
            "uniqueVideos": len(video_ids),
            "uniqueTopics": len(topic_ids),
            "pagination": {"limit": limit, "offset": offset},
        }
    finally:
        conn.close()
