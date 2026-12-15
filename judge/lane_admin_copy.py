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

DECISIONS (PROPOSED 2026-12-15, feat/lane-article-approvals). A person's
Approve or Reject of an article is stored here, in `lane_article_decision`
(`decide`), and the lane's next copy applies it through its own
port/article_review.py and closes it (`open_decisions`, `mark_applied`). Still
nothing here reaches the lane: the lane collects. The articles copy carries each
article's text (`texts`), so the page can show one to read before deciding.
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


def articles(got: dict, *, status: str | None = None,
             decisions: dict[int, dict] | None = None) -> dict:
    """lane_admin.articles: every article, or those in one state (the shown word,
    `approved`, or the stored one, `completed`). Each carries `decision`, the
    latest Approve / Reject a person made on the board for it, or None
    (`decisions_by_article`). The texts stay out of the list (`article` serves
    one)."""
    want = ARTICLE_STATES.get(status, status) if status else None
    decisions = decisions or {}
    rows = [{**a, "decision": decisions.get(a.get("article_id"))}
            for a in got["payload"].get("items") or [] if not want or a.get("status") == want]
    return {"items": rows, "copy": got["copy"]}


def article(got: dict, article_id: int, *, decision: dict | None = None) -> dict:
    """One article from the copy, with its text (summary, key takeaways, body, tags)
    when the copy carries it. NoCopy when the copy has no such article. A copy
    written before texts were copied says so (`text: None`), never an empty body
    (rule 4)."""
    item = next((a for a in got["payload"].get("items") or []
                 if a.get("article_id") == article_id), None)
    if item is None:
        raise NoCopy(f"article {article_id}")
    texts = got["payload"].get("texts")
    text = None if texts is None else texts.get(str(article_id))
    return {"item": item, "text": text, "decision": decision, "copy": got["copy"]}


# ── a person's Approve / Reject, applied by the lane at its next copy ────

#: What article_review.py sets for each decision (youtube_lane/port/article_review.py:
#: approve -> completed, reject -> failed).
DECISION_STATUS = {"approve": "completed", "reject": "failed"}

#: Longest note kept; a note is a reason, not an essay.
NOTE_MAX = 1000


class DecisionRefused(ValueError):
    """A decision the board will not store; the message says why."""


class DecisionBusy(RuntimeError):
    """The lane is applying this article's open decision right now (it holds the
    row's lock, `lock_open`); changing or taking it back must wait until it closes."""


BUSY = ("the lane is applying this decision now; once it has, the article shows "
        "what was applied and you can decide again")

# THE APPLY WINDOW (Parvathi, #759 review, 2026-12-15). The lane's copy applies an
# open decision through article_review.py, which takes up to 180 s, and only then
# closes the row. A person changing or taking back that decision in between would
# be recorded as something the lane never did. So the lane holds the row's lock
# (FOR UPDATE) for the whole apply, re-reading it under the lock, and `decide` /
# `withdraw` ask for the same lock with NOWAIT: refused while the lane holds it,
# never blocked behind a 180 s call.
_LOCK_ARTICLE_SQL = ("SELECT decision_id FROM lane_article_decision "
                     "WHERE article_id = %s AND applied_at IS NULL FOR UPDATE NOWAIT")


def _claim(conn, article_id: int) -> None:
    """Lock the article's open decision, if any, in the caller's transaction (held
    until it ends), or refuse at once when the lane holds it. A refusal leaves that
    transaction aborted; the caller rolls it back, as the routes' connection does."""
    import psycopg

    try:
        conn.execute(_LOCK_ARTICLE_SQL, (article_id,))
    except psycopg.errors.LockNotAvailable:
        raise DecisionBusy(BUSY) from None


def lock_open(conn, decision_id: int) -> dict | None:
    """The lane's side: lock one open decision for the length of its apply and
    return it AS IT IS NOW (a person may have changed it since the list was read),
    or None when it was taken back or closed meanwhile. Waits for a person's
    decide / withdraw in flight, which is short; the lock ends with the caller's
    transaction, after `mark_applied`."""
    r = conn.execute(_SELECT + "WHERE decision_id = %s AND applied_at IS NULL FOR UPDATE",
                     (decision_id,)).fetchone()
    return _row(r) if r else None


_DECIDE_SQL = """
INSERT INTO lane_article_decision (article_id, decision, decided_by, note)
VALUES (%s, %s, %s, %s)
ON CONFLICT (article_id) WHERE applied_at IS NULL DO UPDATE
   SET decision = EXCLUDED.decision, decided_by = EXCLUDED.decided_by,
       note = EXCLUDED.note, decided_at = now()
RETURNING decision_id, article_id, decision, decided_by, note, decided_at,
          applied_at, applied_status, apply_error
"""

_COLS = ("decision_id", "article_id", "decision", "decided_by", "note", "decided_at",
         "applied_at", "applied_status", "apply_error")

# Written out, not joined from _COLS, so the column audit (tests/test_column_states.py)
# sees each read; _row's strict zip fails loudly if the two ever differ in length.
_SELECT = ("SELECT decision_id, article_id, decision, decided_by, note, decided_at, "
           "applied_at, applied_status, apply_error FROM lane_article_decision ")


def _row(r) -> dict:
    d = dict(zip(_COLS, r, strict=True))
    for k in ("decided_at", "applied_at"):
        if d[k] is not None:
            d[k] = d[k].isoformat()
    d["waiting"] = d["applied_at"] is None
    return d


def decide(conn, article_id: int, decision: str, *, by: str, note: str | None,
           known_ids: set[int] | None) -> dict:
    """Store a person's Approve or Reject for one article, replacing their open one.

    Refuses an unknown decision, an empty name, a note over NOTE_MAX, and an
    article the board's copy does not list (`known_ids`; None means the copy could
    not be read, which refuses too: the page offers buttons only on listed
    articles, so an unknown id is a mistake, not a new article)."""
    if decision not in DECISION_STATUS:
        raise DecisionRefused(f"decision must be one of {', '.join(DECISION_STATUS)}; "
                              f"got {decision!r}")
    by = (by or "").strip()
    if not by:
        raise DecisionRefused("type your name: every decision records who made it")
    note = (note or "").strip() or None
    if note is not None and len(note) > NOTE_MAX:
        raise DecisionRefused(f"the note is {len(note)} characters; at most {NOTE_MAX}")
    if known_ids is None or article_id not in known_ids:
        raise DecisionRefused(f"article {article_id} is not in the board's copy of the lane")
    _claim(conn, article_id)
    return _row(conn.execute(_DECIDE_SQL, (article_id, decision, by, note)).fetchone())


def withdraw(conn, article_id: int) -> bool:
    """Take back the open decision on one article before the lane applies it.
    True when there was one. An applied decision is history and stays. Refused
    (DecisionBusy) while the lane is applying it."""
    _claim(conn, article_id)
    cur = conn.execute("DELETE FROM lane_article_decision "
                       "WHERE article_id = %s AND applied_at IS NULL", (article_id,))
    return cur.rowcount > 0


def open_decisions(conn) -> list[dict]:
    """Every decision the lane has not applied yet, oldest first."""
    rows = conn.execute(_SELECT + "WHERE applied_at IS NULL "
                        "ORDER BY decided_at, decision_id").fetchall()
    return [_row(r) for r in rows]


def mark_applied(conn, decision_id: int, *, status: str | None = None,
                 error: str | None = None) -> None:
    """Close one decision: the lane applied it (`status`, the article's status
    after) or could not (`error`). Exactly one of the two. A row already closed is
    left alone, so a sync run twice cannot rewrite history."""
    if (status is None) == (error is None):
        raise ValueError("mark_applied needs exactly one of status and error")
    conn.execute("UPDATE lane_article_decision SET applied_at = now(), "
                 "applied_status = %s, apply_error = %s "
                 "WHERE decision_id = %s AND applied_at IS NULL",
                 (status, error, decision_id))


def decisions_by_article(conn) -> dict[int, dict]:
    """{article_id: its latest decision}: the open one when there is one, else the
    most recently decided."""
    rows = conn.execute(
        "SELECT DISTINCT ON (article_id) decision_id, article_id, decision, decided_by, note, "
        "decided_at, applied_at, applied_status, apply_error FROM lane_article_decision "
        "ORDER BY article_id, (applied_at IS NULL) DESC, decided_at DESC, decision_id DESC"
    ).fetchall()
    return {r[1]: _row(r) for r in rows}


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
