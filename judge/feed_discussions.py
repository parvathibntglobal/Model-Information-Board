"""THE LATEST DISCUSSIONS PAGE (/ai-discussions; PROPOSED 2026-12-21, anooj,
feat/public-discussions; for Parvathi's review, stacked on the PR adding
contract/feed_discussions.yaml, which merges first: #811, condition 1).

The browser feeds choose WHICH posts; a person picks each one in Admin; only the
platform's official embed, or a title, author, date and link that code took
from the post's official source, is what a reader sees. Text the browser read
never reaches a public payload, and neither does the selection's reason or
importance (CLAUDE.md, the fifth exception, condition 6, as amended; contract/
publication.yaml `discussions_page`). Argument:
docs/proposals/public-latest-discussions.md.

WHO WRITES WHAT
  scripts/sync_lane_admin.py   on the feeds' machine: the sessions
                               (`write_sessions`) and the candidates, with
                               their official fields fetched there
                               (collect/browser_feeds/discussions.py,
                               `write_candidates`). A candidate a person has
                               decided on is never overwritten.
  judge/app.py                 Admin: a pick, a strike or a withdrawal
                               (`decide`), each an API write, which empties the
                               public pages' cache (contract/page_cache.yaml).

THE PUBLIC READ SELECTS ONLY `PUBLIC_COLUMNS`. The selection's reason, the
post's first 280 characters and its importance are never selected there, and
tests/test_feed_discussions.py pins both that and the payload's keys
(Parvathi, #811, condition 3).

NOTHING HERE HAS A DEFAULT (rules 5, 6 and 12): a missing or wrong key in
either contract raises `NotConfigured`, and the page says it is not configured.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "contract" / "feed_discussions.yaml"
PUBLICATION = ROOT / "contract" / "publication.yaml"

#: The platforms the table's CHECK allows (migrations 20261221T1600, and
#: 20261221T1900 for daily.dev).
TABLE_PLATFORMS = ("x", "reddit", "substack", "github", "dailydev")
#: How each platform's post reaches the page (contract `platforms`).
SOURCES = ("embed", "rss", "rest_api", "dailydev_api")
#: A source that only one platform's posts can be asked of: daily.dev's API
#: takes a daily.dev post id, and any other platform's id would be a wasted
#: request at best (rule 12), so the pairing is fixed both ways.
ONE_PLATFORM_SOURCES = {"dailydev_api": "dailydev"}
STATES = ("candidate", "picked", "struck", "withdrawn", "no_official_source")
ACTIONS = ("pick", "strike", "withdraw")
#: Where each platform's post time comes from (the table's `posted_at_from`).
POSTED_AT_FROM = {"x": "x_post_id", "reddit": "feed_record", "substack": "rss",
                  "github": "github_api", "dailydev": "dailydev_api"}
#: Official-source platforms whose source may name no author: daily.dev names
#: none for most posts it collects from a publisher's feed, and the page then
#: shows the source alone. Every other official field is still required.
AUTHOR_OPTIONAL = ("dailydev",)
#: Shown only with a link to the ORIGINAL article beside the platform's own page:
#: daily.dev's terms permit showing its API's data "with attribution to daily.dev
#: and a link to the original source" (section 18.3(vi), read 2026-12-22).
ORIGINAL_LINK_REQUIRED = ("dailydev",)
#: A time only the browser read can give: it may decide WHICH posts are offered
#: (the age limit), never be shown (contract `shown_time`, Parvathi #817).
BROWSER_READ_TIME = "feed_record"
#: Which time a row shows (contract `shown_time`).
SHOWN_TIMES = ("posted", "picked")

_INT_KEYS = ("max_age_days", "daily_cap", "window_days", "counts_days",
             "feeds_stale_after_hours", "home_rail_count", "review_after_days",
             "dailydev_requests_per_day")

#: THE ONLY COLUMNS THE PUBLIC READ SELECTS. `url` is sent only for a platform
#: shown by its official source, where it is that source's own link; an embed
#: is built from the post id alone.
#: `posted_at` is SELECTED for every row but reaches the payload only where it
#: came from an official source (`public_item`): Reddit's is the browser read's.
PUBLIC_COLUMNS = ("platform", "post_id", "url", "posted_at", "decided_at", "official_title",
                  "official_author", "official_source_name", "official_source_url")
#: Never in a public read: for the person picking, in Admin only.
ADMIN_ONLY_COLUMNS = ("candidate_reason", "candidate_excerpt", "importance")

_X_ID = re.compile(r"^\d{1,25}$")
_REDDIT_ID = re.compile(r"^(?:t3_)?([a-z0-9]{1,16})$", re.IGNORECASE)


class NotConfigured(ValueError):
    """A contract key is missing or wrong: nothing is shown (rule 12)."""


class DecisionRefused(ValueError):
    """A pick, strike or withdrawal the rules do not allow; the reason says which."""


@dataclass(frozen=True)
class Config:
    platforms: dict[str, str]
    max_age_days: int
    daily_cap: int
    window_days: int
    counts_days: int
    feeds_stale_after_hours: int
    home_rail_count: int
    review_after_days: int
    #: requests to daily.dev's Public API per UTC day (its free plan: 200 a month)
    dailydev_requests_per_day: int
    embed_only: tuple[str, ...]
    official_source_only: tuple[str, ...]
    held: tuple[str, ...]
    #: platform -> "posted" | "picked": the time its row shows and is ordered by.
    shown_time: dict[str, str]
    #: What launch waits for; None once launched (publication.yaml).
    held_until: str | None


def load(path: Path = CONTRACT, publication: Path = PUBLICATION) -> Config:
    """Both contracts, checked against each other. Every key required."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        pub = (yaml.safe_load(publication.read_text(encoding="utf-8")) or {}).get(
            "discussions_page")
    except FileNotFoundError as exc:
        raise NotConfigured(f"{exc.filename} is missing") from exc
    if not isinstance(raw, dict):
        raise NotConfigured(f"{path.name} is not a mapping")
    ints = {}
    for k in _INT_KEYS:
        v = raw.get(k)
        if isinstance(v, bool) or not isinstance(v, int) or v <= 0:
            raise NotConfigured(f"{path.name}: {k} must be a positive whole number")
        ints[k] = v
    platforms = raw.get("platforms")
    if not isinstance(platforms, dict) or not platforms:
        raise NotConfigured(f"{path.name}: platforms must be a non-empty mapping")
    for p, src in platforms.items():
        if p not in TABLE_PLATFORMS:
            raise NotConfigured(f"{path.name}: platform {p!r} is not one the table takes "
                                f"({', '.join(TABLE_PLATFORMS)})")
        if src not in SOURCES:
            raise NotConfigured(f"{path.name}: platforms.{p} must be one of {', '.join(SOURCES)}")
        for only_src, only_p in ONE_PLATFORM_SOURCES.items():
            if (src == only_src) != (p == only_p):
                raise NotConfigured(f"{path.name}: {only_src} is the source of {only_p} "
                                    f"posts only, and {only_p} has no other (platforms.{p})")
    if not isinstance(pub, dict):
        raise NotConfigured(f"{publication.name}: discussions_page is missing")
    lists = {}
    for k in ("embed_only", "official_source_only", "held"):
        v = pub.get(k)
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            raise NotConfigured(f"{publication.name}: discussions_page.{k} must be a list")
        lists[k] = tuple(v)
    for k, want in (("embeds_load", "on_request"), ("prerender_posts", False),
                    ("withdrawal", "by_person_with_reason")):
        got = pub.get(k)
        if type(got) is not type(want) or got != want:  # 0 is not False
            raise NotConfigured(f"{publication.name}: discussions_page.{k} must be {want!r}; "
                                "the code does nothing else")
    shown = raw.get("shown_time")
    if not isinstance(shown, dict) or set(shown) != set(platforms):
        raise NotConfigured(f"{path.name}: shown_time must name exactly the listed platforms")
    for p, when in shown.items():
        if when not in SHOWN_TIMES:
            raise NotConfigured(f"{path.name}: shown_time.{p} must be one of "
                                f"{', '.join(SHOWN_TIMES)}")
        if when == "posted" and POSTED_AT_FROM[p] == BROWSER_READ_TIME:
            raise NotConfigured(f"{path.name}: shown_time.{p} cannot be 'posted': {p}'s post "
                                "time comes only from the browser read, which never supplies "
                                "what the page shows")
    if "held_until" not in pub:
        raise NotConfigured(f"{publication.name}: discussions_page.held_until is missing "
                            "(null means launched)")
    held_until = pub["held_until"]
    if held_until is not None and (not isinstance(held_until, str) or not held_until.strip()):
        raise NotConfigured(f"{publication.name}: discussions_page.held_until must be null "
                            "or say what launch waits for")
    for p, src in platforms.items():
        if p in lists["held"]:
            raise NotConfigured(f"{p} is held in {publication.name} and listed in {path.name}")
        if src == "embed" and p not in lists["embed_only"]:
            raise NotConfigured(f"{p} is shown by embed in {path.name} but is not in "
                                f"{publication.name} discussions_page.embed_only")
        if src != "embed" and p not in lists["official_source_only"]:
            raise NotConfigured(f"{p} is shown from its official source in {path.name} but is "
                                f"not in {publication.name} discussions_page.official_source_only")
    return Config(platforms=dict(platforms), **ints, **lists, shown_time=dict(shown),
                  held_until=held_until)


# ── what the feeds' machine writes ────────────────────────────────────────────

_SESSION_SQL = """
INSERT INTO feed_discussion_session (session_id, platform, started_at, outcome,
                                     posts_read, posts_selected)
VALUES (%(session_id)s, %(platform)s, %(started_at)s, %(outcome)s, %(posts_read)s,
        %(posts_selected)s)
ON CONFLICT (session_id) DO UPDATE
   SET outcome = EXCLUDED.outcome, posts_read = EXCLUDED.posts_read,
       posts_selected = EXCLUDED.posts_selected, written_at = now()
"""


def write_sessions(conn, sessions: list[dict]) -> int:
    for s in sessions:
        conn.execute(_SESSION_SQL, s)
    return len(sessions)


#: A row a person has decided on (picked, struck, withdrawn) is never touched:
#: only a candidate or a post with no official source is refreshed.
#: WRITTEN OUT, NOT ASSEMBLED: scripts/audit_columns.py reads SQL from string
#: literals, and a statement built from a column list at run time reported
#: every column here as never written (#817 CI, 2026-12-21).
_CANDIDATE_SQL = """
INSERT INTO feed_discussion (platform, post_id, url, posted_at, posted_at_from, session_id,
                             selected_at, importance, official_title, official_author,
                             official_source_name, official_fetched_at, official_source_url,
                             candidate_reason, candidate_excerpt, state, no_source_reason)
VALUES (%(platform)s, %(post_id)s, %(url)s, %(posted_at)s, %(posted_at_from)s, %(session_id)s,
        %(selected_at)s, %(importance)s, %(official_title)s, %(official_author)s,
        %(official_source_name)s, %(official_fetched_at)s, %(official_source_url)s,
        %(candidate_reason)s, %(candidate_excerpt)s, %(state)s, %(no_source_reason)s)
ON CONFLICT (platform, post_id) DO UPDATE
   SET url = EXCLUDED.url, posted_at = EXCLUDED.posted_at,
       posted_at_from = EXCLUDED.posted_at_from, session_id = EXCLUDED.session_id,
       selected_at = EXCLUDED.selected_at, importance = EXCLUDED.importance,
       official_title = EXCLUDED.official_title, official_author = EXCLUDED.official_author,
       official_source_name = EXCLUDED.official_source_name,
       official_fetched_at = EXCLUDED.official_fetched_at,
       official_source_url = EXCLUDED.official_source_url,
       candidate_reason = EXCLUDED.candidate_reason,
       candidate_excerpt = EXCLUDED.candidate_excerpt, state = EXCLUDED.state,
       no_source_reason = EXCLUDED.no_source_reason, written_at = now()
 WHERE feed_discussion.state IN ('candidate', 'no_official_source')
RETURNING (xmax = 0) AS inserted
"""


def write_candidates(conn, rows: list[dict]) -> dict[str, int]:
    """{'new', 'refreshed', 'kept'}: kept = a row a person already decided on."""
    out = {"new": 0, "refreshed": 0, "kept": 0}
    for r in rows:
        if r["state"] not in ("candidate", "no_official_source"):
            raise ValueError(f"the feeds' machine writes candidates only, not {r['state']!r}")
        excerpt = r.get("candidate_excerpt")
        # Only daily.dev's API gives an original article's link; for the other
        # platforms the key is absent and the column stays NULL.
        got = conn.execute(_CANDIDATE_SQL, {
            **r, "official_source_url": r.get("official_source_url"),
            "candidate_excerpt": excerpt[:280] if excerpt else excerpt}).fetchone()
        if got is None:
            out["kept"] += 1
        elif got[0]:
            out["new"] += 1
        else:
            out["refreshed"] += 1
    return out


def clear_old_text(conn, *, days: int, now: datetime | None = None) -> int:
    """Blank the reason and excerpt of candidates selected longer ago than the
    feeds' retention (nightly, scripts/sync_lane_admin.py --clear-old-text). The
    Admin read blanks them as well, so a missed night keeps nothing on screen."""
    cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
    return conn.execute(
        "UPDATE feed_discussion SET candidate_reason = NULL, candidate_excerpt = NULL "
        "WHERE selected_at < %s AND (candidate_reason IS NOT NULL "
        "OR candidate_excerpt IS NOT NULL)", (cutoff,)).rowcount


def clear_dailydev_copy(conn, *, days: int, now: datetime | None = None) -> int:
    """Blank what daily.dev's API returned (title, author, source, original
    link) on rows past the page's window, `window_days` (nightly, beside
    clear_old_text). daily.dev's terms forbid a "standing copy" of its data
    (section 18.3(iii), read 2026-12-22; #823 review), and past the window no
    page shows the row. The fetch time stays, so a blanked picked row is told
    apart from one never fetched (the table's CHECK). A row's age is its
    post's own time, or when the feed selected it if that is unknown."""
    cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
    return conn.execute(
        "UPDATE feed_discussion SET official_title = NULL, official_author = NULL, "
        "official_source_name = NULL, official_source_url = NULL "
        "WHERE platform = 'dailydev' AND coalesce(posted_at, selected_at) < %s "
        "AND (official_title IS NOT NULL OR official_author IS NOT NULL "
        "OR official_source_name IS NOT NULL OR official_source_url IS NOT NULL)",
        (cutoff,)).rowcount


# ── the public read ───────────────────────────────────────────────────────────

#: Each row's shown time (contract `shown_time`) is the one it is filtered and
#: ordered by, so the order a reader sees is the order of the dates on screen.
_PUBLIC_SQL = (
    f"SELECT {', '.join(PUBLIC_COLUMNS)}, "
    "CASE WHEN platform = ANY(%(picked)s) THEN decided_at ELSE posted_at END AS shown_at "
    "FROM feed_discussion WHERE state = 'picked' "
    "AND CASE WHEN platform = ANY(%(picked)s) THEN decided_at ELSE posted_at END >= %(since)s "
    "ORDER BY shown_at DESC, platform, post_id"
)


def _iso(v: Any) -> str | None:
    # Always UTC: the database hands back the SESSION's offset (+05:30 on a
    # machine in India), so without this the payload's text would depend on
    # where the backend runs. timestamptz only, so a naive value is a bug.
    if not isinstance(v, datetime):
        return None
    if v.tzinfo is None:
        raise ValueError("a naive datetime reached the discussions payload")
    return v.astimezone(UTC).isoformat()


def _embed(platform: str, post_id: str) -> dict | None:
    """The embed's id-only shape (web/src/evidence/parts.jsx embedMarkup)."""
    if platform == "x" and _X_ID.match(post_id):
        return {"platform": "x", "status_id": post_id}
    m = _REDDIT_ID.match(post_id) if platform == "reddit" else None
    return {"platform": "reddit", "post_id": m.group(1).lower()} if m else None


def public_item(cfg: Config, row: dict) -> dict | None:
    """One picked post as the page shows it, or None when it cannot be shown in
    its platform's permitted form (counted by the caller, never shown another way)."""
    p = row["platform"]
    src = cfg.platforms.get(p)
    if src is None:  # a platform taken off the contract: not shown
        return None
    time_is = cfg.shown_time[p]
    shown = row["decided_at"] if time_is == "picked" else row["posted_at"]
    if shown is None:
        return None
    base = {"platform": p, "time": _iso(shown), "time_is": time_is}
    if p == "github":
        # GitHub's own `pushed_at`, labelled as such beside the pick date.
        base["last_pushed_at"] = _iso(row["posted_at"])
    if src == "embed":
        embed = _embed(p, row["post_id"])
        return {**base, "form": "embed", "embed": embed} if embed else None
    needed = ("official_title", "official_source_name", "url") + (
        () if p in AUTHOR_OPTIONAL else ("official_author",)) + (
        ("official_source_url",) if p in ORIGINAL_LINK_REQUIRED else ())
    if not all(row.get(k) for k in needed):
        return None
    links = ("url",) + (("official_source_url",) if p in ORIGINAL_LINK_REQUIRED else ())
    if not all(str(row[k]).startswith("https://") for k in links):
        return None
    # `author` is None only for a platform in AUTHOR_OPTIONAL whose source named
    # none: the page then shows the source alone, never a stand-in name.
    item = {**base, "form": "official", "title": row["official_title"],
            "author": row.get("official_author") or None,
            "source_name": row["official_source_name"], "url": row["url"]}
    if p in ORIGINAL_LINK_REQUIRED:
        # daily.dev's terms (18.3(vi)): shown "with attribution to daily.dev and
        # a link to the original source". The page says "via daily.dev" and
        # links this beside daily.dev's own post page (`url`).
        item["source_url"] = row["official_source_url"]
    return item


def feeds_state(conn, cfg: Config, now: datetime) -> dict:
    """When the feeds last read, over the listed platforms, and whether that is
    too long ago (rule 4: a stall must not read as a quiet day)."""
    last = conn.execute(
        "SELECT max(started_at) FROM feed_discussion_session "
        "WHERE outcome = 'ok' AND platform = ANY(%s)", (list(cfg.platforms),)).fetchone()[0]
    stale = last is None or now - last > timedelta(hours=cfg.feeds_stale_after_hours)
    return {"last_read_at": _iso(last), "stale": stale,
            "stale_after_hours": cfg.feeds_stale_after_hours}


def counts(conn, cfg: Config, now: datetime) -> dict:
    """The page's one line, totals only: picked, selected and read over
    `counts_days`. No per-platform split is computed, so none can be sent."""
    since = now - timedelta(days=cfg.counts_days)
    picked = conn.execute(
        "SELECT count(*) FROM feed_discussion WHERE state = 'picked' AND decided_at >= %s "
        "AND platform = ANY(%s)", (since, list(cfg.platforms))).fetchone()[0]
    read, selected = conn.execute(
        "SELECT coalesce(sum(posts_read), 0), coalesce(sum(posts_selected), 0) "
        "FROM feed_discussion_session WHERE started_at >= %s AND platform = ANY(%s)",
        (since, list(cfg.platforms))).fetchone()
    return {"picked": picked, "selected": int(selected), "read": int(read),
            "days": cfg.counts_days}


def public_view(conn, cfg: Config, *, now: datetime | None = None,
                limit: int | None = None) -> dict:
    """The page's payload (or the home rail's, with `limit`). Newest first by
    each row's shown time; no score is read or sent (rule 3). `held_until`
    says what launch waits for: the page says so and the rail draws nothing."""
    now = now or datetime.now(UTC)
    picked = [p for p, w in cfg.shown_time.items() if w == "picked"]
    cur = conn.execute(_PUBLIC_SQL, {"picked": picked,
                                     "since": now - timedelta(days=cfg.window_days)})
    names = [d.name for d in cur.description]
    items, not_shown = [], 0
    for r in cur.fetchall():
        item = public_item(cfg, dict(zip(names, r, strict=True)))
        if item is None:
            not_shown += 1
        else:
            items.append(item)
    if limit is not None:
        items = items[:limit]
    return {"items": items, "not_shown": not_shown, "window_days": cfg.window_days,
            "counts": counts(conn, cfg, now), "feeds": feeds_state(conn, cfg, now),
            "held_until": cfg.held_until}


# ── Admin ────────────────────────────────────────────────────────────────────

#: Every row of the listed platforms that Admin lists, its text blanked past
#: retention here as well as nightly (rule 12: a missed night must not keep
#: text on screen).
_ADMIN_SQL = (
        "SELECT platform, post_id, url, posted_at, posted_at_from, session_id, selected_at, "
        "importance, official_title, official_author, official_source_name, "
        "official_fetched_at, official_source_url, "
        "CASE WHEN selected_at >= %(cutoff)s THEN candidate_reason END AS candidate_reason, "
        "CASE WHEN selected_at >= %(cutoff)s THEN candidate_excerpt END AS candidate_excerpt, "
        "state, no_source_reason, decided_by, decided_at, note "
        "FROM feed_discussion WHERE platform = ANY(%(platforms)s) "
        "AND (state IN ('candidate', 'no_official_source') AND selected_at >= %(offer_since)s "
        "     OR state IN ('picked', 'struck', 'withdrawn') AND decided_at >= %(decided_since)s) "
        "ORDER BY platform, importance DESC NULLS LAST, posted_at DESC NULLS LAST")


def picks_today(conn, now: datetime) -> int:
    day = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return conn.execute("SELECT count(*) FROM feed_discussion WHERE state = 'picked' "
                        "AND decided_at >= %s", (day,)).fetchone()[0]


def admin_view(conn, cfg: Config, *, retention_days: int, now: datetime | None = None) -> dict:
    """Admin -> Browser sources -> To do -> Feed picks: today's candidates by
    platform (ordered by the selection's importance HERE ONLY), the posts with
    no official source and why, the recent picks, and today's count against the cap."""
    now = now or datetime.now(UTC)
    cur = conn.execute(_ADMIN_SQL, {
        "cutoff": now - timedelta(days=retention_days),
        "platforms": list(cfg.platforms),
        "offer_since": now - timedelta(days=cfg.max_age_days),
        "decided_since": now - timedelta(days=cfg.window_days)})
    names = [d.name for d in cur.description]
    rows = [dict(zip(names, r, strict=True)) for r in cur.fetchall()]
    age_floor = now - timedelta(days=cfg.max_age_days)
    candidates: dict[str, list] = {p: [] for p in cfg.platforms}
    no_source: dict[str, list] = {p: [] for p in cfg.platforms}
    decided = []
    for r in rows:
        out = {k: (_iso(v) if isinstance(v, datetime) else v) for k, v in r.items()}
        out["form"] = "embed" if cfg.platforms[r["platform"]] == "embed" else "official"
        if r["state"] == "candidate":
            # too old by the post's own time: offered no more (it can no longer be picked)
            if r["posted_at"] is not None and r["posted_at"] >= age_floor:
                candidates[r["platform"]].append(out)
        elif r["state"] == "no_official_source":
            no_source[r["platform"]].append(out)
        else:
            decided.append(out)
    decided.sort(key=lambda d: d["decided_at"] or "", reverse=True)
    return {"candidates": candidates, "no_official_source": no_source, "decided": decided,
            "today": {"picked": picks_today(conn, now), "cap": cfg.daily_cap},
            "max_age_days": cfg.max_age_days, "retention_days": retention_days,
            "feeds": feeds_state(conn, cfg, now), "platforms": cfg.platforms}


def decide(conn, cfg: Config, platform: str, post_id: str, action: str, *, by: str,
           note: str | None = None, now: datetime | None = None) -> dict:
    """A person's pick, strike or withdrawal. Checked here, in one transaction:
    a pick needs a candidate that is still young enough and can be shown in its
    platform's form, and today's picks under the cap; a withdrawal needs the
    reason (a poster's request); a strike needs a picked post."""
    now = now or datetime.now(UTC)
    if action not in ACTIONS:
        raise DecisionRefused(f"action must be one of {', '.join(ACTIONS)}")
    if not (by or "").strip():
        raise DecisionRefused("say who decides")
    if platform not in cfg.platforms:
        raise DecisionRefused(f"{platform!r} is not a platform this page shows")
    note = (note or "").strip() or None
    if action == "withdraw" and not note:
        raise DecisionRefused("a withdrawal needs its reason, in the person's own words "
                              "(a poster's request: say so)")
    with conn.transaction():
        # one pick at a time, so two people cannot both take the last slot
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('feed_discussion_decide'))")
        cur = conn.execute(
            f"SELECT {', '.join(PUBLIC_COLUMNS)}, state FROM feed_discussion "
            "WHERE platform = %s AND post_id = %s FOR UPDATE", (platform, post_id))
        got = cur.fetchone()
        if got is None:
            raise DecisionRefused(f"no {platform} post {post_id!r} was offered")
        row = dict(zip([d.name for d in cur.description], got, strict=True))
        state = row["state"]
        if action == "pick":
            if state != "candidate":
                raise DecisionRefused(f"only a candidate can be picked; this one is {state}")
            oldest = now - timedelta(days=cfg.max_age_days)
            if row["posted_at"] is None or row["posted_at"] < oldest:
                raise DecisionRefused(f"older than {cfg.max_age_days} days by its own time")
            # as it would show once picked: a "picked" platform's date is this pick
            if public_item(cfg, {**row, "decided_at": now}) is None:
                raise DecisionRefused("it cannot be shown in its platform's permitted form")
            done = picks_today(conn, now)
            if done >= cfg.daily_cap:
                raise DecisionRefused(f"today's {cfg.daily_cap} picks are taken "
                                      "(contract/feed_discussions.yaml daily_cap)")
            new = "picked"
        elif action == "strike":
            if state != "picked":
                raise DecisionRefused(f"only a picked post can be struck; this one is {state}")
            new = "struck"
        else:
            if state == "withdrawn":
                raise DecisionRefused("already withdrawn")
            new = "withdrawn"
        conn.execute(
            "UPDATE feed_discussion SET state = %s, decided_by = %s, decided_at = %s, note = %s "
            "WHERE platform = %s AND post_id = %s",
            (new, by.strip(), now, note, platform, post_id))
    return {"platform": platform, "post_id": post_id, "state": new, "decided_by": by.strip(),
            "decided_at": _iso(now), "note": note}
