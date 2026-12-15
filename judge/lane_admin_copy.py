"""THE YOUTUBE LANE'S ADMIN, AS COPIED TO THE BOARD (PROPOSED 2026-12-14, anooj,
feat/lane-admin-on-board; for Parvathi's review).

Admin -> YouTube lane is the shared space for YouTube and the browser feeds. Its
sections read the lane's own admin API (youtube_lane/port/lane_admin.py) through
the dev server's proxy, which the deployed board never has (CLAUDE.md, sixth
exception). So `scripts/sync_lane_admin.py`, on the lane's machine, calls those
same reads and stores each answer in `lane_admin_copy`, one row per section; the
board's /admin/lane/* routes serve it from here, signed in, and never reach the
lane.

WHAT IS STORED IS THE LANE'S OWN ANSWER, UNFILTERED. The views below filter and
page it the way the lane's routes do, so a section reads the same on the dev
server and on the deployed board: equality on a status, source or session, and
`q` as a case-insensitive substring of the same fields the lane searches (the
lane's ILIKE, without its `%` and `_` wildcards). Each answer carries `copy`,
when the lane's machine read it and when it was written here, so the page says
how old it is (rule 4: an old copy must not read as now).

POST TEXT. The browser feeds keep a post's text for
`retention.clear_text_after_days` (contract/browser_feeds.yaml), then only its
ids and labels. The copy holds at most `TEXT_MAX` characters a post, as the
lane's admin shows it, and none for a post whose session started longer ago than
that: `blank_old_text` runs when a copy is stored AND when it is served, so a copy
nobody replaced loses its text on time. A session with no readable start time is
treated as old (rule 12: a missing date must not keep text forever).
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
FEEDS_CONTRACT = ROOT / "contract" / "browser_feeds.yaml"

#: One row per section; the table's CHECK holds the same list
#: (contract/migrations/20261214T1800_lane_admin_copy.sql).
SECTIONS = ("overview", "videos", "channels", "trust_list", "articles", "browser",
            "feeds", "feed_posts")

#: The browser feeds the lane's admin lists (lane_admin.FEED_PLATFORMS).
FEED_PLATFORMS = ("x", "reddit", "github", "dailydev", "substack", "medium")

#: The lane's admin shows at most this much of a post (lane_admin.feed_posts).
TEXT_MAX = 700

#: Article status words as the lane stores them, and as its admin shows them
#: (lane_admin.ARTICLE_STATES).
ARTICLE_STATES = {"pending": "waiting", "completed": "approved", "failed": "rejected"}

FEED_STATUSES = ("SELECTED", "SKIPPED", "NOT_JUDGED")

_STORE_SQL = """
INSERT INTO lane_admin_copy (section, payload, read_at, copied_at)
VALUES (%s, %s::jsonb, %s, now())
ON CONFLICT (section) DO UPDATE
   SET payload = EXCLUDED.payload, read_at = EXCLUDED.read_at, copied_at = EXCLUDED.copied_at
"""

_LOAD_SQL = "SELECT payload, read_at, copied_at FROM lane_admin_copy WHERE section = %s"


class NoCopy(LookupError):
    """No copy of this section has been written to this database yet."""


def retention_days(path: Path = FEEDS_CONTRACT) -> int:
    """`retention.clear_text_after_days` from the feeds' contract. Required, no
    default in code (rules 5 and 12)."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    days = (raw.get("retention") or {}).get("clear_text_after_days")
    if not isinstance(days, int) or isinstance(days, bool) or days < 1:
        raise ValueError(f"{path.name}: retention.clear_text_after_days must be a whole "
                         f"number of days, at least 1; got {days!r}")
    return days


def _started(iso: Any) -> datetime | None:
    if not isinstance(iso, str) or not iso.strip():
        return None
    try:
        t = datetime.fromisoformat(iso.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else None   # a time with no zone cannot be placed: treat as old


def blank_old_text(feed_posts: dict, *, now: datetime, days: int) -> dict:
    """A copy of the `feed_posts` payload with every post cut to `TEXT_MAX`, and
    with no text at all where its session started more than `days` ago, or at a
    time that cannot be read. Such a post keeps its ids and labels and says
    `text_cleared: true`."""
    cutoff = now - timedelta(days=days)
    out: dict[str, Any] = {}
    for platform, block in feed_posts.items():
        items = []
        for it in (block or {}).get("items") or []:
            it = dict(it)
            started = _started(it.get("started_at"))
            if started is None or started < cutoff:
                it["text"] = ""
                it["text_cut"] = False
                it["text_cleared"] = True
            else:
                text = it.get("text") or ""
                if len(text) > TEXT_MAX:
                    it["text"] = text[:TEXT_MAX]
                    it["text_cut"] = True
            items.append(it)
        out[platform] = {**(block or {}), "items": items}
    return out


def store(conn, section: str, payload: dict, read_at: datetime, *, now: datetime | None = None,
          days: int | None = None) -> None:
    """Write one section's copy, replacing the last one. Refuses an unknown section,
    a payload that is not an object and a read time with no zone, rather than
    storing something the page would misread."""
    if section not in SECTIONS:
        raise ValueError(f"unknown section {section!r}; one of {', '.join(SECTIONS)}")
    if not isinstance(payload, dict):
        raise ValueError(f"{section}: the payload must be an object")
    if read_at.tzinfo is None:
        raise ValueError(f"{section}: read_at needs a time zone")
    if section == "feed_posts":
        payload = blank_old_text(payload, now=now or datetime.now(UTC),
                                 days=days if days is not None else retention_days())
    conn.execute(_STORE_SQL, (section, json.dumps(payload, default=str), read_at))


_CLEAR_SELECT_SQL = "SELECT payload FROM lane_admin_copy WHERE section = 'feed_posts' FOR UPDATE"
_CLEAR_UPDATE_SQL = "UPDATE lane_admin_copy SET payload = %s::jsonb WHERE section = 'feed_posts'"


def clear_old_text(conn, *, now: datetime | None = None, days: int | None = None) -> int:
    """Blank old post text IN THE STORED ROW (#756 review, 2026-12-15), not only
    in what is served. A copy keeps its text until the next copy replaces it, and
    copies stop whenever the lane's machine stops running jobs, so without this
    the board's database would hold text past `retention.clear_text_after_days`
    while the lane's own machine had deleted it. Called when the feed posts are
    served and nightly (scripts/sync_lane_admin.py --clear-old-text). Returns how
    many posts' stored text changed; writes nothing when none did, or when no copy
    exists."""
    row = conn.execute(_CLEAR_SELECT_SQL).fetchone()
    if row is None:
        return 0
    before = row[0] or {}
    after = blank_old_text(before, now=now or datetime.now(UTC),
                           days=days if days is not None else retention_days())
    changed = sum(
        1
        for platform, block in after.items()
        for old, new in zip((before.get(platform) or {}).get("items") or [], block["items"],
                            strict=True)
        if old != new
    )
    if changed:
        conn.execute(_CLEAR_UPDATE_SQL, (json.dumps(after, default=str),))
    return changed


def load(conn, section: str) -> dict:
    """{payload, copy: {read_at, copied_at}} for one section. NoCopy when none has
    been written: the page says so, never "nothing collected" (rule 4)."""
    if section not in SECTIONS:
        raise ValueError(f"unknown section {section!r}")
    row = conn.execute(_LOAD_SQL, (section,)).fetchone()
    if row is None:
        raise NoCopy(section)
    payload, read_at, copied_at = row
    return {"payload": payload,
            "copy": {"read_at": read_at.isoformat(), "copied_at": copied_at.isoformat()}}


# ── the views: the lane's routes, over the stored answer ─────────────────


def _has(q: str | None, *fields: Any) -> bool:
    if not q:
        return True
    ql = q.lower()
    return any(ql in (f or "").lower() for f in fields)


def _page(rows: list, limit: int, offset: int) -> list:
    return rows[offset:offset + limit]


def whole(got: dict) -> dict:
    """overview, trust_list, browser, feeds: the lane's answer as it was."""
    return {**got["payload"], "copy": got["copy"]}


def videos(got: dict, *, status: str | None = None, source: str | None = None,
           q: str | None = None, limit: int = 25, offset: int = 0) -> dict:
    """lane_admin.videos: by selection status and source, `q` in the title or the
    channel's name; the lane's order (newest published first)."""
    rows = [v for v in got["payload"].get("items") or []
            if (not status or v.get("status") == status)
            and (not source or v.get("source") == source)
            and _has(q, v.get("title"), v.get("channel"))]
    return {"total": len(rows), "items": _page(rows, limit, offset), "copy": got["copy"]}


def channels(got: dict, *, q: str | None = None, subscribed: bool | None = None,
             with_selected: bool = False, hide_news: bool = True, limit: int = 50,
             offset: int = 0) -> dict:
    """lane_admin.channels: `q` in the name or handle, subscribed or not, only
    channels selection took a video from, news channels hidden by default; the
    lane's order (approved articles, then selected, then videos, then name)."""
    p = got["payload"]
    news = set(p.get("news_ids") or [])
    rows = [c for c in p.get("items") or []
            if not (hide_news and c.get("yt_channel_id") in news)
            and _has(q, c.get("name"), c.get("handle"))
            and (subscribed is None or bool(c.get("is_subscribed")) == subscribed)
            and (not with_selected or (c.get("selected") or 0) > 0)]
    return {"total": len(rows), "items": _page(rows, limit, offset),
            "trust_tags": p.get("trust_tags") or {},
            "news_hidden": len(news) if hide_news else 0, "copy": got["copy"]}


def articles(got: dict, *, status: str | None = None) -> dict:
    """lane_admin.articles: every article, or those in one state (the shown word,
    `approved`, or the stored one, `completed`)."""
    want = ARTICLE_STATES.get(status, status) if status else None
    rows = [a for a in got["payload"].get("items") or [] if not want or a.get("status") == want]
    return {"items": rows, "copy": got["copy"]}


def feed_posts(got: dict, *, platform: str, status: str | None = None,
               session: str | None = None, q: str | None = None, limit: int = 25,
               offset: int = 0, now: datetime | None = None, days: int | None = None) -> dict:
    """lane_admin.feed_posts: one feed's posts, by session; counts over that
    session's posts before the status and `q` filters, as the lane counts them;
    `q` in the text, author or community. Old text is blanked again here."""
    if platform not in FEED_PLATFORMS:
        raise ValueError(f"unknown platform {platform!r}")
    block = blank_old_text(
        {platform: (got["payload"].get(platform) or {})}, now=now or datetime.now(UTC),
        days=days if days is not None else retention_days())[platform]
    rows = [x for x in block.get("items") or [] if not session or x.get("session_id") == session]
    counts = {s: sum(1 for x in rows if x.get("status") == s) for s in FEED_STATUSES}
    if status:
        rows = [x for x in rows if x.get("status") == status]
    rows = [x for x in rows if _has(q, x.get("text"), x.get("author"), x.get("community"))]
    return {"platform": platform, "counts": counts, "total": len(rows),
            "sessions": block.get("sessions") or [], "items": _page(rows, limit, offset),
            "copy": got["copy"]}
