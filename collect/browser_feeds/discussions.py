"""Candidates for the latest discussions page, built on the feeds' machine
(PROPOSED 2026-12-21, anooj, feat/public-discussions; for Parvathi's review,
stacked on the PR adding contract/feed_discussions.yaml).

From the kept session records: each SELECTED, non-promoted post of a listed
platform, from a session no older than `max_age_days`, becomes a candidate.
What the page would show comes from an OFFICIAL SOURCE, never from the browser
read (CLAUDE.md, the fifth exception, condition 6, as amended):

    x         nothing fetched: the page embeds the post by its id; the post's
              time is decoded from the id itself (X ids carry their time)
    reddit    nothing fetched: the page embeds it by its id; the post's time is
              the one the feed's page carried (`created_at` in the record)
    substack  the publication's own RSS feed, `https://<host>/feed`, matched by
              the post's link: title, author, publication, date. A note has no
              RSS entry, so a note has no official source.
    github    GitHub's REST API, GET /repos/{owner}/{repo}: the repository's
              full name, owner, last push and link. A link that is not a
              repository has no official source.
    dailydev  daily.dev's Public API, GET /public/v1/posts/{id} (PROPOSED
              2026-12-21, anooj, feat/discussions-dailydev): the post's title,
              source, author when daily.dev names one, its time on daily.dev
              and its daily.dev link. With a personal access token
              (DAILYDEV_API_TOKEN), and a free account has 200 requests a
              month, so each post is asked ONCE and its answer kept in the
              feeds' folder, at most `dailydev_requests_per_day` requests a UTC
              day, the most important candidates first, and a post already
              older than `max_age_days` by the feed's own record is not asked.

A post whose source does not answer, refuses, or does not hold it is written
as `no_official_source`, with the reason, and is never offered (rule 12).
Every request goes through `collect.http.build_client` (identifying
User-Agent) and asks robots.txt first, for every redirect hop too
(collect/adapters/blog/robots.py), as the News harvest does.

ONE EXCEPTION, FOR THE REVIEWER TO DECIDE: daily.dev's API host answers
robots.txt with `Disallow: /` for every agent except a few paths (checked
2026-12-21), which covers /public/v1. Its Public API is an official,
documented API used with the account holder's own token, not a crawl, so
`Sources.dailydev` does not ask robots.txt; it follows no redirect, so the
request never leaves that host. Whether robots.txt governs an authenticated
official API is Parvathi's call on the PR adding this; until it merges, no
code asks daily.dev anything.

The selection's reason and the post's first 280 characters ride with the
candidate for the person picking in Admin only (judge/feed_discussions.py never
selects them in a public read). judge/ reads the contract; this module takes
its values as arguments, so collect/ never imports judge/ (the lane boundary).
"""
from __future__ import annotations

import json
import os
import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

#: X's id epoch (2010-11-04T01:42:54.657Z), in milliseconds; an id's top bits
#: above the low 22 are milliseconds since it.
X_EPOCH_MS = 1288834974657
EXCERPT_MAX = 280
MAX_REDIRECTS = 5
_DC = "{http://purl.org/dc/elements/1.1/}"
_GITHUB_RESERVED = {"orgs", "topics", "trending", "collections", "sponsors", "settings",
                    "marketplace", "features", "explore", "about", "login", "search"}
DAILYDEV_API = "https://api.daily.dev/public/v1/posts/"
_DAILYDEV_ID = re.compile(r"[A-Za-z0-9_-]{4,40}")
#: Answers that will not change on asking again, and so are kept: the post, or
#: daily.dev saying it has none. Anything else (a refused token, a quota, a
#: server error) is asked again on a later day.
_DAILYDEV_FINAL = (200, 404, 410)


def x_posted_at(post_id: Any) -> datetime | None:
    """The time an X post was made, from its id. None for an id that is not one."""
    s = str(post_id or "")
    if not s.isdigit():
        return None
    ms = (int(s) >> 22) + X_EPOCH_MS
    return datetime.fromtimestamp(ms / 1000, tz=UTC)


def _parse_time(v: Any) -> datetime | None:
    if not isinstance(v, str) or not v:
        return None
    try:
        t = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else None  # a time with no zone is not a time we know


def _selected(post: dict) -> bool:
    return (post.get("selection") or {}).get("status") == "SELECTED" and not post.get("promoted")


def sessions(records: list[dict], platform: str) -> list[dict]:
    """One row per kept session, for the page's counts and its "last read" line:
    non-promoted posts read, and how many of them were SELECTED."""
    out = []
    for r in records:
        started = _parse_time(r.get("started_at"))
        if started is None or not r.get("session_id"):
            continue
        posts = [p for p in r.get("posts") or [] if not p.get("promoted")]
        out.append({"session_id": r["session_id"], "platform": platform, "started_at": started,
                    "outcome": str(r.get("outcome") or "unknown"), "posts_read": len(posts),
                    "posts_selected": sum(1 for p in posts if _selected(p))})
    return out


def _norm(url: str) -> str:
    """A link compared on scheme, host and path: no query, fragment or end slash."""
    u = urlsplit(url.strip())
    return urlunsplit(("https", u.netloc.lower(), u.path.rstrip("/"), "", ""))


def _get(client, gate, url: str, headers: dict[str, str] | None = None):
    """GET with every redirect hop asked of robots.txt: (response, refusal)."""
    home = urlsplit(url).hostname
    for _ in range(MAX_REDIRECTS + 1):
        if not url.startswith("https://"):
            return None, f"not https: {url}"
        decision = gate.allows(url)
        if not decision.allowed:
            return None, f"robots.txt: {decision.reason} ({url})"
        hop = dict(headers or {})
        if urlsplit(url).hostname != home:
            hop.pop("Authorization", None)  # a credential stays on its own host
        response = client.get(url, headers=hop, follow_redirects=False)
        if not response.is_redirect:
            return response, None
        url = str(response.next_request.url)
    return None, f"more than {MAX_REDIRECTS} redirects"


class Sources:
    """The official fetches of one sync, each feed or repository asked once."""

    def __init__(self, client, gate, *, github_token: str | None = None,
                 dailydev_token: str | None = None,
                 clock=lambda: datetime.now(UTC)) -> None:
        self.client, self.gate, self.clock = client, gate, clock
        self.github_token = github_token
        self.dailydev_token = dailydev_token
        self._rss: dict[str, tuple[dict | None, str | None]] = {}
        # daily.dev's budget has no default (rules 5 and 12): set by
        # `dailydev_budget` from the contract, or every daily.dev post is refused.
        self._dd_per_day: int | None = None
        self._dd_keep_days: int | None = None
        self._dd_store: Path | None = None
        self._dd: dict | None = None

    # ── Substack ─────────────────────────────────────────────────────────────
    def _feed(self, host: str) -> tuple[dict | None, str | None]:
        """{link: item fields} for one publication's RSS feed, or why not."""
        if host in self._rss:
            return self._rss[host]
        got: tuple[dict | None, str | None]
        try:
            r, refusal = _get(self.client, self.gate, f"https://{host}/feed")
            if refusal:
                got = (None, refusal)
            elif r.status_code != 200:
                got = (None, f"its RSS feed answered {r.status_code}")
            else:
                channel = ET.fromstring(r.content).find("channel")
                if channel is None:
                    got = (None, "its RSS feed has no channel")
                else:
                    name = (channel.findtext("title") or "").strip()
                    items = {}
                    for it in channel.findall("item"):
                        link = (it.findtext("link") or "").strip()
                        if link:
                            items[_norm(link)] = {
                                "link": link, "title": (it.findtext("title") or "").strip(),
                                "author": (it.findtext(f"{_DC}creator") or "").strip(),
                                "pub": (it.findtext("pubDate") or "").strip(), "name": name}
                    got = (items, None)
        except Exception as exc:  # noqa: BLE001 - recorded as the reason, never hidden
            got = (None, f"its RSS feed could not be read: {type(exc).__name__}")
        self._rss[host] = got
        return got

    def substack(self, post: dict) -> tuple[dict | None, str | None]:
        url = str(post.get("url") or "")
        u = urlsplit(url)
        if post.get("kind") == "note" or "/note/" in u.path:
            return None, "a Substack note has no RSS entry"
        if post.get("kind") == "chat" or u.path.startswith("/chat/"):
            return None, "a Substack chat has no RSS entry"
        if u.scheme != "https" or not u.path.startswith("/p/"):
            return None, "not a Substack post link"
        items, why = self._feed(u.netloc.lower())
        if items is None:
            return None, why
        it = items.get(_norm(url))
        if it is None:
            return None, "the publication's RSS feed does not hold this post"
        try:
            posted = parsedate_to_datetime(it["pub"])
        except (TypeError, ValueError):
            posted = None
        if not (it["title"] and it["author"] and it["name"] and posted and posted.tzinfo):
            return None, "the RSS item lacks a title, author, publication or date"
        if not it["link"].startswith("https://"):
            return None, "the RSS item's link is not https"
        return {"url": it["link"], "official_title": it["title"],
                "official_author": it["author"], "official_source_name": it["name"],
                "posted_at": posted.astimezone(UTC), "posted_at_from": "rss",
                "official_fetched_at": self.clock()}, None

    # ── GitHub ───────────────────────────────────────────────────────────────
    def github(self, post: dict) -> tuple[dict | None, str | None]:
        u = urlsplit(str(post.get("url") or ""))
        parts = [p for p in u.path.split("/") if p]
        if u.netloc.lower() != "github.com" or len(parts) != 2 or parts[0] in _GITHUB_RESERVED:
            return None, "not a repository link"
        owner, repo = parts
        if not all(re.fullmatch(r"[A-Za-z0-9_.-]+", x) for x in parts):
            return None, "not a repository link"
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if self.github_token:
            headers["Authorization"] = f"Bearer {self.github_token}"
        try:
            r, refusal = _get(self.client, self.gate,
                              f"https://api.github.com/repos/{owner}/{repo}", headers)
        except Exception as exc:  # noqa: BLE001 - recorded as the reason
            return None, f"GitHub's API could not be read: {type(exc).__name__}"
        if refusal:
            return None, refusal
        if r.status_code != 200:
            return None, f"GitHub's API answered {r.status_code}"
        d = r.json()
        name, login = d.get("full_name"), (d.get("owner") or {}).get("login")
        link, pushed = d.get("html_url"), _parse_time(d.get("pushed_at"))
        if not (name and login and pushed and str(link or "").startswith("https://github.com/")):
            return None, "GitHub's API answer lacks a name, owner, link or date"
        return {"url": link, "official_title": name, "official_author": login,
                "official_source_name": "GitHub", "posted_at": pushed,
                "posted_at_from": "github_api", "official_fetched_at": self.clock()}, None

    # ── daily.dev ────────────────────────────────────────────────────────────
    def dailydev_budget(self, per_day: int, store: Path, keep_days: int) -> None:
        """The contract's `dailydev_requests_per_day`, the file in the feeds'
        folder that keeps each answer and each request's time, and how long it
        keeps them: the page's `window_days`. daily.dev's terms forbid a
        "standing copy" of its data (18.3(iii), #823 review), so an answer older
        than that is dropped. Such a post is never asked again, because a post
        older than `max_age_days` by its feed record is not asked at all."""
        for name, v in (("dailydev_requests_per_day", per_day), ("window_days", keep_days)):
            if isinstance(v, bool) or not isinstance(v, int) or v <= 0:
                raise ValueError(f"{name} must be a positive whole number")
        self._dd_per_day, self._dd_store, self._dd = per_day, store, None
        self._dd_keep_days = keep_days

    def _dd_state(self) -> dict:
        if self._dd is None:
            try:
                raw = json.loads(self._dd_store.read_text(encoding="utf-8"))
            except FileNotFoundError:
                raw = {"answers": {}, "asked": []}
            if not isinstance(raw.get("answers"), dict) or not isinstance(raw.get("asked"), list):
                # a damaged record would re-ask every post and spend the month: stop
                raise ValueError(f"{self._dd_store} is not a daily.dev answer record")
            self._dd = raw
        return self._dd

    def _dd_save(self) -> None:
        # No standing copy: drop answers and request times past `keep_days`.
        # An entry whose time cannot be read is kept, never guessed old.
        cutoff = self.clock() - timedelta(days=self._dd_keep_days)

        def old(t) -> bool:
            when = _parse_time(t)
            return when is not None and when < cutoff

        self._dd["answers"] = {k: v for k, v in self._dd["answers"].items()
                               if not (isinstance(v, dict) and old(v.get("asked_at")))}
        self._dd["asked"] = [t for t in self._dd["asked"] if not old(t)]
        self._dd_store.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._dd_store.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._dd, indent=1, sort_keys=True), encoding="utf-8")
        tmp.replace(self._dd_store)

    @staticmethod
    def _dd_answer(got: dict | None, why: str | None) -> tuple[dict | None, str | None]:
        if got is None:
            return None, why
        out = dict(got)
        for k in ("posted_at", "official_fetched_at"):
            out[k] = _parse_time(out[k])
        return out, None

    def dailydev(self, post: dict) -> tuple[dict | None, str | None]:
        pid = str(post.get("post_id") or "")
        if not _DAILYDEV_ID.fullmatch(pid):
            return None, "not a daily.dev post id"
        if self._dd_per_day is None:
            return None, "the daily.dev request budget was not set (dailydev_requests_per_day)"
        state = self._dd_state()
        kept = state["answers"].get(pid)
        if kept is not None:  # asked before: never spend a request twice
            return self._dd_answer(kept.get("got"), kept.get("why"))
        if not self.dailydev_token:
            return None, "no daily.dev token on this machine (DAILYDEV_API_TOKEN)"
        now = self.clock()
        today = now.date().isoformat()
        used = sum(1 for t in state["asked"] if str(t)[:10] == today)
        if used >= self._dd_per_day:
            return None, (f"today's {self._dd_per_day} daily.dev requests are used; "
                          "asked again on the next sync after midnight UTC")
        state["asked"].append(now.isoformat())
        try:
            # Not through `_get`: robots.txt is not asked here (the module's
            # docstring says why), and no redirect is followed, so the token
            # and the request never leave api.daily.dev.
            r = self.client.get(DAILYDEV_API + pid, follow_redirects=False,
                                headers={"Authorization": f"Bearer {self.dailydev_token}",
                                         "Accept": "application/json"})
        except Exception as exc:  # noqa: BLE001 - recorded as the reason
            self._dd_save()
            return None, f"daily.dev's API could not be read: {type(exc).__name__}"
        got, why = None, None
        if r.status_code in (404, 410):
            why = "daily.dev has no such post"
        elif r.status_code != 200:
            why = f"daily.dev's API answered {r.status_code}"
        else:
            got, why = self._dd_fields(r, now)
        if r.status_code in _DAILYDEV_FINAL:
            keep = None if got is None else {
                **got, "posted_at": got["posted_at"].isoformat(),
                "official_fetched_at": got["official_fetched_at"].isoformat()}
            # `asked_at` has no reader in code (rule 9, declared): it is for a
            # person opening the file to see when daily.dev gave that answer.
            state["answers"][pid] = {"got": keep, "why": why, "asked_at": now.isoformat()}
        self._dd_save()
        return got, why

    @staticmethod
    def _dd_fields(r, now: datetime) -> tuple[dict | None, str | None]:
        try:
            d = (r.json() or {}).get("data")
        except ValueError:
            return None, "daily.dev's API answer is not JSON"
        if not isinstance(d, dict):
            return None, "daily.dev's API answer has no post"
        title = str(d.get("title") or "").strip()
        source = (d.get("source") or {}).get("name") if isinstance(d.get("source"), dict) else None
        source = str(source or "").strip()
        author = d.get("author")
        author = str(author.get("name") or "").strip() if isinstance(author, dict) else ""
        link = str(d.get("commentsPermalink") or "")
        # The ORIGINAL article: daily.dev's terms permit showing its data "with
        # attribution to daily.dev and a link to the original source" (18.3(vi)),
        # so a post without one cannot be shown (#823 review).
        original = str(d.get("url") or "")
        created = _parse_time(d.get("createdAt"))
        # Name every check that failed, and whether the value was missing or of
        # the wrong form: the answer itself is not kept (no standing copy,
        # 18.3(iii)), so this reason is all anyone can later read of why.
        lacks = [what for ok, what in (
            (title, "title"),
            (source, "source name"),
            (created, "time (createdAt missing or unreadable)"),
            (link.startswith("https://daily.dev/posts/"),
             "daily.dev link (" + ("missing" if not link else "not a daily.dev post link") + ")"),
            (original.startswith("https://"),
             "original link (" + ("missing" if not original else "not https") + ")"),
        ) if not ok]
        if lacks:
            return None, "daily.dev's API answer lacks: " + ", ".join(lacks)
        return {"url": link, "official_title": title, "official_author": author or None,
                "official_source_name": source, "official_source_url": original,
                "posted_at": created.astimezone(UTC),
                "posted_at_from": "dailydev_api", "official_fetched_at": now}, None


def candidates(records: list[dict], platform: str, source: str, *, max_age_days: int,
               now: datetime, sources: Sources | None) -> list[dict]:
    """The rows to write for one platform: each SELECTED, non-promoted post from
    a session no older than `max_age_days`, the newest session's reading of it
    kept when a post was selected twice."""
    floor = now - timedelta(days=max_age_days)
    newest: dict[str, tuple[dict, dict]] = {}
    for r in records:
        started = _parse_time(r.get("started_at"))
        if started is None or started < floor:
            continue
        for p in r.get("posts") or []:
            if not _selected(p) or not p.get("post_id") or not str(p.get("url") or "").startswith(
                    "https://"):
                continue
            key = str(p["post_id"])
            if key not in newest or started >= _parse_time(newest[key][0]["started_at"]):
                newest[key] = (r, p)
    def importance(item) -> float:
        v = (item[1][1].get("selection") or {}).get("importance")
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0

    rows = []
    # The most important first, so a capped source (daily.dev) spends its
    # requests on them; for the rest the order changes nothing.
    for key, (r, p) in sorted(newest.items(), key=importance, reverse=True):
        sel = p.get("selection") or {}
        row: dict[str, Any] = {
            "platform": platform, "post_id": key, "url": str(p["url"]),
            "posted_at": None, "posted_at_from": None, "session_id": r["session_id"],
            "selected_at": _parse_time(r.get("started_at")),
            "importance": sel.get("importance") if isinstance(sel.get("importance"),
                                                               (int, float)) else None,
            "official_title": None, "official_author": None, "official_source_name": None,
            "official_fetched_at": None, "candidate_reason": sel.get("reason") or None,
            "candidate_excerpt": (p.get("text") or "")[:EXCERPT_MAX] or None,
            "state": "candidate", "no_source_reason": None}
        why = None
        if source == "embed":
            t = x_posted_at(key) if platform == "x" else _parse_time(p.get("created_at"))
            if t is None:
                why = "the post's own time is not known"
            else:
                row["posted_at"] = t
                row["posted_at_from"] = "x_post_id" if platform == "x" else "feed_record"
        elif sources is None:
            why = "the official source was not asked (no network in this run)"
        elif source == "dailydev_api" and (
                (seen := _parse_time(p.get("created_at"))) is None or seen < floor):
            # The feed's record may decide WHICH posts are asked (the age limit),
            # never what is shown. A post it already dates past the limit could
            # never be picked, so no request is spent on it.
            why = (f"older than {max_age_days} days by the feed's record, or undated there; "
                   "daily.dev's API was not asked")
        else:
            fetch = {"rss": sources.substack, "rest_api": sources.github,
                     "dailydev_api": sources.dailydev}.get(source)
            got, why = fetch(p) if fetch else (None, f"no official source for {source!r}")
            if got:
                row.update(got)
        if why:
            row.update(state="no_official_source", no_source_reason=why)
        rows.append(row)
    return rows


def github_token() -> str | None:
    """The token the GitHub adapters already use, if any: a higher rate limit,
    never a different answer."""
    return (os.getenv("GITHUB_TOKEN") or "").strip() or None


def dailydev_token() -> str | None:
    """The daily.dev Public API's personal access token on the feeds' machine.
    None means daily.dev posts are written as having no official source."""
    return (os.getenv("DAILYDEV_API_TOKEN") or "").strip() or None


def dailydev_store(root: Path) -> Path:
    """Where the daily.dev answers and request times are kept: the feeds'
    folder, beside the sessions they come from, never the repository."""
    return root / "state" / "dailydev-api.json"


def build(root: Path, platforms: dict[str, str], *, max_age_days: int, now: datetime,
          sources: Sources | None, records_of) -> tuple[list[dict], list[dict]]:
    """(session rows, candidate rows) for every listed platform. `records_of`
    is collect/browser_feeds/review.py `records` (every labelled session)."""
    all_sessions, all_rows = [], []
    for platform, source in platforms.items():
        recs = records_of(root, platform)
        all_sessions += sessions(recs, platform)
        all_rows += candidates(recs, platform, source, max_age_days=max_age_days, now=now,
                               sources=sources)
    return all_sessions, all_rows
