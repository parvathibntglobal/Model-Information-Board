from fastapi import APIRouter, Depends, HTTPException, Query
from psycopg.rows import dict_row

from src.api.utils import get_db_connection, require_auth, API_PREFIX

router = APIRouter(prefix=f"{API_PREFIX}/agent-io-logs", tags=["agent-io-logs"])


@router.get("")
def list_agent_io_logs(
    collection_id: str | None = Query(None, description="Filter by collection UUID"),
    section: str | None = Query(None, description="Filter by section"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    _=Depends(require_auth),
):
    """
    List agent I/O logs, optionally filtered by collection_id and section.
    """
    allowed_sections = {
        "topic_selection",
        "topic_discussion",
        "combine",
        "script_review",
        "podcast_topic_consolidation",
        "podcast_super_topic_enrichment",
        "home_selection",
    }
    if section and section not in allowed_sections:
        raise HTTPException(
            status_code=400,
            detail={"error": f"Invalid section; allowed: {', '.join(sorted(allowed_sections))}"},
        )

    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT collection_id, section, input, output, created_at
                FROM agent_io_logs
                WHERE (%s::text IS NULL OR collection_id::text = %s)
                  AND (%s::text IS NULL OR section = %s)
                ORDER BY created_at DESC
                LIMIT %s OFFSET %s
                """,
                (collection_id, collection_id, section, section, limit, offset),
            )
            rows = cur.fetchall() or []
            items = [
                {
                    "collectionId": str(r.get("collection_id")) if r.get("collection_id") else None,
                    "section": r.get("section"),
                    "input": r.get("input"),
                    "output": r.get("output"),
                    "createdAt": r.get("created_at").isoformat() if r.get("created_at") else None,
                }
                for r in rows
            ]
            return {"items": items}
    finally:
        conn.close()

@router.get("/home-selection/video/{videoId}")
def get_home_selection_log_for_video(
   videoId: str,
   _=Depends(require_auth),
):
   """
   Return the latest Home selection LLM decision for the given videoId together with current video details.
   - Scans recent agent_io_logs entries for section='home_selection' and extracts the matching decision
   - Joins with videos table to return current details including relevanceScore and relevanceRationale
   """
   conn = get_db_connection()
   try:
       from psycopg.rows import dict_row as _dict_row  # ensure row factory
       with conn.cursor(row_factory=_dict_row) as cur:
           # 1) Scan recent home_selection logs for a matching decision
           cur.execute(
               """
               SELECT input, output, created_at
               FROM agent_io_logs
               WHERE section = %s
               ORDER BY created_at DESC
               LIMIT %s
               """,
               ("home_selection", 500),
           )
           rows = cur.fetchall() or []
           matched_decision = None
           matched_created_at = None
           for r in rows:
               out = r.get("output")
               # Handle JSONB as dict or text fallback
               if isinstance(out, str):
                   try:
                       import json as _json
                       out = _json.loads(out)
                   except Exception:
                       out = None
               decisions = None
               if isinstance(out, dict):
                   maybe = out.get("decisions")
                   if isinstance(maybe, list):
                       decisions = maybe
               if decisions:
                   for d in decisions:
                       try:
                           if isinstance(d, dict) and (d.get("videoId") or "").strip() == videoId:
                               matched_decision = d
                               matched_created_at = r.get("created_at")
                               break
                       except Exception:
                           continue
               if matched_decision:
                   break

           # 2) Fetch current video details
           cur.execute(
               """
               SELECT
                   v.yt_video_id AS "videoId",
                   v.title,
                   v.yt_channel_id AS "channelId",
                   v.description,
                   v.status::text AS "status",
                   v.skip_reason AS "skipReason",
                   (to_jsonb(v)->>'reason') AS "selectReason",
                   v.relevance_score AS "relevanceScore",
                   v.relevance_rationale AS "relevanceRationale",
                   v.watch_url AS "watchUrl",
                   v.thumbnail_url AS "thumbnailUrl",
                   v.duration_sec AS "durationSec",
                   v.published_at AS "publishedAt"
               FROM videos v
               WHERE v.yt_video_id = %s
               LIMIT 1
               """,
               (videoId,),
           )
           vd = cur.fetchone()

           if not vd and not matched_decision:
               # Neither logs nor video exists
               from fastapi import HTTPException as _HTTPException, status as _status
               raise _HTTPException(status_code=_status.HTTP_404_NOT_FOUND, detail={"error": "No logs or video found for videoId"})

           # Normalize publishedAt to ISO if present
           if vd and vd.get("publishedAt") is not None:
               try:
                   vd["publishedAt"] = vd["publishedAt"].isoformat()
               except Exception:
                   vd["publishedAt"] = str(vd["publishedAt"])

           # Prepare decision payload with safe numeric conversion of relevanceScore (if present)
           decision_payload = None
           if matched_decision:
               import math as _math
               dp = dict(matched_decision)
               # Normalize score if LLM used different key names
               score = dp.get("relevanceScore")
               if score is None:
                   score = dp.get("relevance_score") or dp.get("score")
               try:
                   dp["relevanceScore"] = float(score) if score is not None and not _math.isinf(float(score)) and not _math.isnan(float(score)) else None
               except Exception:
                   # Leave as-is if not convertible
                   pass
               decision_payload = dp

           return {
               "videoId": videoId,
               "decision": decision_payload,
               "videoDetails": vd,
               "logCreatedAt": matched_created_at.isoformat() if matched_created_at else None,
           }
   finally:
       conn.close()
