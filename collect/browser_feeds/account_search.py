"""New accounts for a feed to follow, found by searching the lane's keywords.

The trust rule (trust.py) only ever sees accounts a feed already showed. This
asks each searchable platform's API for every keyword in the lane's keyword
library (the YouTube lane's relevance_keywords, read into
`selection.lane_inputs_file`) and records the account behind each post that came
back: an X handle, a Reddit community, a GitHub repository's owner. The account
is named the way review.account_of and the seed list name it, so a find can be
decided exactly like an account the feed showed (accounts.py).

What is kept, one line per keyword searched, in
state/<platform>-account-search.jsonl:

    {"at", "platform", "keyword", "source", "calls", "error",
     "finds": [{"account", "link", "posted_at"}]}

No post text: an account, the keyword that found it, its post's link and date.
The API pages themselves go to the lane's raw store, as each adapter stores them.

Nothing is dropped (rule 8): `found` returns every account with its counts, and
an account already followed is marked, not removed. A keyword whose call failed
is recorded with its error and no finds, so "found nothing" and "could not ask"
stay apart (rule 6).

Only through an API adapter, built through that adapter's terms gate, never
through a platform's search page: robots.txt disallows the search pages of X,
Reddit and GitHub (asked 2026-12-15).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from collect.browser_feeds.config import SEARCHABLE
from collect.browser_feeds.state import StateError

#: A searcher takes a keyword and returns (finds, calls made). It raises on a
#: failure; `search` records the error and moves to the next keyword.
Searcher = Callable[[str], tuple[list[dict[str, Any]], int]]

#: GitHub's repository search, the official API (no robots.txt question: an API).
GITHUB_REPO_SEARCH = "https://api.github.com/search/repositories"


def results_path(root: Path, platform: str) -> Path:
    return root / "state" / f"{platform}-account-search.jsonl"


def _iso(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.astimezone(UTC).isoformat()
    return str(v)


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


# ── running and recording ─────────────────────────────────────────────────


def search(root: Path, platform: str, keywords: Iterable[str], searcher: Searcher, *,
           source: str, clock=lambda: datetime.now().astimezone()) -> list[dict[str, Any]]:
    """Search every keyword once and append one line per keyword. Returns the lines."""
    if platform not in SEARCHABLE:
        raise StateError(f"{platform}: no search adapter; only {', '.join(SEARCHABLE)}")
    words = sorted({k.strip() for k in keywords if k and k.strip()})
    if not words:
        raise StateError("the lane's keyword library is empty: nothing to search "
                         "(browser_feeds.py lane-inputs re-reads it)")
    path = results_path(root, platform)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for kw in words:
        entry: dict[str, Any] = {"at": clock().isoformat(), "platform": platform,
                                 "keyword": kw, "source": source}
        try:
            finds, calls = searcher(kw)
            entry.update(calls=calls, error=None, finds=finds)
        except Exception as e:  # noqa: BLE001 - recorded and shown, never a silent zero
            entry.update(calls=None, error=f"{type(e).__name__}: {e}"[:300], finds=[])
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        lines.append(entry)
    return lines


def load(root: Path, platform: str) -> list[dict[str, Any]]:
    path = results_path(root, platform)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()]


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
    """Each keyword's searches: how often it was searched, how many failed, and the
    distinct posts and accounts its successful searches returned."""
    out: dict[str, dict[str, Any]] = {}
    for e in lines:
        k = out.setdefault(e["keyword"], {"keyword": e["keyword"], "searches": 0, "failed": 0,
                                          "posts": set(), "accounts": set(), "last_at": e["at"],
                                          "last_error": None})
        k["searches"] += 1
        k["last_at"] = max(k["last_at"], e["at"])
        if e.get("error"):
            k["failed"] += 1
            k["last_error"] = e["error"]
        for f in e.get("finds") or []:
            k["posts"].add(f["link"])
            k["accounts"].add(f["account"])
    return [{**k, "posts": len(k["posts"]), "accounts": len(k["accounts"])}
            for k in sorted(out.values(), key=lambda k: k["keyword"])]


def summary(lines: list[dict[str, Any]]) -> dict[str, Any]:
    """What was searched, for the page to say beside the finds (rule 7)."""
    return {
        "searches": len(lines),
        "failed": sum(1 for e in lines if e.get("error")),
        "keywords": sorted({e["keyword"] for e in lines}),
        "by_keyword": by_keyword(lines),
        "last_at": max((e["at"] for e in lines), default=None),
        "last_error": next((e["error"] for e in reversed(lines) if e.get("error")), None),
    }


# ── the searchers: one API adapter each, through its terms gate ──────────────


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
            if run.http_errors and not run.posts:
                raise RuntimeError(f"{run.http_errors} http error(s), no posts")
            return finds_x(run.posts), run.search_calls

        return run_x
    if platform == "reddit":
        from collect.adapters import reddit

        rclient = reddit.build_client()
        h = reddit.harvester_for_source(row, rulings=contract.rulings, client=rclient,
                                        store=store, max_pages=sp.pages, read_by="sweep")

        def run_reddit(kw: str):
            run = h.search(kw, pages=sp.pages)
            if getattr(run, "http_errors", 0) and not run.posts:
                raise RuntimeError(f"{run.http_errors} http error(s), no posts")
            return finds_reddit(run.posts), run.pages_fetched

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
            finds, calls = [], 0
            for page in range(1, sp.pages + 1):
                r = client.get(GITHUB_REPO_SEARCH, headers=headers,
                               params={"q": kw, "per_page": 30, "page": page})
                calls += 1
                r.raise_for_status()
                store.put(r.content)
                got = finds_github(r.json())
                finds += got
                if len(got) < 30:
                    break
            return finds, calls

        return run_github
    raise StateError(f"{platform}: no search adapter; only {', '.join(SEARCHABLE)}")
