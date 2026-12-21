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

ACCOUNTS (PROPOSED 2026-12-15, feat/browser-sources-admin). The `feed_accounts`
section is not a lane admin read: the sync computes it with the feeds' own code
(collect/browser_feeds/accounts.py board_payload) - each feed's followed accounts,
every account with a post in a kept session, and what the trust rule says of it.
A person's follow / unfollow is a `lane_decision` of kind `account`; the lane
records it, a person does it in the signed-in browser, and the account reads
"by hand" until the copied seed list agrees.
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
            "feeds", "feed_posts", "feed_accounts")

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


#: The statuses the weekly quota draws from. Which posts it holds is marked on
#: each copied post as `in_quota` by the lane (scripts/sync_lane_admin.py
#: feed_quota, with collect/browser_feeds/sample.py quota_members); the board
#: reads the mark and never computes the set (judge/ never imports collect/).
QUOTA_STATUSES = ("SELECTED", "SKIPPED")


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


# ── every other decision (lane_decision), applied by the lane at its next copy ──
#
# PROPOSED 2026-12-15, feat/browser-sources-admin. One table for every kind of
# decision but an article's (which keeps lane_article_decision, #759), one kind at
# a time as the lane learns to apply it. Today: a feed post's verdict.

#: kind -> the decisions it takes. The table's CHECKs hold the same lists
#: (contract/migrations/20261215T1600_lane_decision.sql); the sync holds one
#: applier per kind (scripts/sync_lane_admin.py APPLIERS).
#: kind -> its decisions. `account` is a feed account to follow or unfollow: the
#: lane records it (collect/browser_feeds/accounts.py) and a person does it by hand
#: in the signed-in browser; its target is the account as the feed folds it.
ITEM_DECISIONS = {"post_verdict": ("useful", "not_useful"), "account": ("follow", "unfollow")}

_ITEM_DECIDE_SQL = """
INSERT INTO lane_decision (kind, platform, target, decision, decided_by, note)
VALUES (%s, %s, %s, %s, %s, %s)
ON CONFLICT (kind, platform, target) WHERE applied_at IS NULL DO UPDATE
   SET decision = EXCLUDED.decision, decided_by = EXCLUDED.decided_by,
       note = EXCLUDED.note, decided_at = now()
RETURNING decision_id, kind, platform, target, decision, decided_by, note, decided_at,
          applied_at, applied_status, apply_error
"""

_ITEM_COLS = ("decision_id", "kind", "platform", "target", "decision", "decided_by", "note",
              "decided_at", "applied_at", "applied_status", "apply_error")

# Written out, not joined from _ITEM_COLS, so the column audit sees each read.
_ITEM_SELECT = ("SELECT decision_id, kind, platform, target, decision, decided_by, note, "
                "decided_at, applied_at, applied_status, apply_error FROM lane_decision ")


def post_target(session_id: str, post_id: str) -> str:
    """The `target` of a post's verdict: "<session_id>|<post_id>". A session id
    holds no "|", so the post id is everything after the first one."""
    if not session_id or "|" in session_id or not post_id:
        raise DecisionRefused(f"cannot name the post {session_id!r} / {post_id!r}")
    return f"{session_id}|{post_id}"


def split_target(target: str) -> tuple[str, str]:
    """(session_id, post_id) of a post_verdict target."""
    session_id, _, post_id = target.partition("|")
    return session_id, post_id


def _item_row(r) -> dict:
    d = dict(zip(_ITEM_COLS, r, strict=True))
    for k in ("decided_at", "applied_at"):
        if d[k] is not None:
            d[k] = d[k].isoformat()
    d["waiting"] = d["applied_at"] is None
    return d


def decide_item(conn, kind: str, platform: str, target: str, decision: str, *, by: str,
                note: str | None, known: set[str] | None) -> dict:
    """Store a person's decision on one item, replacing their open one.

    Refuses an unknown kind or decision, a platform that is not a feed, an empty
    name, a note over NOTE_MAX, and an item the board's copy does not list
    (`known`, the targets the copy holds for that platform; None means the copy
    could not be read, which refuses too)."""
    if kind not in ITEM_DECISIONS:
        raise DecisionRefused(f"kind must be one of {', '.join(ITEM_DECISIONS)}; got {kind!r}")
    if decision not in ITEM_DECISIONS[kind]:
        raise DecisionRefused(f"{kind}: decision must be one of "
                              f"{', '.join(ITEM_DECISIONS[kind])}; got {decision!r}")
    if platform not in FEED_PLATFORMS:
        raise DecisionRefused(f"unknown platform {platform!r}")
    by = (by or "").strip()
    if not by:
        raise DecisionRefused("type your name: every decision records who made it")
    note = (note or "").strip() or None
    if note is not None and len(note) > NOTE_MAX:
        raise DecisionRefused(f"the note is {len(note)} characters; at most {NOTE_MAX}")
    if known is None or target not in known:
        raise DecisionRefused(f"{platform} {target!r} is not in the board's copy of the feeds")
    _claim_item(conn, kind, platform, target)
    return _item_row(conn.execute(_ITEM_DECIDE_SQL,
                                  (kind, platform, target, decision, by, note)).fetchone())


def withdraw_item(conn, kind: str, platform: str, target: str) -> bool:
    """Take back the open decision on one item. True when there was one. Refused
    (DecisionBusy) while the lane is applying it."""
    _claim_item(conn, kind, platform, target)
    cur = conn.execute("DELETE FROM lane_decision WHERE kind = %s AND platform = %s "
                       "AND target = %s AND applied_at IS NULL", (kind, platform, target))
    return cur.rowcount > 0


def _claim_item(conn, kind: str, platform: str, target: str) -> None:
    """As `_claim`, for an item decision: lock its open row in the caller's
    transaction, or refuse at once while the lane is applying it."""
    import psycopg

    try:
        conn.execute("SELECT decision_id FROM lane_decision WHERE kind = %s AND platform = %s "
                     "AND target = %s AND applied_at IS NULL FOR UPDATE NOWAIT",
                     (kind, platform, target))
    except psycopg.errors.LockNotAvailable:
        raise DecisionBusy(BUSY) from None


def lock_open_item(conn, decision_id: int) -> dict | None:
    """As `lock_open`, for an item decision: lock it for the length of its apply
    and return it as it is now, or None when it was taken back or closed."""
    r = conn.execute(_ITEM_SELECT + "WHERE decision_id = %s AND applied_at IS NULL FOR UPDATE",
                     (decision_id,)).fetchone()
    return _item_row(r) if r else None


def open_items(conn) -> list[dict]:
    """Every item decision the lane has not applied yet, oldest first."""
    rows = conn.execute(_ITEM_SELECT + "WHERE applied_at IS NULL "
                        "ORDER BY decided_at, decision_id").fetchall()
    return [_item_row(r) for r in rows]


def mark_item_applied(conn, decision_id: int, *, status: str | None = None,
                      error: str | None = None) -> None:
    """Close one item decision with exactly one of `status` (what the lane
    recorded) and `error`. A closed row is left alone."""
    if (status is None) == (error is None):
        raise ValueError("mark_item_applied needs exactly one of status and error")
    conn.execute("UPDATE lane_decision SET applied_at = now(), applied_status = %s, "
                 "apply_error = %s WHERE decision_id = %s AND applied_at IS NULL",
                 (status, error, decision_id))


def items_by_target(conn) -> dict[tuple[str, str, str], dict]:
    """{(kind, platform, target): its latest decision}: the open one when there is
    one, else the most recently decided."""
    rows = conn.execute(
        "SELECT DISTINCT ON (kind, platform, target) decision_id, kind, platform, target, "
        "decision, decided_by, note, decided_at, applied_at, applied_status, apply_error "
        "FROM lane_decision ORDER BY kind, platform, target, (applied_at IS NULL) DESC, "
        "decided_at DESC, decision_id DESC"
    ).fetchall()
    return {(r[1], r[2], r[3]): _item_row(r) for r in rows}


def post_targets(got: dict, platform: str) -> set[str]:
    """The targets the feed-posts copy holds for one platform: what may be decided."""
    block = got["payload"].get(platform) or {}
    return {f"{it['session_id']}|{it['post_id']}"
            for it in block.get("items") or []
            if it.get("session_id") and it.get("post_id") not in (None, "")
            and "|" not in it["session_id"]}


def account_targets(got: dict, platform: str) -> set[str]:
    """The accounts the accounts copy names for one platform: what may be decided."""
    block = got["payload"].get(platform) or {}
    return ({r["account"] for r in block.get("rows") or [] if r.get("account")}
            | set(block.get("followed") or []))


#: What the trust rule suggests that a person can act on (collect/browser_feeds/trust.py).
SUGGESTS = {"promote": "follow", "demote": "unfollow"}

#: What a suggestion rests on, strongest first. `verdicts`: the rule over a
#: person's verdicts. `selection`: the same rule over the feed's own SELECTED /
#: SKIPPED. `look`: not followed, with the contract's `suggest_at_selected`
#: SELECTED posts, below the rule's bar (a count, never a rate).
SUGGESTION_BASES = ("verdicts", "selection", "look")


def account_suggestion(row: dict) -> tuple[str | None, str | None]:
    """(follow / unfollow / None, what it rests on) for one account row.

    A person's verdicts are asked first, then the feed's selection, then the
    below-the-bar mark. A copy from before `selection` and `worth_a_look`
    existed carries neither, and then only the verdicts can suggest (rule 6:
    a missing reading is not "nothing to suggest by it")."""
    for basis in ("verdicts", "selection"):
        s = SUGGESTS.get(row.get(f"tag_{basis}"))
        if s:
            return s, basis
    if row.get("worth_a_look") is True:
        return "follow", "look"
    return None, None

#: The account list's filters, in the order the page offers them.
ACCOUNT_SHOWS = ("all", "followed", "not_followed", "suggested", "found", "open")


def _account_state(row: dict, d: dict | None, by_hand: set[str]) -> str | None:
    """Where a decision on this account stands, or None when there is none to show:
    decided (waits for the lane) / error (the lane could not record it; decide
    again) / by_hand (recorded on the lane's machine; someone follows or unfollows
    it in the browser, then the seed list says so)."""
    if d and d["waiting"]:
        return "decided"
    if d and d.get("apply_error"):
        return "error"
    if row["account"] in by_hand:
        return "by_hand"
    return None


def feed_accounts(got: dict, *, platform: str, item_decisions: dict | None,
                  show: str = "all", q: str | None = None) -> dict:
    """One feed's accounts for Admin -> Browser sources -> <platform> -> Accounts.

    `followed` None means the lane's machine has no seed list for this feed, which
    is not "follows nobody" (rule 6); every count is over the accounts the copy
    names, which are the followed ones, every account with a post in a kept
    session and, on a searched platform, every account a keyword search found
    (rule 7: the page says so). `search` is None on a platform not searched."""
    if show not in ACCOUNT_SHOWS:
        raise ValueError(f"show must be one of {', '.join(ACCOUNT_SHOWS)}")
    block = got["payload"].get(platform)
    if block is None:
        return {"platform": platform, "rule": None, "followed": None, "rows": [], "total": 0,
                "counts": None, "search": None, "keyword_library": None,
                "quotes_recorded": None, "copy": got["copy"]}
    idec = item_decisions or {}
    by_hand = set(block.get("waiting") or [])
    lane = {e["account"]: e for e in block.get("decided") or []}
    rows = []
    for r in block.get("rows") or []:
        d = idec.get(("account", platform, r["account"]))
        suggests, basis = account_suggestion(r)
        rows.append({**r, "suggests": suggests, "suggests_from": basis,
                     "decision": d, "lane_decision": lane.get(r["account"]),
                     "state": _account_state(r, d, by_hand)})
    counts = {"all": len(rows),
              "followed": sum(1 for r in rows if r["followed"]),
              "not_followed": sum(1 for r in rows if not r["followed"]),
              "suggested": sum(1 for r in rows if r["suggests"]),
              "found": sum(1 for r in rows if r.get("found")),
              "open": sum(1 for r in rows if r["state"])}
    keep = {"all": lambda r: True,
            "followed": lambda r: r["followed"],
            "not_followed": lambda r: not r["followed"],
            "suggested": lambda r: bool(r["suggests"]),
            "found": lambda r: bool(r.get("found")),
            "open": lambda r: bool(r["state"])}[show]
    rows = [r for r in rows if keep(r) and _has(q, r["account"])]
    if show == "found":
        # Most found posts first: the count is on every row, so the order is
        # checkable against it (no score).
        rows.sort(key=lambda r: (-r["found"]["posts"], r["account"]))
    followed = block.get("followed")
    return {"platform": platform, "rule": block.get("rule"),
            "followed": None if followed is None else len(followed),
            "rows": rows, "total": len(rows), "counts": counts,
            "search": block.get("search"), "keyword_library": block.get("keyword_library"),
            # None on a copy made before the lane said which feeds record quotes.
            "quotes_recorded": block.get("quotes_recorded"),
            "copy": got["copy"]}


# ── To do: everything that waits on a person, the platforms side by side ────

#: The platforms in the order the rail lists them, every one at the same weight.
#: YouTube's work is its articles; each feed's is its selected posts.
TODO_PLATFORMS = ("youtube", "x", "reddit", "github", "dailydev", "substack", "medium")

#: How long a decided item stays under "Decided" once the lane has applied it.
DECIDED_DAYS = 7


def _turns(queues: dict[str, list]) -> list:
    """The platforms take turns: one item from each in rail order, then again, so
    no platform waits behind another's whole queue."""
    out, i = [], 0
    while any(i < len(q) for q in queues.values()):
        for p in TODO_PLATFORMS:
            q = queues.get(p) or []
            if i < len(q):
                out.append(q[i])
        i += 1
    return out


def _recent(d: dict, now: datetime) -> bool:
    t = _started(d.get("decided_at"))
    return t is not None and t >= now - timedelta(days=DECIDED_DAYS)


def _account_items(p: str, block: dict, idec: dict, now: datetime,
                   decided: list[dict]) -> list[dict]:
    """A feed's accounts the trust rule suggests following or unfollowing that no
    person has decided on yet. A board decision waiting for the lane goes to
    `decided`; one the lane could not record comes back with its error."""
    lane = {e["account"] for e in block.get("decided") or []}
    q = []
    for r in block.get("rows") or []:
        d = idec.get(("account", p, r["account"]))
        s, basis = account_suggestion(r)
        item = {"key": f"account:{p}:{r['account']}", "kind": "account", "platform": p,
                "target": r["account"], "suggests": s, "suggests_from": basis,
                "followed": r.get("followed"),
                "seen": r.get("seen"), "verdicts": r.get("verdicts"), "jev": r.get("jev"),
                "selection": r.get("selection"), "quoted_by": r.get("quoted_by"),
                "decision": d}
        if d and d["waiting"]:
            decided.append(item)
        elif d and not d.get("apply_error"):
            if _recent(d, now):
                decided.append(item)
        elif s and r["account"] not in lane:
            q.append(item)
    return q


class QuotaMismatch(ValueError):
    """The feeds' copies name different quota rules: a copy half-updated across a
    contract change. The route answers 409 with this message (#764 review)."""


def _one_rule(rules: dict[str, dict | None]) -> dict | None:
    """The quota rule the feeds' copies name: {selected, skipped}, or None when
    none names one. The contract has one rule for every feed, so two different
    ones mean copies from two contract versions, which is refused, not picked."""
    named = {(r.get("selected"), r.get("skipped")) for r in rules.values() if r}
    if len(named) > 1:
        raise QuotaMismatch(f"the feeds' copies name different quota rules {sorted(named)}; "
                            "copy again from one checkout (scripts/sync_lane_admin.py --write)")
    if not named:
        return None
    sel, skip = named.pop()
    return {"selected": sel, "skipped": skip}


def todo(articles_got: dict, posts_got: dict, browser_got: dict | None, *,
         article_decisions: dict[int, dict] | None, item_decisions: dict | None,
         accounts_got: dict | None = None, channels: dict | None = None,
         trust_decides: bool = False,
         now: datetime | None = None, days: int | None = None) -> dict:
    """The To do page: a queue of what waits on a person, the platforms taking
    turns, and what was decided lately.

    WAITS ON A PERSON: a YouTube article in `waiting`; a feed post in its week's
    quota that has no verdict and whose text the copy still holds. The quota
    (contract review.quota: a fixed random few SELECTED and SKIPPED posts per
    platform per week) is marked on each copied post as `in_quota` by the lane
    (scripts/sync_lane_admin.py feed_quota); this reads the mark. Nothing waiting
    is silently left out (rule 4): a post outside the quota is counted as
    `outside_quota` (it can still be judged on its platform's Select stage), a
    judged one as `judged_outside` (set aside by the measure), and a post in a
    copy made before the lane marked the quota as `unmarked`, never queued on a
    guess (rule 12). A post item carries neither its status
    nor selection's reason, so neither steers the verdict that measures them.
    A post whose text was cleared cannot be read, so it is counted apart as
    `cleared`, never silently left out. An item whose decision waits for the lane
    leaves the queue for "Decided"; one the lane could not apply comes back to the
    queue with its error.

    `article_decisions` / `item_decisions` None means this database cannot record
    that kind yet: the items still show, and `decides` says which kinds can be
    decided (rule 6: "cannot record" is not "nothing decided"). `browser_got` None
    means no browser copy: each platform's `state` is then None, not "ready".

    `channels` is judge/lane_trust.py todo_part: the YouTube channels suggested for
    trust or for taking it away, ahead of the articles in YouTube's turn. None
    means the suggestions were not computed; `trust_decides` says whether this
    database can record an answer (lane_trust_decision exists)."""
    now = now or datetime.now(UTC)
    posts = blank_old_text(posts_got["payload"], now=now,
                           days=days if days is not None else retention_days())
    adec = article_decisions or {}
    idec = item_decisions or {}
    states = {p.get("platform"): p
              for p in ((browser_got or {}).get("payload") or {}).get("platforms") or []}
    accounts = (accounts_got or {}).get("payload") or {}

    queues: dict[str, list] = {}
    decided: list[dict] = []
    summary: dict[str, dict] = {}

    arts = sorted(articles_got["payload"].get("items") or [],
                  key=lambda a: (a.get("created_at") or "", a.get("article_id") or 0))
    q, waiting_lane = [], 0
    for a in arts:
        d = adec.get(a.get("article_id"))
        item = {"key": f"article:{a.get('article_id')}", "kind": "article", "platform": "youtube",
                "article_id": a.get("article_id"), "title": a.get("title"),
                "channel": a.get("channel"), "yt_video_id": a.get("yt_video_id"),
                "duration_sec": a.get("duration_sec"), "created_at": a.get("created_at"),
                "skip_sample": a.get("skip_sample"), "video_format": a.get("video_format"),
                "decision": d}
        if d and d["waiting"]:
            waiting_lane += 1
            decided.append(item)
        elif a.get("status") == "waiting":
            q.append(item)
        elif d and _recent(d, now):
            decided.append(item)
    cq = (channels or {}).get("queue") or []
    for it in (channels or {}).get("decided") or []:
        decided.append(it)
        waiting_lane += 1 if it["decision"]["waiting"] else 0
    queues["youtube"] = cq + q
    summary["youtube"] = {"waiting": len(cq) + len(q), "waiting_lane": waiting_lane,
                          "cleared": 0, "accounts": None, "by_hand": None,
                          "channels": len(cq) if channels and channels.get("available")
                          else None}

    rules = {}
    for p in FEED_PLATFORMS:
        block = posts.get(p) or {}
        rules[p] = block.get("quota")
        rows = sorted(block.get("items") or [],
                      key=lambda x: (x.get("started_at") or "", -(x.get("position") or 0)),
                      reverse=True)
        q, waiting_lane, cleared, outside, judged_outside, unmarked = [], 0, 0, 0, 0, 0
        for x in rows:
            if x.get("status") not in QUOTA_STATUSES or not x.get("session_id"):
                continue
            mark = x.get("in_quota")
            target = f"{x['session_id']}|{x.get('post_id')}"
            d = idec.get(("post_verdict", p, target))
            item = {"key": f"post:{p}:{target}", "kind": "post", "platform": p,
                    "target": target, "author": x.get("author"),
                    "community": x.get("community"), "post_kind": x.get("kind"),
                    "created_at": x.get("created_at"), "time_text": x.get("time_text"),
                    "started_at": x.get("started_at"), "text": x.get("text"),
                    "text_cut": x.get("text_cut"), "engagement": x.get("engagement"),
                    "url": x.get("url"), "verdict": x.get("verdict"), "decision": d}
            if d and d["waiting"]:
                waiting_lane += 1
                decided.append(item)
            elif x.get("verdict"):
                judged_outside += mark is False
                if d and _recent(d, now):
                    decided.append(item)
            elif mark is None:
                unmarked += 1          # a copy made before the lane marked the quota
            elif mark is False:
                outside += 1
            elif x.get("text_cleared"):
                cleared += 1
            else:
                q.append(item)
        acc = accounts.get(p)
        before = len(decided)
        aq = _account_items(p, acc, idec, now, decided) if acc else []
        waiting_lane += sum(1 for it in decided[before:] if it["decision"]["waiting"])
        queues[p] = q + aq
        summary[p] = {"waiting": len(q) + len(aq), "waiting_lane": waiting_lane,
                      "cleared": cleared, "outside_quota": outside,
                      "judged_outside": judged_outside, "unmarked": unmarked,
                      "accounts": len(aq) if acc else None,
                      "by_hand": len(acc.get("waiting") or []) if acc else None}

    platforms = []
    for p in TODO_PLATFORMS:
        st = states.get(p)
        platforms.append({**summary[p], "platform": p,
                          "state": st.get("state") if st else None,
                          "paused_reason": (st.get("paused") or {}).get("reason") if st else None})

    decided.sort(key=lambda it: it["decision"].get("decided_at") or "", reverse=True)
    return {
        "platforms": platforms,
        "items": _turns(queues),
        "decided": decided,
        "decides": {"article": article_decisions is not None,
                    "post_verdict": item_decisions is not None,
                    "account": item_decisions is not None,
                    "channel": trust_decides},
        "trust": None if channels is None else {
            k: channels[k] for k in ("available", "why", "selection_why", "withheld", "rule")},
        # The rule the post queue was drawn by, as the lane's copy names it, for
        # the page to say in words (web/src/ytlane/Todo.jsx, "Posts to judge").
        # None when no feed's copy names one yet; the page then says so.
        "quota": _one_rule(rules),
        "copy": articles_got["copy"],
        "posts_copy": posts_got["copy"],
        "browser_copy": (browser_got or {}).get("copy"),
        "accounts_copy": (accounts_got or {}).get("copy"),
    }
