"""
keyword_channel_discovery_cron.py — T4-1: Keyword → channel discovery via RapidAPI.

For each active primary/secondary keyword in relevance_keywords:
  1. Search YouTube (via RapidAPI /search?type=channel) for channels relevant to that keyword.
  2. For each discovered channel (not already tracked), attempt to upsert it into channels
     and link it via keyword_channel_targets.
  3. Record the discovery source in the channels.channel_type field if unknown.

Gated by ENABLE_KEYWORD_CHANNEL_DISCOVERY (env/setting, default False — opt-in only).
Max channels to discover per keyword: KEYWORD_CHANNEL_DISCOVERY_LIMIT (default 5).
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

logger = logging.getLogger("yt.keyword_channel_discovery")


def _get_conn():
    from src.db_pool import get_bg_connection
    return get_bg_connection()


def _load_active_keywords(limit: int = 30) -> List[Dict[str, Any]]:
    """Load active primary/secondary keywords for channel discovery."""
    # PORT FIX: get_bg_connection() is a context manager, so it is entered
    # with `with`, as category_backfill_cron.py does. The original
    # `conn = _get_conn()` ... `conn.close()` failed on every call
    # ('_GeneratorContextManager' object has no attribute 'cursor'/'close').
    with _get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, keyword, weight, aliases
                FROM relevance_keywords
                WHERE is_active = TRUE
                  AND priority_type IN ('primary', 'secondary')
                  AND source_scope IN ('all', 'youtube_search')
                ORDER BY weight DESC, keyword ASC
                LIMIT %s
                """,
                (limit,),
            )
            return cur.fetchall() or []


def _search_channels_for_keyword(keyword: str) -> List[Dict[str, Any]]:
    """
    Search YouTube for channels related to the given keyword via RapidAPI.
    Returns all channels from the API response — no client-side slicing.
    Returns [] on any error.
    """
    try:
        from src.services.rapidapi_search_client import RapidAPISearchClient  # type: ignore
        client = RapidAPISearchClient()
        if not client.api_key:
            logger.warning("RapidAPI key not set; skipping channel discovery for keyword=%r", keyword)
            return []

        import httpx
        import json as _json

        host = client.host
        url = f"https://{host}/search"
        headers = {
            "x-rapidapi-host": host,
            "x-rapidapi-key": client.api_key,
        }
        params = {
            "query": keyword,
            "type": "channel",
            "sort_by": "relevance",
            "hl": "en",
            "gl": "US",
        }
        resp = httpx.get(url, headers=headers, params=params, timeout=20)
        if resp.status_code != 200:
            logger.warning(
                "Channel search failed for keyword=%r: HTTP %d", keyword, resp.status_code
            )
            return []

        data = resp.json()
        items = data.get("data") or data.get("items") or []
        channels: List[Dict[str, Any]] = []
        for item in items:
            ch_id = (
                item.get("channelId")
                or item.get("id")
                or (item.get("channel") or {}).get("channelId")
            )
            ch_title = (
                item.get("title")
                or item.get("channelTitle")
                or (item.get("channel") or {}).get("title")
                or ""
            )
            subscribers = item.get("subscriberCount") or item.get("subscribers") or 0
            if ch_id:
                channels.append({
                    "channel_id": str(ch_id).strip(),
                    "title": str(ch_title).strip(),
                    "subscribers": subscribers,
                })
        return channels

    except Exception as exc:
        logger.debug("_search_channels_for_keyword error for %r: %s", keyword, exc)
        return []


def _upsert_channel_and_link(
    keyword_id: int,
    channel_id: str,
    title: str,
    subscribers: Any,
) -> bool:
    """
    Insert the channel into channels table (if not present) and create a
    keyword_channel_targets link. Returns True if a new link was created.
    """
    # PORT FIX: entered with `with` (see _load_active_keywords); the try moved
    # inside it so the rollback runs before the connection returns to the pool.
    with _get_conn() as conn:
        try:
            with conn.cursor() as cur:
                # Upsert channel — do not overwrite existing data
                cur.execute(
                    """
                    INSERT INTO channels (yt_channel_id, name, subscribers_est)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (yt_channel_id) DO NOTHING
                    """,
                    (channel_id, title or channel_id, int(subscribers) if subscribers else None),
                )

                # Link keyword → channel in keyword_channel_targets
                cur.execute(
                    """
                    INSERT INTO keyword_channel_targets (keyword_id, yt_channel_id)
                    VALUES (%s, %s)
                    ON CONFLICT DO NOTHING
                    """,
                    (keyword_id, channel_id),
                )
                linked = bool(cur.rowcount and cur.rowcount > 0)

            conn.commit()
            return linked
        except Exception as exc:
            logger.debug(
                "_upsert_channel_and_link error keyword_id=%d channel=%r: %s",
                keyword_id, channel_id, exc,
            )
            try:
                conn.rollback()
            except Exception:
                pass
            return False


def discover_channels_for_keywords() -> Dict[str, Any]:
    """
    T4-1: Main function — iterate active primary/secondary keywords,
    search for channels via RapidAPI, and persist new discoveries.
    Returns a summary dict.
    """
    try:
        from src.settings_provider import get_bool as _get_bool  # type: ignore
        enabled = _get_bool("ENABLE_KEYWORD_CHANNEL_DISCOVERY", False)
    except Exception:
        enabled = os.getenv("ENABLE_KEYWORD_CHANNEL_DISCOVERY", "0").strip().lower() in {"1", "true", "yes", "on"}

    if not enabled:
        logger.info("discover_channels_for_keywords: disabled via ENABLE_KEYWORD_CHANNEL_DISCOVERY")
        return {"ok": True, "skipped": True, "reason": "disabled"}

    keywords = _load_active_keywords()
    if not keywords:
        return {"ok": True, "keywords_checked": 0, "channels_discovered": 0}

    total_discovered = 0
    total_linked = 0

    for kw_row in keywords:
        keyword_id = kw_row["id"]
        keyword_text = str(kw_row.get("keyword") or "").strip()
        if not keyword_text:
            continue

        channels = _search_channels_for_keyword(keyword_text)
        for ch in channels:
            ch_id = ch.get("channel_id", "").strip()
            if not ch_id:
                continue
            total_discovered += 1
            linked = _upsert_channel_and_link(
                keyword_id=keyword_id,
                channel_id=ch_id,
                title=ch.get("title", ""),
                subscribers=ch.get("subscribers", 0),
            )
            if linked:
                total_linked += 1
                logger.info(
                    "Discovered channel: keyword=%r channel_id=%r title=%r",
                    keyword_text, ch_id, ch.get("title"),
                )

    logger.info(
        "discover_channels_for_keywords: checked %d keywords, "
        "found %d channel matches, %d new links created",
        len(keywords), total_discovered, total_linked,
    )
    return {
        "ok": True,
        "keywords_checked": len(keywords),
        "channels_discovered": total_discovered,
        "new_links": total_linked,
    }


__all__ = ["discover_channels_for_keywords"]
