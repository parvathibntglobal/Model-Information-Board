"""Official-API bridge: answers the team's YT-API (RapidAPI) requests from the
YouTube Data API v3, so their clients run unchanged until the RapidAPI key
arrives.  OURS, not the team's; it is the only place the lane's data source
differs from theirs.

How it works (the team's own pattern: src/llm_call_monitor.py patches
httpx.Client.send the same way):

- Active only when YT_DATA_SOURCE=official. Otherwise importing this module
  changes nothing, and the team's clients call RapidAPI as they do today.
- When active, a request their code sends to the RapidAPI host is answered
  here and never leaves the machine as a RapidAPI request. The answer is built
  from official API calls and shaped like YT-API's response for that path (the
  shapes are taken from YT-API responses the team saved in
  logbackup_unused_1/: rapid_search and channel_details_rapidapi).
- A field YT-API sends that the official API has no source for is LEFT OUT,
  never filled with a made-up value (see FIELDS_ABSENT below).
- Their channel client resolves an @handle by fetching youtube.com pages with
  a browser User-Agent. When the bridge is on, that request is answered from
  channels.list(forHandle=...) with a tiny body their regex reads, and any
  other direct youtube.com page fetch is refused (HTTP 403 from the bridge)
  rather than sent.
- Every official call is one row in rapidapi_call_log (the team's table for
  API call accounting), pipeline 'youtube_official', with units_consumed set
  from Google's quota cost for that method.

Paths bridged so far: /search, /channel/about. Any other RapidAPI path gets a
501 answer naming the path, so an unbridged call fails loudly instead of
silently reaching RapidAPI with a placeholder key.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

import httpx

try:  # same as the team's settings_provider: .env loads before the switch is read
    from dotenv import load_dotenv

    load_dotenv()
except Exception:
    pass

LOGGER = logging.getLogger("yt.official_api_bridge")

API_BASE = "https://www.googleapis.com/youtube/v3"
RAPID_HOST = (os.getenv("RAPIDAPI_HOST") or "yt-api.p.rapidapi.com").strip()
ACTIVE = (os.getenv("YT_DATA_SOURCE") or "").strip().lower() == "official"

# Google's quota cost per call (developers.google.com/youtube/v3/determine_quota_cost,
# read 2026-12-10). search.list is counted in its own daily bucket of 100 calls
# since 2026-06-01; the others draw on the 10,000-unit default bucket.
QUOTA_COST = {"search.list": 1, "videos.list": 1, "channels.list": 1}
QUOTA_BUCKET = {"search.list": "search_calls"}

# YT-API fields with no official-API source; the bridge leaves them out.
FIELDS_ABSENT = {
    "/search": [
        "channelHandle",
        "channelThumbnail",
        "channelAvatar",
        "channelBadges",
        "isVerifiedChannel",
        "badges",
        "richThumbnail",
    ],
    "/channel/about": [
        "facebookProfileId",
        "isChannelLive",
        "isFamilySafe",
        "isUnlisted",
        "availableCountries",
        "tabs",
        "links",
        "hasEmail",
        "metaD",
    ],
}


def _api_key() -> str:
    try:
        from src.settings_provider import get_secret  # the team's resolver: DB, then env

        key = get_secret("YOUTUBE_API_KEY")
    except Exception:
        key = os.getenv("YOUTUBE_API_KEY")
    return (key or "").strip()


def _log_call(
    method: str, status: int, duration_ms: int, size: int, params: dict[str, Any]
) -> None:
    """One rapidapi_call_log row per official call. Never logs the key."""
    safe = {k: v for k, v in params.items() if k != "key"}
    safe["quota_bucket"] = QUOTA_BUCKET.get(method, "default_units")
    try:
        from src.db_pool import get_bg_connection

        with get_bg_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO rapidapi_call_log (pipeline, endpoint, method, api_host, "
                    "status_code, "
                    "units_consumed, response_bytes, duration_ms, params_json) "
                    "VALUES (%s, %s, 'GET', %s, %s, %s, %s, %s, %s::jsonb)",
                    (
                        "youtube_official",
                        method,
                        "www.googleapis.com",
                        status,
                        QUOTA_COST.get(method),
                        size,
                        duration_ms,
                        json.dumps(safe),
                    ),
                )
            conn.commit()
    except Exception as exc:  # accounting must never break the call
        LOGGER.warning("official_api_bridge: call log write failed: %s", exc)


def _official(method: str, resource: str, params: dict[str, Any]) -> dict[str, Any]:
    """GET one official endpoint. Returns the JSON body; raises on a non-200."""
    key = _api_key()
    if not key:
        raise RuntimeError("YOUTUBE_API_KEY is not set (settings table or environment)")
    q = dict(params)
    q["key"] = key
    t0 = time.time()
    with httpx.Client(timeout=30.0) as client:
        resp = client.get(f"{API_BASE}/{resource}", params=q)
    ms = int((time.time() - t0) * 1000)
    _log_call(method, resp.status_code, ms, len(resp.content or b""), params)
    if resp.status_code != 200:
        try:
            msg = resp.json().get("error", {}).get("message")
        except Exception:
            msg = resp.text[:300]
        raise _UpstreamError(resp.status_code, f"{method}: {msg}")
    return resp.json()


class _UpstreamError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


# ---------- formatting helpers (YT-API's text forms) ----------

_ISO_DUR = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")


def _length_text(iso: str | None) -> str | None:
    """'PT1H2M3S' -> '1:02:03', 'PT18M34S' -> '18:34'. None when absent or unparsable."""
    m = _ISO_DUR.match(iso or "")
    if not m:
        return None
    d, h, mi, s = (int(x) if x else 0 for x in m.groups())
    h += d * 24
    return f"{h}:{mi:02d}:{s:02d}" if h else f"{mi}:{s:02d}"


def _relative_text(published_at: str | None) -> str | None:
    """YouTube-style '3 days ago' from an ISO time, as YT-API's publishedTimeText reads."""
    if not published_at:
        return None
    try:
        t = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    sec = max(0, int((datetime.now(UTC) - t).total_seconds()))
    for unit, size in (
        ("year", 365 * 86400),
        ("month", 30 * 86400),
        ("week", 7 * 86400),
        ("day", 86400),
        ("hour", 3600),
        ("minute", 60),
        ("second", 1),
    ):
        if sec >= size or unit == "second":
            n = sec // size
            return f"{n} {unit}{'' if n == 1 else 's'} ago"
    return None


def _count_text(n: str | None, noun: str) -> str | None:
    if n is None:
        return None
    try:
        return f"{int(n):,} {noun}"
    except ValueError:
        return None


def _thumbs(thumbnails: dict[str, Any] | None) -> list[dict[str, Any]]:
    out = []
    for size in ("default", "medium", "high", "standard", "maxres"):
        t = (thumbnails or {}).get(size)
        if isinstance(t, dict) and t.get("url"):
            out.append({"url": t["url"], "width": t.get("width"), "height": t.get("height")})
    return out


# ---------- path handlers ----------


def _search(params: dict[str, str]) -> dict[str, Any]:
    term = params.get("query") or params.get("q") or ""
    kind = (params.get("type") or "video").strip().lower()
    page_size = int(os.getenv("YT_OFFICIAL_SEARCH_PAGE_SIZE", "20"))
    q: dict[str, Any] = {
        "part": "snippet",
        "q": term,
        "type": "channel" if kind == "channel" else "video",
        "order": "relevance",
        "maxResults": max(1, min(page_size, 50)),
    }
    if params.get("continuation"):
        q["pageToken"] = params["continuation"]
    region = params.get("cgeo") or params.get("gl")
    if region:
        q["regionCode"] = region
    found = _official("search.list", "search", q)
    if kind == "channel":
        return _search_channels(found)
    ids = [it["id"]["videoId"] for it in found.get("items", []) if it.get("id", {}).get("videoId")]
    details: dict[str, dict[str, Any]] = {}
    if ids:
        vids = _official(
            "videos.list",
            "videos",
            {"part": "contentDetails,statistics", "id": ",".join(ids), "maxResults": 50},
        )
        details = {v["id"]: v for v in vids.get("items", [])}
    data = []
    for it in found.get("items", []):
        vid = it.get("id", {}).get("videoId")
        if not vid:
            continue
        sn = it.get("snippet", {})
        det = details.get(vid, {})
        views = det.get("statistics", {}).get("viewCount")
        row = {
            "type": "video",
            "videoId": vid,
            "title": sn.get("title"),
            "channelTitle": sn.get("channelTitle"),
            "channelId": sn.get("channelId"),
            "description": sn.get("description"),
            "viewCountText": _count_text(views, "views"),
            "viewCount": views,
            "publishedTimeText": _relative_text(sn.get("publishedAt")),
            "publishDate": (sn.get("publishedAt") or "")[:10] or None,
            "publishedAt": sn.get("publishedAt"),
            "lengthText": _length_text(det.get("contentDetails", {}).get("duration")),
            "thumbnail": _thumbs(sn.get("thumbnails")),
        }
        if sn.get("liveBroadcastContent") in ("live", "upcoming"):
            row["isLive"] = sn["liveBroadcastContent"] == "live"
        data.append({k: v for k, v in row.items() if v is not None})
    out: dict[str, Any] = {"data": data, "msg": ""}
    if found.get("nextPageToken"):
        out["continuation"] = found["nextPageToken"]
    total = (found.get("pageInfo") or {}).get("totalResults")
    if total is not None:
        out["estimatedResults"] = str(total)
    return out


def _search_channels(found: dict[str, Any]) -> dict[str, Any]:
    """type=channel search: YT-API items carry type 'channel', channelId, title and a
    subscriber count; the count comes from one channels.list call for the page."""
    ids = [
        it["id"]["channelId"] for it in found.get("items", []) if it.get("id", {}).get("channelId")
    ]
    stats: dict[str, dict[str, Any]] = {}
    if ids:
        res = _official(
            "channels.list",
            "channels",
            {"part": "statistics", "id": ",".join(ids), "maxResults": 50},
        )
        stats = {c["id"]: c.get("statistics", {}) for c in res.get("items", [])}
    data = []
    for it in found.get("items", []):
        cid = it.get("id", {}).get("channelId")
        if not cid:
            continue
        sn, st = it.get("snippet", {}), stats.get(cid, {})
        subs = None if st.get("hiddenSubscriberCount") else st.get("subscriberCount")
        row = {
            "type": "channel",
            "channelId": cid,
            "title": sn.get("channelTitle") or sn.get("title"),
            "description": sn.get("description"),
            "subscriberCount": int(subs) if subs is not None else None,
            "videoCount": st.get("videoCount"),
            "thumbnail": _thumbs(sn.get("thumbnails")),
        }
        data.append({k: v for k, v in row.items() if v is not None})
    out: dict[str, Any] = {"data": data, "msg": ""}
    if found.get("nextPageToken"):
        out["continuation"] = found["nextPageToken"]
    return out


def _channel_about(params: dict[str, str]) -> dict[str, Any]:
    q: dict[str, Any] = {"part": "snippet,statistics,brandingSettings"}
    ident = (params.get("forUsername") or params.get("id") or "").strip()
    if ident.startswith("@"):
        q["forHandle"] = ident
    else:
        q["id"] = ident
    res = _official("channels.list", "channels", q)
    items = res.get("items") or []
    if not items:
        # YT-API's own not-found shape, as saved by the team (error + code)
        return {"error": f"Channel not found: {ident}", "code": "404"}
    ch = items[0]
    sn, st = ch.get("snippet", {}), ch.get("statistics", {})
    br = ch.get("brandingSettings") or {}
    kw_raw = (br.get("channel") or {}).get("keywords")
    banner = (br.get("image") or {}).get("bannerExternalUrl")
    joined = sn.get("publishedAt")
    subs = None if st.get("hiddenSubscriberCount") else st.get("subscriberCount")
    row = {
        "channelId": ch.get("id"),
        "title": sn.get("title"),
        "description": sn.get("description"),
        "channelHandle": sn.get("customUrl"),
        "avatar": _thumbs(sn.get("thumbnails")),
        "banner": [{"url": banner}] if banner else None,
        "subscriberCount": int(subs) if subs is not None else None,
        "subscriberCountText": subs,
        "videosCount": st.get("videoCount"),
        "videosCountText": _count_text(st.get("videoCount"), "videos"),
        "viewCount": st.get("viewCount"),
        "viewCountText": _count_text(st.get("viewCount"), "views"),
        # YT-API gives the country's NAME ('India'); the official API gives the
        # ISO code ('IN'). Passed through as the code, not translated.
        "country": sn.get("country"),
        "joinedDate": (joined or "")[:10] or None,
        "keywords": re.findall(r'"[^"]+"|\S+', kw_raw) if kw_raw else None,
        "msg": "",
    }
    if row["keywords"]:
        row["keywords"] = [k.strip('"') for k in row["keywords"]]
    return {k: v for k, v in row.items() if v is not None}


_HANDLERS = {"/search": _search, "/channel/about": _channel_about}


def _handle_page(handle: str) -> httpx.Response:
    """Answer the channel client's youtube.com/@handle fetch from channels.list."""
    res = _official("channels.list", "channels", {"part": "id", "forHandle": handle})
    items = res.get("items") or []
    if not items:
        return httpx.Response(404, text="")
    # The team's regex looks for "channelId":"UC..." in the page body.
    return httpx.Response(200, text=f'{{"channelId":"{items[0]["id"]}"}}')


# ---------- the patch ----------

_original_send = httpx.Client.send


def _bridged_send(self, request: httpx.Request, **kwargs):
    host = request.url.host or ""
    if host == RAPID_HOST:
        path = request.url.path
        handler = _HANDLERS.get(path)
        if handler is None:
            body = {"error": f"official_api_bridge: path {path} is not bridged yet", "code": "501"}
            return httpx.Response(501, json=body, request=request)
        try:
            return httpx.Response(200, json=handler(dict(request.url.params)), request=request)
        except _UpstreamError as exc:
            return httpx.Response(exc.status, json={"error": str(exc)}, request=request)
        except Exception as exc:
            LOGGER.exception("official_api_bridge: %s failed", path)
            return httpx.Response(
                502, json={"error": f"official_api_bridge: {exc}"}, request=request
            )
    if host in ("www.youtube.com", "youtube.com", "m.youtube.com"):
        path = urlparse(str(request.url)).path.strip("/")
        handle = path.split("/")[0] if path.startswith("@") else None
        if handle:
            try:
                resp = _handle_page(handle)
                resp.request = request
                return resp
            except Exception as exc:
                LOGGER.warning("official_api_bridge: handle %s not resolved: %s", handle, exc)
                return httpx.Response(502, text="", request=request)
        LOGGER.warning("official_api_bridge: refused direct page fetch %s", request.url)
        return httpx.Response(
            403,
            text="refused by official_api_bridge: direct youtube.com page fetch",
            request=request,
        )
    return _original_send(self, request, **kwargs)


if ACTIVE:
    httpx.Client.send = _bridged_send  # type: ignore[assignment]
    # The team's clients refuse to send without a RapidAPI key and return 401
    # before any request. While bridged, no request reaches RapidAPI, so a
    # marker value lets them proceed; it is never sent anywhere.
    os.environ.setdefault("RAPID_API_KEY", "official-api-bridge")
    LOGGER.info(
        "official_api_bridge active: RapidAPI requests are answered from the YouTube Data API"
    )
