"""
related_channel_discovery_cron.py — T4-2: Related-channel graph traversal.

For each trusted/reliable channel in the DB, query the RapidAPI channel-info
endpoint for its "featured channels" / "related channels" links, score each
discovered channel, and upsert it into the channels table so the channel-
suggestions flow can surface it for human review.

Environment:
  POSTGRES_URL                        — required
  ENABLE_RELATED_CHANNEL_DISCOVERY    — set to "true" to enable (default off)
  RELATED_CHANNEL_DISCOVERY_LIMIT     — max trusted channels to traverse per run (default 20)
  RELATED_CHANNEL_PER_CHANNEL_LIMIT   — max related channels to extract per source (default 10)
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

logger = logging.getLogger("yt.related_channel_discovery")


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

def _get_conn():
    from src.db_pool import get_bg_connection
    return get_bg_connection()


def _load_trusted_channels(limit: int) -> List[Dict[str, Any]]:
    """Load trusted/reliable channels ordered by total_score DESC."""
    # PORT FIX: get_bg_connection() is a context manager, so it is entered
    # with `with`, as category_backfill_cron.py does. The original
    # `conn = _get_conn()` ... `conn.close()` failed on every call
    # ('_GeneratorContextManager' object has no attribute 'cursor'/'close').
    with _get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT c.yt_channel_id, c.name
                FROM channels c
                LEFT JOIN channel_scores cs ON cs.yt_channel_id = c.yt_channel_id
                WHERE c.trust_tag IN ('trusted', 'reliable')
                ORDER BY COALESCE(cs.total_score, 0) DESC
                LIMIT %s
                """,
                (limit,),
            )
            return cur.fetchall() or []


def _fetch_related_channels(yt_channel_id: str, per_channel_limit: int) -> List[Dict[str, Any]]:
    """
    Fetch related/featured channels for a given channel via RapidAPI.

    Uses the /channel/about endpoint which returns featuredChannels list
    when available.
    """
    try:
        import httpx  # type: ignore
        api_key = os.getenv("RAPID_API_KEY") or os.getenv("RAPIDAPI_KEY")
        host = os.getenv("RAPIDAPI_HOST", "yt-api.p.rapidapi.com")
        if not api_key:
            logger.debug("related_channel_discovery: no RapidAPI key configured")
            return []
        url = f"https://{host}/channel/about"
        headers = {"X-RapidAPI-Key": api_key, "X-RapidAPI-Host": host}
        params = {"id": yt_channel_id}
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(url, headers=headers, params=params)
        if resp.status_code != 200:
            logger.debug("related_channel_discovery: HTTP %d for channel=%s", resp.status_code, yt_channel_id)
            return []
        data = resp.json()
        # Try several known response shapes
        featured: List[Dict[str, Any]] = []
        # Shape 1: data["featuredChannels"] list of {channelId, title}
        fc_list = data.get("featuredChannels") or data.get("relatedChannels") or []
        if isinstance(fc_list, list):
            for item in fc_list[:per_channel_limit]:
                if not isinstance(item, dict):
                    continue
                cid = (item.get("channelId") or item.get("id") or "").strip()
                name = (item.get("title") or item.get("name") or "").strip()
                if cid:
                    featured.append({"yt_channel_id": cid, "name": name or None})
        return featured
    except Exception as exc:
        logger.debug("related_channel_discovery: fetch error for channel=%s: %s", yt_channel_id, exc)
        return []


def _upsert_channel(yt_channel_id: str, name: Optional[str], discovered_from: str) -> None:
    """
    Upsert a discovered channel into the channels table.
    Sets channel_type to 'unknown' (to be classified later) if not present.
    Avoids overwriting existing name or channel_type.
    """
    # PORT FIX: entered with `with` (see _load_trusted_channels); the try moved
    # inside it so the rollback runs before the connection returns to the pool.
    with _get_conn() as conn:
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO channels (yt_channel_id, name, is_subscribed, notes)
                    VALUES (%s, %s, FALSE, %s)
                    ON CONFLICT (yt_channel_id) DO UPDATE
                        SET name = COALESCE(channels.name, EXCLUDED.name),
                            updated_at = NOW()
                    """,
                    (
                        yt_channel_id,
                        name,
                        f"Discovered via related-channel traversal from {discovered_from}",
                    ),
                )
            conn.commit()
        except Exception as exc:
            logger.debug("related_channel_discovery: upsert failed for channel=%s: %s", yt_channel_id, exc)
            try:
                conn.rollback()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Main entrypoint
# ---------------------------------------------------------------------------

def discover_related_channels() -> Dict[str, Any]:
    """
    T4-2: Traverse featured/related-channel links from trusted channels.

    Returns a summary dict with discovered/new counts.
    """
    enabled = os.getenv("ENABLE_RELATED_CHANNEL_DISCOVERY", "0").strip().lower() in {
        "1", "true", "yes", "on"
    }
    if not enabled:
        logger.info("related_channel_discovery: disabled (set ENABLE_RELATED_CHANNEL_DISCOVERY=1 to enable)")
        return {"ok": True, "disabled": True}

    try:
        src_limit = int(os.getenv("RELATED_CHANNEL_DISCOVERY_LIMIT", "20"))
        per_limit = int(os.getenv("RELATED_CHANNEL_PER_CHANNEL_LIMIT", "10"))
    except Exception:
        src_limit, per_limit = 20, 10

    trusted = _load_trusted_channels(src_limit)
    logger.info("related_channel_discovery: traversing %d trusted channels", len(trusted))

    discovered = 0
    seen: set = set()

    # Pre-load known channel IDs to detect genuinely new ones
    # PORT FIX: entered with `with` (see _load_trusted_channels).
    with _get_conn() as conn:
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT yt_channel_id FROM channels")
                rows = cur.fetchall() or []
                existing_ids = {r["yt_channel_id"] for r in rows}
        except Exception:
            existing_ids = set()

    for source in trusted:
        src_id = source["yt_channel_id"]
        related = _fetch_related_channels(src_id, per_limit)
        for ch in related:
            cid = ch["yt_channel_id"]
            if cid in seen or cid == src_id:
                continue
            seen.add(cid)
            _upsert_channel(cid, ch.get("name"), src_id)
            if cid not in existing_ids:
                discovered += 1
                logger.info(
                    "related_channel_discovery: new channel %s ('%s') from source %s",
                    cid, ch.get("name", "?"), src_id,
                )

    logger.info(
        "related_channel_discovery: done — %d source channels, %d unique candidates, %d new",
        len(trusted), len(seen), discovered,
    )
    return {
        "ok": True,
        "source_channels": len(trusted),
        "candidates_evaluated": len(seen),
        "new_channels_upserted": discovered,
        "ran_at": datetime.now(timezone.utc).isoformat(),
    }


def run_related_channel_discovery_weekly() -> None:
    """Scheduler entrypoint called by internal_api._run_job('related_channel_discovery')."""
    try:
        result = discover_related_channels()
        logger.info("related_channel_discovery weekly: %s", result)
    except Exception as exc:
        logger.error("related_channel_discovery weekly error: %s", exc, exc_info=True)
