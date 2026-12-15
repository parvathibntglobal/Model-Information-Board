"""New accounts for a feed to follow, found by searching the lane's keywords.

The trust rule (trust.py) only ever sees accounts a feed already showed. This
asks each searchable platform's API for keywords in the lane's keyword library
(the YouTube lane's relevance_keywords, read into `selection.lane_inputs_file`)
and records the account behind each post that came back: an X handle, a Reddit
community, a GitHub repository's owner. The account is named the way
review.account_of and the seed list name it, so a find can be decided exactly
like an account the feed showed (accounts.py).

What is kept, one line per keyword, in state/<platform>-account-search.jsonl:

    {"at", "platform", "keyword", "source", "calls", "error", "truncated",
     "not_searched", "finds": [{"account", "link", "posted_at"}]}

No post text: an account, the keyword that found it, its post's link and date.
A line older than the contract's `keep_days` is dropped at the next search. The
API pages themselves hold every post's text, so they go to a raw store of their
own (`raw_root`), and a page older than the feeds' `clear_text_after_days` is
deleted at the next search (#761 review, point 3).

A search is judged by the adapter's own run record (`failure_of`, as AI Watch
judges its runs), never by whether posts came back (#761 review, point 1):

    error         it failed, or was throttled, with no posts: no finds
    truncated     it failed partway: the posts it got are kept, and it says so
    not_searched  the run's call cap left it out: it was not asked

so "found nobody" means the platform answered and named nobody (rule 6).

Nothing found is dropped (rule 8): `found` returns every account with its counts.

Only through an API adapter, built through that adapter's terms gate, never in
the signed-in browser and never on a search page: robots.txt disallows the
search pages of X, Reddit and GitHub (asked 2026-12-15).
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from collect.browser_feeds.config import SEARCHABLE
from collect.browser_feeds.state import StateError

#: A searcher takes a keyword and returns {"finds", "calls", "truncated"}. It
#: raises when the search failed with nothing to show; `search` records the error.
Searcher = Callable[[str], dict[str, Any]]

#: GitHub's repository search, the official API (no robots.txt question: an API).
GITHUB_REPO_SEARCH = "https://api.github.com/search/repositories"
GITHUB_PER_PAGE = 30

#: Who spent a quota reading, on the board's API usage panel (#761 review, point 5).
READ_BY = "account_search"

#: The board's database for the quota reading. Never DATABASE_URL: on the lane's
#: machine that is the lane's database, which has no quota table.
BOARD_DB_ENV = "BOARD_TELEMETRY_DATABASE_URL"


def results_path(root: Path, platform: str) -> Path:
    return root / "state" / f"{platform}-account-search.jsonl"


def raw_root(root: Path) -> Path:
    """The search pages' own raw store: they hold post text, so they are pruned."""
    return root / "raw-search"


def _iso(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.astimezone(UTC).isoformat()
    return str(v)


def _at(e: dict[str, Any]) -> datetime:
    return datetime.fromisoformat(e["at"])


# ── what each platform's results name ────────────────────────────────────


def finds_x(posts: Iterable[Any]) -> list[dict[str, Any]]:
    """X posts (collect.adapters.x.XPost): the author's @handle, as the seed list
    names it. A post whose author did not come back names no account."""
    return [{"account": f"@{p.author_handle.lower()}", "link": p.url,
             "posted_at": _iso(p.created_at)}
            for p in posts if p.author_handle]


def finds_reddit(posts: Iterable[Any]) -> list[dict[str, Any]]:
    """Reddit posts (collect.adapters.reddit.RedditPost): the community, r/<name>,
    since a Reddit feed follows communities (the seed list joins them)."""
    return [{"account": f"r/{p.subreddit.lower()}", "link": p.url,
             "posted_at": _iso(p.created_at)}
            for p in posts if p.subreddit]


def finds_github(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """GitHub repository search results: the repository's owner, @login."""
    out = []
    for item in payload.get("items") or []:
        login = (item.get("owner") or {}).get("login")
        if login and item.get("html_url"):
            out.append({"account": f"@{login.lower()}", "link": item["html_url"],
                        "posted_at": _iso(item.get("created_at"))})
    return out


def judged(run, finds: list[dict[str, Any]], calls: int) -> dict[str, Any]:
    """A run as its own record reads it (collect.industry_ai.harvest.failure_of):
    a failure with no posts raises; one with posts is kept and marked truncated."""
    from collect.industry_ai.harvest import failure_of

    failed = failure_of(run)
    if failed and not run.posts:
        raise RuntimeError(failed)
    return {"finds": finds, "calls": calls, "truncated": failed}


# ── keeping the record short ─────────────────────────────────────────────


def load(root: Path, platform: str) -> list[dict[str, Any]]:
    path = results_path(root, platform)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()]


def prune(root: Path, platform: str, keep_days: int, now: datetime) -> int:
    """Drop searches older than `keep_days` from the record. Returns how many."""
    lines = load(root, platform)
    cut = now - timedelta(days=keep_days)
    kept = [e for e in lines if _at(e) >= cut]
    if len(kept) != len(lines):
        results_path(root, platform).write_text(
            "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in kept), encoding="utf-8")
    return len(lines) - len(kept)


def prune_raw(root: Path, clear_after_days: int, now: datetime) -> int:
    """Delete search pages older than the feeds' text retention. Returns how many."""
    base = raw_root(root)
    if not base.exists():
        return 0
    cut = (now - timedelta(days=clear_after_days)).timestamp()
    gone = 0
    for p in base.rglob("*"):
        if p.is_file() and p.stat().st_mtime < cut:
            p.unlink()
            gone += 1
    return gone


def retention(cfg, root: Path, now: datetime) -> list[str]:
    """Both prunes, for every searched platform, as lines to print.

    Called from the feeds' own retention step (session.run and session.capture,
    beside state.clear_old_text) as well as from `search-accounts`, so the search
    pages, which hold post text, leave on time even when nobody searches for weeks
    (#761 review). With no account_search section there is no record; the raw
    pages are still cleared, since a section taken out leaves its pages behind."""
    out = []
    a = getattr(cfg, "account_search", None)
    for key in sorted(a.platforms) if a else []:
        dropped = prune(root, key, a.keep_days, now)
        if dropped:
            out.append(f"retention: {key}: dropped {dropped} account search(es) "
                       f"older than {a.keep_days} days")
    deleted = prune_raw(root, cfg.clear_text_after_days, now)
    if deleted:
        out.append(f"retention: deleted {deleted} account search page(s) older than "
                   f"{cfg.clear_text_after_days} days")
    return out


# ── running and recording ─────────────────────────────────────────────────


def order(keywords: Iterable[str], lines: list[dict[str, Any]]) -> list[str]:
    """The keywords to search, the one asked longest ago first (never asked
    first of all), so a call cap does not leave out the same keywords every run."""
    words = sorted({k.strip() for k in keywords if k and k.strip()})
    last: dict[str, str] = {}
    for e in lines:
        if not e.get("not_searched"):
            last[e["keyword"]] = max(last.get(e["keyword"], ""), e["at"])
    return sorted(words, key=lambda w: (last.get(w, ""), w))


def plan(keywords: Iterable[str], lines: list[dict[str, Any]], *, pages: int,
         max_calls: int) -> tuple[list[str], list[str]]:
    """Which keywords this run asks, and which the cap leaves out."""
    words = order(keywords, lines)
    n = max_calls // pages
    return words[:n], words[n:]


def search(root: Path, platform: str, keywords: Iterable[str], searcher: Searcher, *,
           source: str, pages: int, max_calls: int,
           clock=lambda: datetime.now().astimezone()) -> list[dict[str, Any]]:
    """Search the planned keywords once each and append one line per keyword,
    the ones the cap left out included. Returns the lines."""
    if platform not in SEARCHABLE:
        raise StateError(f"{platform}: no search adapter; only {', '.join(SEARCHABLE)}")
    if not any(k and k.strip() for k in keywords):
        raise StateError("the lane's keyword library is empty: nothing to search "
                         "(browser_feeds.py lane-inputs re-reads it)")
    asked, left = plan(keywords, load(root, platform), pages=pages, max_calls=max_calls)
    path = results_path(root, platform)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for kw in asked + left:
        entry: dict[str, Any] = {"at": clock().isoformat(), "platform": platform,
                                 "keyword": kw, "source": source, "calls": 0, "error": None,
                                 "truncated": None, "not_searched": None, "finds": []}
        if kw in left:
            entry["not_searched"] = f"the run's cap of {max_calls} calls was reached"
        else:
            try:
                got = searcher(kw)
                entry.update(calls=got["calls"], truncated=got.get("truncated"),
                             finds=got["finds"])
            except Exception as e:  # noqa: BLE001 - recorded and shown, never a silent zero
                entry.update(calls=None, error=f"{type(e).__name__}: {e}"[:300])
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        lines.append(entry)
    return lines


#: Links shown per account: the newest. The count beside them is of every post.
LINKS_SHOWN = 3


def found(lines: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Every account the searches found: which keywords, how many distinct posts,
    the newest links, and when it was last found."""
    out: dict[str, dict[str, Any]] = {}
    for e in lines:
        for f in e.get("finds") or []:
            a = out.setdefault(f["account"], {"keywords": set(), "posts": {},
                                              "last_found": e["at"]})
            a["keywords"].add(e["keyword"])
            a["posts"].setdefault(f["link"], f.get("posted_at"))
            a["last_found"] = max(a["last_found"], e["at"])
    return {acct: {
        "keywords": sorted(a["keywords"]),
        "posts": len(a["posts"]),
        "links": [link for link, _ in sorted(a["posts"].items(),
                                             key=lambda kv: kv[1] or "", reverse=True)
                  ][:LINKS_SHOWN],
        "last_found": a["last_found"],
    } for acct, a in out.items()}


def by_keyword(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each keyword's searches: how often it was asked, how many failed or were cut
    short, how often the cap left it out, and the distinct posts and accounts its
    searches returned."""
    out: dict[str, dict[str, Any]] = {}
    for e in lines:
        k = out.setdefault(e["keyword"], {
            "keyword": e["keyword"], "searches": 0, "failed": 0, "truncated": 0,
            "not_searched": 0, "posts": set(), "accounts": set(), "last_at": None,
            "last_error": None})
        if e.get("not_searched"):
            k["not_searched"] += 1
            continue
        k["searches"] += 1
        k["last_at"] = max(k["last_at"] or "", e["at"])
        if e.get("error"):
            k["failed"] += 1
            k["last_error"] = e["error"]
        if e.get("truncated"):
            k["truncated"] += 1
        for f in e.get("finds") or []:
            k["posts"].add(f["link"])
            k["accounts"].add(f["account"])
    return [{**k, "posts": len(k["posts"]), "accounts": len(k["accounts"])}
            for k in sorted(out.values(), key=lambda k: k["keyword"])]


def summary(lines: list[dict[str, Any]], *, keep_days: int) -> dict[str, Any]:
    """What was searched, for the page to say beside the finds (rule 7)."""
    asked = [e for e in lines if not e.get("not_searched")]
    return {
        "searches": len(asked),
        "failed": sum(1 for e in asked if e.get("error")),
        "truncated": sum(1 for e in asked if e.get("truncated")),
        "not_searched": len(lines) - len(asked),
        "keep_days": keep_days,
        "keywords": sorted({e["keyword"] for e in asked}),
        "by_keyword": by_keyword(lines),
        "last_at": max((e["at"] for e in asked), default=None),
        "last_error": next((e["error"] for e in reversed(asked) if e.get("error")), None),
    }


# ── the searchers: one API adapter each, through its terms gate ──────────────


def _record_quota(run, *, read_on: str, api_key: str | None) -> None:
    """The board's quota reading for this search, labelled `account_search`, so its
    RapidAPI spend shows on Admin -> API usage beside every other caller's."""
    from collect.usage import record_rapidapi_quota

    url = os.environ.get(BOARD_DB_ENV) or None
    record_rapidapi_quota(remaining=run.quota_remaining, limit=run.quota_limit,
                          read_on=read_on, read_by=READ_BY, api_key=api_key,
                          reset_seconds=run.quota_reset_seconds,
                          database_url=url, env_database=False)


def searcher_for(platform: str, sp, *, client, store) -> Searcher:
    """A searcher for one platform, built through its adapter's terms gate.

    `sp` is the contract's SearchPlatform (its source row and pages). Raises
    whatever the gate or the credential check raises: the caller reports it."""
    from collect.registry.assertions import assert_terms_reviewed
    from collect.registry.sources import load_sources

    contract = load_sources()
    rows = {p.get("id"): p for p in contract.platforms}
    if sp.source not in rows:
        raise StateError(f"account_search.platforms.{platform}.source: no {sp.source!r} "
                         "row in contract/sources.yaml")
    row = rows[sp.source]
    if platform == "x":
        from collect.adapters import x

        h = x.harvester_for_source(row, rulings=contract.rulings, client=client, store=store,
                                   max_pages=sp.pages)

        def run_x(kw: str):
            run = h.search(kw)
            _record_quota(run, read_on=x.SOURCE_ID, api_key=x.key_for()[0])
            return judged(run, finds_x(run.posts), run.search_calls)

        return run_x
    if platform == "reddit":
        from collect.adapters import reddit
        from collect.config import settings

        h = reddit.harvester_for_source(row, rulings=contract.rulings,
                                        client=reddit.build_client(), store=store,
                                        max_pages=sp.pages, read_by=READ_BY)

        def run_reddit(kw: str):
            run = h.search(kw, pages=sp.pages)
            _record_quota(run, read_on=reddit.SOURCE_ID, api_key=settings().rapidapi_key)
            return judged(run, finds_reddit(run.posts), run.pages_fetched)

        return run_reddit
    if platform == "github":
        from collect.config import settings

        # This run's own observation of the access path, as scripts/harvest_github.py
        # makes it: the requests below go to api.github.com and nowhere else.
        assert_terms_reviewed([row], rulings=contract.rulings,
                              observations={sp.source: {"access_path": "api"}},
                              today=datetime.now(UTC).date())
        token = settings().github_token
        headers = {"Accept": "application/vnd.github+json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"

        def run_github(kw: str):
            finds, calls, truncated = [], 0, None
            for page in range(1, sp.pages + 1):
                calls += 1
                try:
                    r = client.get(GITHUB_REPO_SEARCH, headers=headers,
                                   params={"q": kw, "per_page": GITHUB_PER_PAGE, "page": page})
                    r.raise_for_status()
                except Exception as e:
                    if not finds:
                        raise
                    truncated = f"page {page}: {type(e).__name__}: {e}"[:200]
                    break
                store.put(r.content)
                got = finds_github(r.json())
                finds += got
                if len(got) < GITHUB_PER_PAGE:
                    break
            return {"finds": finds, "calls": calls, "truncated": truncated}

        return run_github
    raise StateError(f"{platform}: no search adapter; only {', '.join(SEARCHABLE)}")
