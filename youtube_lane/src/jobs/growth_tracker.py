"""
Growth refresh helper for YouTube videos — single-video stats refresh that:
  1. Hits RapidAPI for fresh view / like / comment counts
  2. Inserts a snapshot row into `video_growth_snapshots`
  3. UPDATEs the videos table with fresh counters (so the engagement_tag
     trigger from migration 064 fires and recomputes the trend tag)
  4. Optionally recomputes virality_score + importance_score using the
     codebase's canonical scorers

This module USED to expose a standalone `run_growth_tracker` cron job.
That has been removed — growth refresh now happens inside the multi-signal
selection agent on every scoring pass (so virality/importance are always
computed against fresh numbers, never stale snapshots).

The remaining public surface is `refresh_video_stats(conn, yt_video_id)`,
imported by `src/agents/multi_signal_selection_agent.py` and any other
caller that wants per-video growth data.

Schema requirements (provided by migration 167):
  - table   video_growth_snapshots
  - columns videos.latest_views_per_hour,
            videos.latest_growth_captured_at,
            videos.first_seen_in_collection

Environment variables read here (all optional; defaults baked in):
  RAPID_API_KEY                            → RapidAPI key  (REQUIRED at runtime)
  RAPIDAPI_HOST                            → RapidAPI host (default: yt-api.p.rapidapi.com)
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx
from psycopg.rows import dict_row

logger = logging.getLogger("yt.jobs.growth_tracker")


# ---------------------------------------------------------------------------
# RapidAPI fetch (sync — keeps the helper trivial to call from a loop)
# ---------------------------------------------------------------------------

def _fetch_stats(video_id: str, api_key: str, host: str, *, timeout: float = 10.0) -> Optional[Dict[str, Any]]:
    """
    Fetch one video's current stats. Returns None on failure.

    Uses /video/info (returns viewCount + likeCount + commentCount metadata)
    rather than /dl (download/stream payload — viewCount only). Falls back to
    /dl if /video/info is unavailable so we still get views.
    """
    def _hit(path: str) -> Optional[Dict[str, Any]]:
        try:
            resp = httpx.get(
                f"https://{host}{path}",
                params={"id": video_id},
                headers={"X-RapidAPI-Key": api_key, "X-RapidAPI-Host": host},
                timeout=timeout,
            )
            if resp.status_code != 200:
                logger.warning("growth_refresh[%s]: HTTP %s from %s", video_id, resp.status_code, path)
                return None
            return resp.json()
        except Exception as e:
            logger.warning("growth_refresh[%s]: fetch failed on %s: %s", video_id, path, e)
            return None

    data = _hit("/video/info")
    if data is None:
        # Fallback for view-only fields if /video/info is unavailable
        data = _hit("/dl")
    if data is None:
        return None

    # /video/info also nests like/comment under different keys depending on
    # plan tier. Try the canonical names first, fall back to common aliases.
    likes = data.get("likeCount") or data.get("likes") or data.get("like_count")
    comments = data.get("commentCount") or data.get("comments") or data.get("comment_count")
    if likes is None or comments is None:
        # `/video/info` sometimes nests under "stats"
        stats_block = data.get("stats") or data.get("statistics") or {}
        if isinstance(stats_block, dict):
            likes    = likes    or stats_block.get("likeCount")    or stats_block.get("likes")
            comments = comments or stats_block.get("commentCount") or stats_block.get("comments")

    cc = _safe_int(comments)

    # Optional second call to /comments to retrieve commentCount when /video/info
    # didn't ship it (yt-api free/cheap tiers don't expose commentCount on the
    # info endpoint). Costs 1 extra API call per video — gated by env flag.
    if cc is None and os.getenv("GROWTH_FETCH_COMMENT_COUNT", "false").strip().lower() in {"1", "true", "yes", "on"}:
        cc = _fetch_comment_count(video_id, api_key, host, timeout=timeout)
        if cc is not None:
            logger.debug("growth_refresh[%s]: comment_count via /comments = %s", video_id, cc)

    return {
        "view_count":    _safe_int(data.get("viewCount") or data.get("views")),
        "like_count":    _safe_int(likes),
        "comment_count": cc,
    }


def _safe_int(v: Any) -> Optional[int]:
    if isinstance(v, (int, float)):
        return int(v)
    if isinstance(v, str) and v.strip().isdigit():
        return int(v.strip())
    return None


def _parse_count_text(s: Any) -> Optional[int]:
    """
    Parse a count that may be plain int (1234), bare digits ('1234'), or
    YouTube's compact form ('1.2K', '3,400', '1.5M', '2B').
    """
    if isinstance(s, (int, float)):
        return int(s)
    if not isinstance(s, str):
        return None
    t = s.strip().replace(",", "").replace(" views", "").replace(" comments", "")
    if t.isdigit():
        return int(t)
    # Compact form: 1.2K / 3.5M / 2B
    suffix_mult = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}
    if len(t) >= 2 and t[-1].lower() in suffix_mult:
        try:
            return int(float(t[:-1]) * suffix_mult[t[-1].lower()])
        except ValueError:
            return None
    return None


def _fetch_comment_count(video_id: str, api_key: str, host: str, *, timeout: float = 10.0) -> Optional[int]:
    """
    OPTIONAL second API call — fetch just the comment count from /comments.

    The yt-api.p.rapidapi.com `/comments` endpoint returns the first page of
    comments AND a top-level count field. We only use the count and discard
    the comment list, so this is one extra request per video (no further
    pagination).

    Gated by env flag GROWTH_FETCH_COMMENT_COUNT (set in caller). Returns
    None on any failure — caller should treat as "comments unavailable".
    """
    try:
        resp = httpx.get(
            f"https://{host}/comments",
            params={"id": video_id},
            headers={"X-RapidAPI-Key": api_key, "X-RapidAPI-Host": host},
            timeout=timeout,
        )
        if resp.status_code != 200:
            logger.debug("growth_refresh[%s]: /comments HTTP %s", video_id, resp.status_code)
            return None
        data = resp.json()
    except Exception as e:
        logger.debug("growth_refresh[%s]: /comments fetch failed: %s", video_id, e)
        return None

    # Try every field name the endpoint might use across plan tiers.
    for key in (
        "commentsCount", "commentCount", "totalCommentsCount", "totalComments",
        "totalCommentCount", "comment_count",
    ):
        v = data.get(key) if isinstance(data, dict) else None
        if v is not None:
            n = _parse_count_text(v)
            if n is not None:
                return n
    # Sometimes nested under pageInfo / meta
    for outer in ("pageInfo", "meta", "stats"):
        block = data.get(outer) if isinstance(data, dict) else None
        if isinstance(block, dict):
            for key in ("totalResults", "totalComments", "commentsCount", "commentCount"):
                v = block.get(key)
                if v is not None:
                    n = _parse_count_text(v)
                    if n is not None:
                        return n
    return None


# ---------------------------------------------------------------------------
# Per-video helper — used by multi_signal_selection_agent
# ---------------------------------------------------------------------------

def refresh_video_stats(
    conn: Any,
    yt_video_id: str,
    *,
    api_key: Optional[str] = None,
    host: Optional[str] = None,
    skip_score_recompute: bool = False,
    source: str = "rapidapi",
) -> Optional[Dict[str, Any]]:
    """
    One-video growth refresh.

    Steps:
      1. Fetch fresh view/like/comment via RapidAPI
      2. Find the previous snapshot for velocity computation
      3. INSERT into video_growth_snapshots
      4. UPDATE videos with fresh counters → fires the engagement_tag trigger
         from migration 064
      5. (Unless skip_score_recompute) recompute virality_score and
         importance_score using the codebase's canonical helpers and persist
         them.
      6. Commit.

    Args:
        conn: psycopg connection (caller owns the connection)
        yt_video_id: video ID to refresh
        api_key: RAPID_API_KEY (defaults to env)
        host: RAPIDAPI_HOST (defaults to env / yt-api.p.rapidapi.com)
        skip_score_recompute: if True, skip the virality/importance recompute
            (useful when the caller is about to run the LLM scoring pipeline
            and doesn't want a wasted intermediate write)
        source: provenance label written into video_growth_snapshots.source

    Returns:
        Dict with fresh metrics, or None on fetch failure. Schema:
            {
              "view_count":    int | None,
              "like_count":    int | None,
              "comment_count": int | None,
              "delta_views":   int | None,
              "delta_hours":   float | None,
              "views_per_hour": float | None,
              "snapshot_inserted": bool,
              "scores_refreshed":  bool,   # True when virality/importance updated
              "engagement_tag":    str | None,  # post-trigger value
            }
    """
    api_key = api_key or os.getenv("RAPID_API_KEY") or ""
    host    = host    or os.getenv("RAPIDAPI_HOST", "yt-api.p.rapidapi.com")
    # Fall back to the DB-stored secret if env is empty — same pattern as
    # subscription_feed_collector.py ROUND 2 enrichment.
    if not api_key:
        try:
            from src.settings_provider import get_secret as _gs
            api_key = _gs("RAPID_API_KEY") or ""
        except Exception:
            api_key = ""
    if not api_key:
        logger.warning("growth_refresh[%s]: skipped — no RAPID_API_KEY (env or settings)", yt_video_id)
        return None

    logger.info("growth_refresh[%s]: starting (host=%s)", yt_video_id, host)
    stats = _fetch_stats(yt_video_id, api_key, host)
    if not stats:
        return None
    logger.info(
        "growth_refresh[%s]: fetched views=%s likes=%s comments=%s",
        yt_video_id,
        stats.get("view_count"), stats.get("like_count"), stats.get("comment_count"),
    )

    # 1) Previous snapshot for velocity
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT view_count, captured_at
            FROM video_growth_snapshots
            WHERE yt_video_id = %s
            ORDER BY captured_at DESC
            LIMIT 1
            """,
            (yt_video_id,),
        )
        prev = cur.fetchone()

    now_utc = datetime.now(timezone.utc)
    cur_views   = stats["view_count"]
    delta_views = None
    delta_hours = None
    vph         = None
    if prev and prev.get("view_count") is not None and cur_views is not None:
        delta_views = max(0, int(cur_views) - int(prev["view_count"]))
        prev_at = prev["captured_at"]
        if prev_at and prev_at.tzinfo is None:
            prev_at = prev_at.replace(tzinfo=timezone.utc)
        delta_hours = (now_utc - prev_at).total_seconds() / 3600 if prev_at else None
        if delta_hours and delta_hours > 0:
            vph = round(delta_views / delta_hours, 2)

    # Lazily import scorers — keeps the helper usable in minimal envs.
    score_virality_row = None
    compute_importance = None
    if not skip_score_recompute:
        try:
            from src.scoring.virality import score_video_row as score_virality_row  # type: ignore
        except Exception:
            score_virality_row = None
        try:
            from src.scoring.importance import compute_importance_score as compute_importance  # type: ignore
        except Exception:
            compute_importance = None

    snapshot_inserted = False
    scores_refreshed  = False
    fresh_engagement_tag = None

    try:
        with conn.cursor() as cur:
            # 2) Insert raw snapshot
            cur.execute(
                """
                INSERT INTO video_growth_snapshots (
                    yt_video_id, captured_at,
                    view_count, like_count, comment_count,
                    delta_views, delta_hours, views_per_hour, source
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (yt_video_id, captured_at) DO NOTHING
                """,
                (
                    yt_video_id, now_utc,
                    cur_views, stats["like_count"], stats["comment_count"],
                    delta_views, delta_hours, vph, source,
                ),
            )
            snapshot_inserted = True

            # 3) Push fresh counters into videos → trigger fires
            update_sets: List[str] = []
            update_vals: List[Any] = []
            if cur_views is not None:
                update_sets.append("view_count = %s")
                update_vals.append(cur_views)
            if stats["like_count"] is not None:
                update_sets.append("like_count = %s")
                update_vals.append(stats["like_count"])
            if stats["comment_count"] is not None:
                update_sets.append("comment_count = %s")
                update_vals.append(stats["comment_count"])
            if vph is not None:
                update_sets.append("latest_views_per_hour = %s")
                update_vals.append(vph)
                update_sets.append("latest_growth_captured_at = %s")
                update_vals.append(now_utc)
            if update_sets:
                update_vals.append(yt_video_id)
                cur.execute(
                    f"UPDATE videos SET {', '.join(update_sets)} WHERE yt_video_id = %s",
                    update_vals,
                )

            # 4) Recompute virality + importance (unless caller will do it)
            if score_virality_row is not None:
                with conn.cursor(row_factory=dict_row) as ccur:
                    ccur.execute(
                        """
                        SELECT yt_video_id, title, description,
                               view_count, like_count, comment_count,
                               duration_sec, published_at,
                               engagement_tag, relevance_score,
                               yt_channel_id
                        FROM videos
                        WHERE yt_video_id = %s
                        """,
                        (yt_video_id,),
                    )
                    fresh_row = ccur.fetchone()
                if fresh_row:
                    fresh_engagement_tag = fresh_row.get("engagement_tag")
                    new_virality = score_virality_row(fresh_row)
                    new_importance = None
                    if compute_importance is not None:
                        try:
                            new_importance = compute_importance(
                                fresh_row,
                                ai_relevance_score=fresh_row.get("relevance_score"),
                            ).get("importance_score")
                        except Exception:
                            new_importance = None
                    if new_importance is not None:
                        cur.execute(
                            "UPDATE videos SET virality_score=%s, importance_score=%s "
                            "WHERE yt_video_id=%s",
                            (new_virality, new_importance, yt_video_id),
                        )
                    else:
                        cur.execute(
                            "UPDATE videos SET virality_score=%s WHERE yt_video_id=%s",
                            (new_virality, yt_video_id),
                        )
                    scores_refreshed = True

        conn.commit()
    except Exception as e:
        conn.rollback()
        logger.warning("growth_refresh[%s]: DB write failed: %s", yt_video_id, e)
        return None

    # Summary line — one per video, INFO level so it's visible by default.
    # ASCII-only for Windows-console compatibility (em-dash mojibakes to 'ù').
    logger.info(
        "growth_refresh[%s]: done snapshot=%s scores=%s "
        "dviews=%s dhrs=%s vph=%s tag=%s "
        "(views=%s likes=%s comments=%s)",
        yt_video_id,
        "ok" if snapshot_inserted else "skip",
        "ok" if scores_refreshed else "skip",
        delta_views if delta_views is not None else "n/a",
        f"{delta_hours:.2f}" if delta_hours is not None else "n/a",
        f"{vph:.1f}" if vph is not None else "n/a",
        fresh_engagement_tag or "n/a",
        cur_views if cur_views is not None else "n/a",
        stats.get("like_count") if stats.get("like_count") is not None else "n/a",
        stats.get("comment_count") if stats.get("comment_count") is not None else "n/a",
    )

    return {
        "view_count":         cur_views,
        "like_count":         stats["like_count"],
        "comment_count":      stats["comment_count"],
        "delta_views":        delta_views,
        "delta_hours":        delta_hours,
        "views_per_hour":     vph,
        "snapshot_inserted":  snapshot_inserted,
        "scores_refreshed":   scores_refreshed,
        "engagement_tag":     fresh_engagement_tag,
    }
