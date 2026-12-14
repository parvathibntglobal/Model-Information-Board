"""Blogs -> Videos: the YouTube lane's approved caption articles, as copied here
(PROPOSED 2026-12-14, anooj, feat/yt-video-articles-public; for Parvathi's review).

WHERE THEY COME FROM. The lane (`youtube_lane/`) writes an article from a video's
captions, with the lane's own quote check before it stores anything (every quoted
passage must be an exact substring of the captions it was written from; one miss
and nothing is stored). A person approves each article in the lane. Only then does
`scripts/sync_yt_video_articles.py`, run by a person on the lane's machine, copy it
into `yt_video_article` through `sync()` below. The board never reaches the lane:
this module reads only its own table (tests/test_yt_lane_never_reaches_the_deployed_board.py).

WHAT `sync()` DOES WITH ONE RUN'S ANSWER FROM THE LANE:

    approved in the lane, not here           inserted
    approved in the lane, here, changed      updated (and un-withdrawn if it was)
    approved in the lane, here, unchanged    left alone
    here, the lane no longer approves it     withdrawn (`withdrawn_at` set)
    here, the lane no longer has the row     KEPT, and counted as `gone_kept`

The last row is a decision the review should make: the lane's retention job
deletes videos uploaded more than 60 days ago, with their articles, and copying
that would take a public page down on a storage rule. So the copy stays, and the
run says how many it kept, never silently (rule 6).

A row failing `validate()` is refused and stored nowhere; the run names it.

WHAT THE PUBLIC READS SEND: our article (title, summary, takeaways, body), its
tags, categories and topics, the channel's name, the video's id, thumbnail link
and upload date. No transcript and no count of anything.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from datetime import datetime
from typing import Any

_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
#: A tag in the text. The page renders the body as text (web/src/ytlane/markdown.jsx
#: never sets HTML), so this is a second guard, not the first: an article carrying
#: markup is refused rather than shown with its tags as words.
_MARKUP = re.compile(r"<\s*/?\s*[A-Za-z][^>]*>")
TITLE_MAX = 200

#: The columns `sync()` compares and copies. `article_id` is the key; the dates
#: the board sets itself (first_published_at, synced_at, withdrawn_at) are not here.
FIELDS = ("yt_video_id", "title", "summary", "body", "key_takeaways", "tags",
          "categories", "topics", "channel_name", "thumbnail_url",
          "video_published_at", "lane_updated_at")
_JSON = ("key_takeaways", "tags", "categories", "topics")


def validate(row: dict) -> list[str]:
    """Why this lane article may not be copied, or [] when it may."""
    reasons = []
    if not isinstance(row.get("article_id"), int):
        reasons.append("no integer article_id")
    if not _VIDEO_ID.match(str(row.get("yt_video_id") or "")):
        reasons.append("yt_video_id is not an 11-character YouTube id")
    title = (row.get("title") or "").strip()
    if not title:
        reasons.append("empty title")
    elif len(title) > TITLE_MAX:
        reasons.append(f"title longer than {TITLE_MAX} characters")
    if not (row.get("body") or "").strip():
        reasons.append("empty body")
    for key in ("key_takeaways", "tags", "topics"):
        v = row.get(key)
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            reasons.append(f"{key} is not a list of strings")
    cats = row.get("categories")
    if cats is not None and not (isinstance(cats, list) and all(isinstance(x, str) for x in cats)):
        reasons.append("categories is neither null nor a list of strings")
    if not isinstance(row.get("lane_updated_at"), datetime):
        reasons.append("no lane_updated_at")
    texts = [row.get("title"), row.get("summary"), row.get("body"),
             *(row.get("key_takeaways") or []), *(row.get("tags") or [])]
    if any(isinstance(t, str) and _MARKUP.search(t) for t in texts):
        reasons.append("carries markup")
    return reasons


def _comparable(row: dict) -> tuple:
    return tuple(json.dumps(row[k], sort_keys=True) if k in _JSON else row[k] for k in FIELDS)


def sync(conn, approved: Iterable[dict], lane_status: dict[int, str]) -> dict[str, Any]:
    """Bring `yt_video_article` in line with one read of the lane (see the module
    docstring for what happens to each row). `approved` is every article the lane
    approves, in FIELDS plus `article_id`; `lane_status` is EVERY lane article's
    id and status, so a row the lane rejected is told apart from one it deleted.

    One transaction: the caller's connection is committed by the caller."""
    out: dict[str, Any] = {k: [] for k in (
        "inserted", "updated", "unchanged", "withdrawn", "gone_kept", "refused")}
    out["refusal_reasons"] = {}
    stored = {r[0]: r for r in conn.execute(
        f"SELECT article_id, {', '.join(FIELDS)}, withdrawn_at FROM yt_video_article")}
    seen: set[int] = set()
    for row in approved:
        reasons = validate(row)
        if reasons:
            out["refused"].append(row.get("article_id"))
            out["refusal_reasons"][row.get("article_id")] = reasons
            continue
        aid = row["article_id"]
        seen.add(aid)
        values = [json.dumps(row[k]) if k in _JSON and row[k] is not None else row[k]
                  for k in FIELDS]
        have = stored.get(aid)
        if have is None:
            conn.execute(
                f"INSERT INTO yt_video_article (article_id, {', '.join(FIELDS)}) "
                f"VALUES (%s, {', '.join(['%s'] * len(FIELDS))})", [aid, *values])
            out["inserted"].append(aid)
            continue
        current = dict(zip(FIELDS, have[1:-1], strict=True))
        if _comparable(current) == _comparable(row) and have[-1] is None:
            out["unchanged"].append(aid)
            continue
        conn.execute(
            f"UPDATE yt_video_article SET {', '.join(f'{k} = %s' for k in FIELDS)}, "
            "synced_at = now(), withdrawn_at = NULL WHERE article_id = %s", [*values, aid])
        out["updated"].append(aid)
    for aid, have in stored.items():
        if aid in seen or have[-1] is not None:
            continue
        if aid not in lane_status:
            out["gone_kept"].append(aid)
        elif lane_status[aid] != "completed":
            conn.execute("UPDATE yt_video_article SET withdrawn_at = now(), synced_at = now() "
                         "WHERE article_id = %s", (aid,))
            out["withdrawn"].append(aid)
        # completed in the lane but refused above: left as it was, named in `refused`
    return out


_CARD = ("article_id, yt_video_id, title, summary, tags, categories, topics, "
         "channel_name, thumbnail_url, video_published_at, first_published_at")


def _iso(v: Any) -> Any:
    return v.isoformat() if isinstance(v, datetime) else v


def _card(r: tuple) -> dict:
    keys = [k.strip() for k in _CARD.split(",")]
    return {k: _iso(v) for k, v in zip(keys, r, strict=True)}


_ORDER = "ORDER BY video_published_at DESC NULLS LAST, article_id DESC"


def published(conn) -> list[dict]:
    """Every article not withdrawn, as cards (no body), newest video first."""
    return [_card(r) for r in conn.execute(
        f"SELECT {_CARD} FROM yt_video_article WHERE withdrawn_at IS NULL {_ORDER}")]


def find(conn, article_id: int) -> dict | None:
    """One article with its body and two labelled groups of related cards, or
    None when there is no such row. A withdrawn article answers
    {"withdrawn": True} and nothing of its text."""
    r = conn.execute(
        f"SELECT {_CARD}, key_takeaways, body, withdrawn_at FROM yt_video_article "
        "WHERE article_id = %s", (article_id,)).fetchone()
    if r is None:
        return None
    if r[-1] is not None:
        return {"article_id": article_id, "withdrawn": True}
    art = _card(r[:-3])
    art["key_takeaways"], art["body"] = r[-3], r[-2]
    art["withdrawn"] = False

    # TWO GROUPS, EACH NEWEST VIDEO FIRST, NAMED ON THE PAGE BY WHAT THEY SHARE.
    # No score orders them (rule 3): same channel, then same first category.
    channel = art["channel_name"]
    from_channel = [] if not channel else [_card(x) for x in conn.execute(
        f"SELECT {_CARD} FROM yt_video_article WHERE withdrawn_at IS NULL "
        f"AND channel_name = %s AND article_id <> %s {_ORDER} LIMIT 3", (channel, article_id))]
    category = (art["categories"] or [None])[0]
    skip = [article_id, *(c["article_id"] for c in from_channel)]
    in_category = [] if not category else [_card(x) for x in conn.execute(
        f"SELECT {_CARD} FROM yt_video_article WHERE withdrawn_at IS NULL "
        f"AND categories ? %s AND NOT (article_id = ANY(%s)) {_ORDER} LIMIT 3", (category, skip))]
    art["related"] = {"channel": channel, "from_channel": from_channel,
                      "category": category, "in_category": in_category}
    return art
