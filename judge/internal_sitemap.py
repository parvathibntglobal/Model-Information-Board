"""The private sitemap: every page on the site, and when each last changed.

The team's rule (2026-12-01, relayed by anooj): every page that has a link, and
any content put on the site, including content made automatically, is listed
here with an "updated on" date. Their agent reads it on a schedule and asks a
person to approve what changed. It is NOT public: `GET /api/internal-sitemap`
(judge/app.py) needs INTERNAL_SITEMAP_KEY, and the public `/sitemap.xml`
(web/seo-build.js) is a different, build-time file.

EVERY ROUTE IS ACCOUNTED FOR. `ROUTES` names each `<Route path>` in
web/src/App.jsx with the family that lists its pages, or the reason it lists
none. tests/test_internal_sitemap.py fails when App.jsx gains a route `ROUTES`
does not name, so a new page cannot ship unlisted by accident.

WHAT "UPDATED" MEANS. Each page gets two fingerprints, kept in
`internal_sitemap_page` (contract/migrations/20261201T1200_internal_sitemap_page.sql):

    content   a hash of the data the page shows (below, per family)
    code      a hash of the page's own source in web/src: its route component and
              every file it imports, transitively. A deploy that changes a page's
              look moves this, and only for the pages it touched.

When a fingerprint differs from the stored one, its date moves. `<lastmod>` is
the later of the two. A fingerprint is recorded when this sitemap is read, so a
date is when a change was FIRST SEEN here - as precise as the agent's schedule,
never earlier than the change. Where the content records its own date (a blog's
approval, a report's approval, a headline's publication, the newest board entry
on a page) and it is newer, that date is used instead.

WHAT EACH CONTENT FINGERPRINT COVERS. Where a page has an API answer of its
own, the fingerprint is that answer, asked in-process exactly as the page asks
it (anonymously for a public page, signed in for a signed-in one):

    fixed pages        every fixed API path the page's code reads, found from
                       its imports (`page_endpoints`), minus NOT_CONTENT
    /ai-assistants/<id>   /assistants/<id>
    /evidence/<id>     /feed?model=<id> (its first page) and /feed/summary
    /glossary/<slug>   /glossary-terms/<slug>
    /ai-community/<k>  /community-trends/term/<k>
    /blogs/videos/<id> /video-articles/<id>

The rest are fingerprinted from the data their page is built from, read once
for the whole family rather than once per page:

    /ai-models/<id>    its catalogue row (prices, specs), its rows of /reports and
                       its freshness - not /model-catalog/<id>, which recounts the
                       whole board on every call (see `_catalogue`)
    job, capability    the page's own entry in /reports - every model's people,
                       reports, platforms and positive / negative / neutral split
    /alternatives/...  every /reports row of the model (or the provider's
                       models), and its catalogue entry
    /compare/a-vs-b    both models' /reports rows and catalogue entries
    /ai-models/<type>  the catalogue entries of that type
    /blogs/<slug>      the approved post as /blog-posts serves it
    /ai-news/reports/<slug>  the approved report's public form
    /ai-news/<key>     the story as the full News view groups it, and the
                       approved edition's items for that story
    /news/<id>         the headline's row in the News view

So a change that moves none of those inputs moves no date. Rule 7: a date here
counts changes to THOSE inputs. A story page's related links and a headline
page's related stories are not covered.

Fields that change on every read without the page changing (`generated_at`,
`counted_at`, ...) are left out of the content hash (VOLATILE). A field missed
there shows as a page "updated" on every read - visible, and fixed by adding
it - which is the safe direction: a change missed is invisible (rule 8).

No model takes part (rule 2).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import quote, unquote

log = logging.getLogger(__name__)

#: The table this module owns; only this module names it.
TABLE = "internal_sitemap_page"

#: The sitemaps.org limit for one file.
MAX_URLS = 50_000

#: How many dropped pages the header comment names before "and N more".
MAX_REMOVED_SHOWN = 200

#: Our own XML namespace for the fields the protocol has no room for.
MIB_NS = "urn:model-information-board:internal-sitemap:1"

PUBLIC, SIGNED_IN = "public", "signed-in"


class Fetch(NamedTuple):
    """One API call, made in-process as the page makes it."""
    path: str          # with its query string
    access: str        # PUBLIC (anonymous) or SIGNED_IN (with the API token)


#: An answer meaning the endpoint cannot be asked without a parameter the page
#: supplies (HTTP 422, or 400 from a handler that refuses an empty one): that
#: data belongs to a child page or a visitor's choice, not this page's own read.
NEEDS_PARAMETER = object()


def excluded(reason: str) -> str:
    return f"excluded: {reason}"


#: Every `<Route path>` in web/src/App.jsx -> the family listing its pages, or
#: why it lists none. A family is a key of FAMILIES (below) or "static".
ROUTES: dict[str, str] = {
    "/": "static",
    "/login": excluded("the sign-in form"),
    "/board/*": excluded("the signed-in mirror of the job, capability and model pages, "
                         "which are listed under their public addresses"),
    "/blogs/*": "blog",
    "/glossary/*": "glossary",
    "/tools": excluded("redirect to /ai-models#tools"),
    "/methodology": "static",
    "/best-ai-model": "static",
    "/best-ai-model/:job": "evidence_page",
    "/best-ai-model/capability/:capability": "evidence_page",
    "/alternatives/:model": "evidence_page",
    "/ai-model-finder": excluded("redirect to /best-ai-model"),
    "/reviews/*": excluded("redirects; AI model reviews was removed 2026-12-01"),
    "/reports/*": excluded("redirects to the removed /reviews"),
    "/model-picker": excluded("redirect to /best-ai-model"),
    "/ai-in-industries": excluded("redirect to /ai-watch?tab=mentions; the old AI in "
                                  "industries pages were removed 2026-12-15"),
    "/ai-in-industries/:key": excluded("redirect to that industry on /ai-watch?tab=mentions"),
    "/model-finder": excluded("redirect to /ai-model-pricing"),
    "/ai-models": "static",
    "/ai-models/*": "catalogue",
    "/catalog/*": excluded("redirects to /ai-models"),
    "/evidence/*": "evidence_feed",
    "/discussions": "static",
    "/ai-community": "static",
    "/ai-community/:key": "community_term",
    "/ai-discussions": "static",
    "/models": excluded("the signed-in mirror of /ai-models, which is listed"),
    "/compare": "static",
    "/ai-assistants/*": "assistant",
    "/compare/:pair": "evidence_page",
    "/token-counter": "static",
    "/local-llm-vram-calculator": "static",
    # One page per AI coding tool Kite Pulse reads (writing handover item 23,
    # 2026-12-22); each reads the assistants list for its board counts.
    "/claude-code-for-teams": "static",
    "/codex-for-teams": "static",
    "/ai-benchmarks/*": "static",
    "/ai-model-pricing": "static",
    "/models/*": excluded("the signed-in mirror of /ai-models/<id>, which is listed"),
    "/admin": excluded("an admin tool, not content"),
    "/benchmarks": "static",
    "/seo-keywords": excluded("an admin tool, not content"),
    "/price-changes": "static",
    "/ai-watch": "static",
    "/discovered-accounts": excluded("a review tool: discovered accounts verified one by "
                                     "one, not content (PROPOSED, 2026-12-11)"),
    "/news": "static",
    "/news/:id": "news_item",
    "/updates": excluded("Manage: the review tool for updates; approved ones are on "
                         "/ai-news-headlines, which is listed"),
    "/ai-news-headlines": "static",
    "/ai-news": "static",
    "/ai-news/:key": "news_story",
    "/ai-news/reports/:slug": "report",
    "/keywords": excluded("redirect to /seo-keywords"),
    "/admin/blog-logs": excluded("an admin tool, not content"),
    "/admin/content": excluded("an admin tool, not content"),
    "/kite-pulse/*": excluded("an internal tool, not content"),
    "*": excluded("the Not found page for any other address"),
}

#: The pages with a fixed address: path -> (route in ROUTES, who can open it).
#: Their content is every fixed API path their code reads (`page_endpoints`),
#: so a page that starts reading something new is covered the day it does.
STATIC: dict[str, tuple[str, str]] = {
    "/": ("/", PUBLIC),
    "/blogs": ("/blogs/*", PUBLIC),
    "/blogs/videos": ("/blogs/*", PUBLIC),
    "/glossary":("/glossary/*", PUBLIC),
    "/methodology": ("/methodology", PUBLIC),
    "/best-ai-model": ("/best-ai-model", PUBLIC),
    "/ai-model-pricing": ("/ai-model-pricing", PUBLIC),
    "/token-counter": ("/token-counter", PUBLIC),
    "/local-llm-vram-calculator": ("/local-llm-vram-calculator", PUBLIC),
    "/claude-code-for-teams": ("/claude-code-for-teams", PUBLIC),
    "/codex-for-teams": ("/codex-for-teams", PUBLIC),
    "/ai-models": ("/ai-models", PUBLIC),
    "/ai-models/latest": ("/ai-models/*", PUBLIC),
    "/compare": ("/compare", PUBLIC),
    "/ai-benchmarks": ("/ai-benchmarks/*", PUBLIC),
    "/ai-assistants": ("/ai-assistants/*", PUBLIC),
    "/evidence": ("/evidence/*", PUBLIC),
    "/discussions": ("/discussions", PUBLIC),
    "/ai-community": ("/ai-community", PUBLIC),
    "/ai-discussions": ("/ai-discussions", PUBLIC),
    "/ai-news": ("/ai-news", PUBLIC),
    "/ai-news-headlines": ("/ai-news-headlines", PUBLIC),
    "/news": ("/news", SIGNED_IN),
    "/ai-watch": ("/ai-watch", SIGNED_IN),
    "/price-changes": ("/price-changes", SIGNED_IN),
    "/benchmarks": ("/benchmarks", SIGNED_IN),
}

#: API paths a page reads that are not its content, and why.
NOT_CONTENT = {
    "/seo/indexable": "every page asks it; it decides only the page's noindex tag",
    "/admin/schedules": "when the agents run next - a clock that moves on every read",
}

#: API answers whose LIST ORDER is not content, and why: their lists are sorted
#: before hashing. Everywhere else order is content (the News editor's order is
#: approved text). A path ending in "/" covers every path under it. Measured on
#: the shared database 2026-12-01, two reads back to back: both reorder tied rows
#: between reads, which marked 64 pages "updated" with nothing changed.
ORDER_FREE = {
    "/reports": "ties in its section and model order come back in any order; the order "
                "follows from the counts, which are hashed",
    "/assistants/": "quotes are newest first, and several from one post share a date, so "
                    "their order among themselves is whatever the database returns",
}

#: List reads that are the same data as an API path, for ORDER_FREE.
LIST_PATHS = {"reports": "/reports"}

#: Keys left out of a content hash, at any depth: they change on every read.
VOLATILE = frozenset({
    "generated_at", "counted_at", "computed_at", "checked_at", "as_of", "now",
    "served_at", "cached_at", "kept_at", "age_seconds", "age_minutes", "age_hours",
})


class SitemapError(RuntimeError):
    """The list cannot be built honestly (too many URLs, an undatable value)."""


# ── small parts ────────────────────────────────────────────────────────────


def segments(value: str) -> str:
    """An id like `anthropic/claude-x` as a path, each segment encoded the way
    the frontend's encodeURIComponent writes it."""
    return "/".join(quote(s, safe="!~*'()") for s in str(value).split("/"))


def lastmod(value) -> str | None:
    """A W3C datetime in UTC, `YYYY-MM-DDTHH:MM:SSZ`, or a bare `YYYY-MM-DD`
    when the source records a day only. A value that is not a date, or a time
    with no zone, raises: guessing its zone would print a time nobody recorded."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, date):
        return value.isoformat()
    else:
        text = str(value).strip()
        if len(text) == 10:
            try:
                return date.fromisoformat(text).isoformat()
            except ValueError as exc:
                raise SitemapError(f"not a date: {text!r}") from exc
        try:
            moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError as exc:
            raise SitemapError(f"not a timestamp: {text!r}") from exc
    if moment.tzinfo is None:
        raise SitemapError(f"a timestamp with no time zone: {moment.isoformat()}")
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _moment(text: str | None) -> datetime | None:
    """A lastmod string back as a UTC datetime (a bare day as its midnight)."""
    if not text:
        return None
    if len(text) == 10:
        return datetime.fromisoformat(text).replace(tzinfo=UTC)
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _strip(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items() if k not in VOLATILE}
    if isinstance(value, (list, tuple)):
        return [_strip(v) for v in value]
    return value


def _sorted_lists(value: Any) -> Any:
    """Every list sorted by its items' canonical JSON, at any depth."""
    if isinstance(value, dict):
        return {k: _sorted_lists(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        items = [_sorted_lists(v) for v in value]
        return sorted(items, key=lambda v: json.dumps(_strip(v), sort_keys=True, default=str))
    return value


def _without_metric_names(reports: Any) -> Any:
    """/reports with each METRIC section's `name` left out. Measured 2026-12-01,
    four reads back to back on the shared database: the same metric slug came
    back under different names on different reads (`livemath` as "Token volume"
    and as "Accuracy"; `pass-at-k`, `terminal-bench-4-0` likewise), so every
    page reading /reports would read as "updated" every time. Job and capability
    names were stable. A defect at the source (judge/reports.py picks one of
    several names): issue #707. Remove this when #707 is fixed."""
    if not isinstance(reports, dict) or not isinstance(reports.get("axes"), list):
        return reports
    return {**reports, "axes": [
        {k: v for k, v in a.items() if not (a.get("kind") == "metric" and k == "name")}
        if isinstance(a, dict) else a for a in reports["axes"]]}


def order_free(path: str, value: Any) -> Any:
    """`value` as a fingerprint should see it: its lists sorted when `path` is in
    ORDER_FREE, and /reports without its unstable metric names."""
    bare = path.split("?", 1)[0]
    if bare == "/reports":
        value = _without_metric_names(value)
    if any(bare == p or (p.endswith("/") and bare.startswith(p)) for p in ORDER_FREE):
        return _sorted_lists(value)
    return value


def fingerprint(payload: Any) -> str:
    """sha256 of the payload as canonical JSON, VOLATILE keys left out."""
    text = json.dumps(_strip(payload), sort_keys=True, default=str, ensure_ascii=False,
                      separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def failure(exc: BaseException) -> str:
    """What the sitemap prints about a failed read: the exception's type only.
    Its message can carry a database host or a query, so it goes to the server
    log instead (#706 review, point 4)."""
    return type(exc).__name__


def _plan(path: str, family: str, route: str, access: str, parts: dict,
          recorded: Any = None) -> dict:
    """A page before its fetches: `parts` holds data, or `Fetch`es to make."""
    return {"path": path, "family": family, "route": route, "access": access,
            "parts": parts, "recorded": lastmod(recorded)}


# ── the families: list reads -> one plan per page ──────────────────────────


def _rows_by_model(reports: dict) -> dict[str, list[dict]]:
    """Each model's rows of /reports, across every job, capability and metric."""
    rows: dict[str, list[dict]] = {}
    for axis in reports.get("axes") or []:
        for m in axis.get("models") or []:
            if m.get("canonical"):
                rows.setdefault(m["canonical"], []).append(
                    {"kind": axis["kind"], "slug": axis["slug"], **m})
    return rows


def _catalogue_by_id(get) -> dict[str, dict]:
    return {m["id"]: m for m in get("catalogue").get("models") or [] if m.get("id")}


def _evidence_pages(get) -> Iterable[dict]:
    from judge.reports import KINDS

    reports = get("reports")
    axes = {(a["kind"], a["slug"]): a for a in reports.get("axes") or []}
    rows = _rows_by_model(reports)
    cat = _catalogue_by_id(get)

    def model(c: str) -> dict:
        return {"rows": rows.get(c), "catalogue": cat.get(c)}

    for p in get("indexable"):
        kind, about, path = p.get("kind"), p.get("about") or {}, p["path"]
        if kind in ("blog_post", "always"):
            continue  # posts come from the blog family, fixed pages from STATIC
        if kind == "section":
            route = ("/best-ai-model/capability/:capability"
                     if path.startswith("/best-ai-model/capability/") else "/best-ai-model/:job")
            parts = {"axis": axes.get((KINDS[about["section"]], about["slug"]))}
        elif kind == "model":
            route = "/ai-models/*" if path.startswith("/ai-models/") else "/alternatives/:model"
            parts = model(about["model"])
        elif kind == "provider_alt":
            route = "/alternatives/:model"
            prefix = f"{about['provider']}/"
            parts = {c: model(c) for c in sorted(rows) if c.startswith(prefix)}
        elif kind == "compare_pair":
            route, parts = "/compare/:pair", {c: model(c) for c in about["models"]}
        elif kind == "model_type":
            route = "/ai-models/*"
            parts = {"models": [m for m in cat.values() if about["type"] in (m.get("types") or [])]}
        elif kind == "glossary_term":
            route = "/glossary/*"
            parts = {"term": Fetch(f"/glossary-terms/{segments(about['slug'])}", PUBLIC)}
        elif kind == "guides_hub":
            route, parts = "/blogs/*", {"posts": get("blogs")}
        else:
            raise SitemapError(f"judge/seo.py gave a page kind this list does not know: {kind!r}")
        family = "glossary" if kind == "glossary_term" else "evidence_page"
        yield _plan(path, family, route, PUBLIC, parts, p.get("lastmod"))


def _catalogue(get) -> Iterable[dict]:
    # FROM THE LIST, NOT /model-catalog/<id>: each of those calls recounts every
    # engineer voice on the board (judge/catalog.py `_engineer_voices`), so one
    # per model made a build run past 30 minutes on the shared database
    # (2026-12-01) - over Railway's 15-minute limit. The catalogue row carries the
    # model's prices and specs; its /reports rows and freshness, its evidence.
    fresh = get("freshness").get("models") or {}
    rows = _rows_by_model(get("reports"))
    for cid, m in sorted(_catalogue_by_id(get).items()):
        ev = fresh.get(cid) or {}
        yield _plan(f"/ai-models/{segments(cid)}", "catalogue", "/ai-models/*", PUBLIC,
                    {"catalogue": m, "rows": rows.get(cid), "evidence": ev}, ev.get("updated_at"))


def _assistants(get) -> Iterable[dict]:
    v = get("assistants")
    every = [a for g in v.get("groups") or [] for a in g.get("assistants") or []]
    for a in every + list(v.get("unclassified") or []):
        cid = a.get("canonical_id")
        if cid:
            yield _plan(f"/ai-assistants/{segments(cid)}", "assistant", "/ai-assistants/*",
                        PUBLIC, {"page": Fetch(f"/assistants/{segments(cid)}", PUBLIC)},
                        a.get("newest"))


def _evidence_feeds(get) -> Iterable[dict]:
    fresh = get("freshness").get("models") or {}
    for cid in sorted(get("seated")):
        q = quote(cid, safe="")
        yield _plan(f"/evidence/{segments(cid)}", "evidence_feed", "/evidence/*", PUBLIC,
                    {"feed": Fetch(f"/feed?model={q}", PUBLIC),
                     "summary": Fetch(f"/feed/summary?model={q}", PUBLIC)},
                    (fresh.get(cid) or {}).get("updated_at"))


def _blogs(get) -> Iterable[dict]:
    for b in get("blogs"):
        if b.get("slug"):
            yield _plan(f"/blogs/{segments(b['slug'])}", "blog", "/blogs/*", PUBLIC,
                        {"post": b}, b.get("published_at"))


def _video_articles(get) -> Iterable[dict]:
    """Blogs -> Videos (2026-12-14, PROPOSED): one page per copied article not
    withdrawn, fingerprinted from its own public answer (text and related cards)."""
    for a in get("video_articles"):
        if a.get("article_id") is not None:
            aid = a["article_id"]
            yield _plan(f"/blogs/videos/{aid}", "video_article", "/blogs/*", PUBLIC,
                        {"article": Fetch(f"/video-articles/{aid}", PUBLIC)},
                        a.get("first_published_at"))


def _reports(get) -> Iterable[dict]:
    for r in get("news_reports"):
        if r.get("slug"):
            yield _plan(f"/ai-news/reports/{segments(r['slug'])}", "report",
                        "/ai-news/reports/:slug", PUBLIC, {"report": r}, r.get("approved_at"))


def _news_items(get) -> Iterable[dict]:
    for i in get("news_all").get("items") or []:
        if i.get("id"):
            yield _plan(f"/news/{segments(i['id'])}", "news_item", "/news/:id", PUBLIC,
                        {"item": i}, i.get("published_at") or i.get("first_seen_at"))


#: The approved edition's per-story slots (judge/news_edition.py latest_approved).
_EDITION_SLOTS = ("paragraphs", "merges", "splits", "attach", "detach")


def _news_stories(get) -> Iterable[dict]:
    # /news-edition answers {"edition": {...slots}} or {"edition": None} (none
    # approved, or the table not migrated): then every story's slots are empty.
    edition = (get("edition") or {}).get("edition") or {}
    for s in get("stories_all").get("stories") or []:
        key = s.get("key")
        if key:
            mine = {slot: (edition.get(slot) or {}).get(key) for slot in _EDITION_SLOTS}
            yield _plan(f"/ai-news/{segments(key)}", "news_story", "/ai-news/:key", PUBLIC,
                        {"story": s, "edition": mine})


def _community_terms(get) -> Iterable[dict]:
    for t in get("trends").get("rows") or []:
        if t.get("key"):
            yield _plan(f"/ai-community/{segments(t['key'])}", "community_term",
                        "/ai-community/:key", PUBLIC,
                        {"page": Fetch(f"/community-trends/term/{segments(t['key'])}", PUBLIC)})


#: family -> its plans, from `get(list read)`. Glossary terms come in with the
#: indexable list (every term, no threshold), so they are built by
#: `_evidence_pages` under the family "glossary".
#: ORDER MATTERS where two families list one page: the first keeps it, with its
#: fingerprint. `catalogue` comes before `evidence_page` because a model page's
#: catalogue entry covers its specs AND its evidence; the indexable list's covers
#: only the evidence (found on the shared database 2026-12-01: in the other order,
#: every model page the indexable list also names was fingerprinted without its
#: prices).
FAMILIES: dict[str, Callable[[Callable[[str], Any]], Iterable[dict]]] = {
    "catalogue": _catalogue,
    "evidence_page": _evidence_pages,
    "assistant": _assistants,
    "evidence_feed": _evidence_feeds,
    "blog": _blogs,
    "video_article": _video_articles,
    "report": _reports,
    "news_item": _news_items,
    "news_story": _news_stories,
    "community_term": _community_terms,
}


# ── collecting ─────────────────────────────────────────────────────────────


class Collected(NamedTuple):
    pages: list[dict]            # {"path", "family", "route", "access", "content", "recorded"}
    failed: dict[str, str]       # what could not be read -> exception type
    unread_families: set[str]    # families whose list could not be read
    unread_paths: set[str]       # pages known but not read this time


def collect(read: Callable[[str], Any],
            fetch: Callable[[list[Fetch]], dict[Fetch, Any]],
            endpoints: dict[str, frozenset[str]] | None) -> Collected:
    """Every page once, with its content fingerprint and any recorded date.

    `read(name)` gives a list read (judge/app.py supplies them), called once per
    name. `fetch(calls)` makes API calls in-process and answers each with its
    JSON, NEEDS_PARAMETER, or the exception it raised. `endpoints` is
    `page_endpoints(web/src)`, or None when the source is not there.

    NOTHING IS DROPPED IN SILENCE. A family whose list read fails is left out
    WHOLE (built from part of its data, every fingerprint would move), and named
    in `unread_families`; a page whose own fetch fails is left out and named in
    `unread_paths`. Both reach the sitemap's header, and neither is reported as
    "no longer listed" (#706 review, point 1).
    """
    answers: dict[str, Any] = {}
    failed: dict[str, str] = {}

    def get(name: str) -> Any:
        if name not in answers and name not in failed:
            try:
                answers[name] = order_free(LIST_PATHS.get(name, ""), read(name))
            except Exception as exc:  # noqa: BLE001 - reported by name and type
                log.warning("internal sitemap: reader %s failed: %r", name, exc)
                failed[name] = failure(exc)
        if name in failed:
            raise _Unread(name)
        return answers[name]

    plans: list[dict] = []
    unread_families: set[str] = set()
    unread_paths: set[str] = set()
    for path, (route, access) in STATIC.items():
        if endpoints is None:
            plans.append(_plan(path, "static", route, access, {"code_only": True}))
            continue
        reads = sorted(endpoints.get(route, frozenset()) - set(NOT_CONTENT))
        plans.append(_plan(path, "static", route, access,
                           {ep: Fetch(ep, access) for ep in reads}))
    for family, build in FAMILIES.items():
        try:
            plans.extend(build(get))
        except _Unread:
            unread_families.add(family)

    # The fetches, all at once (judge/app.py runs them a few at a time).
    calls = sorted({v for p in plans for v in p["parts"].values() if isinstance(v, Fetch)})
    answered = fetch(calls) if calls else {}
    pages: list[dict] = []
    for p in plans:
        parts: dict[str, Any] = {}
        broken = None
        for name, v in p["parts"].items():
            got = answered.get(v) if isinstance(v, Fetch) else v
            if isinstance(v, Fetch) and isinstance(got, BaseException):
                broken = got
                break
            if got is not NEEDS_PARAMETER:
                parts[name] = order_free(v.path, got) if isinstance(v, Fetch) else got
        if broken is not None:
            unread_paths.add(p["path"])
            key = f"{p['family']} page {v.path.split('?')[0]}"
            failed.setdefault(key, failure(broken))
            continue
        pages.append({k: p[k] for k in ("path", "family", "route", "access", "recorded")}
                     | {"content": fingerprint(parts)})

    # One entry per page. `/x%20y` and `/x y` are one page, so compare decoded
    # per segment; the first family to list a page keeps it.
    by_page: dict[str, dict] = {}
    for p in pages:
        key = "/".join(unquote(s) for s in p["path"].split("/"))
        if key not in by_page:
            by_page[key] = p
        elif (p["recorded"] or "") > (by_page[key]["recorded"] or ""):
            by_page[key]["recorded"] = p["recorded"]
    out = sorted(by_page.values(), key=lambda p: (p["family"] != "static", p["path"]))
    if len(out) > MAX_URLS:
        raise SitemapError(f"{len(out)} URLs is over the protocol's {MAX_URLS}; split it")
    listed = {p["path"] for p in out}
    return Collected(out, failed, unread_families, unread_paths - listed)


class _Unread(Exception):
    """A list read failed; the family that asked for it is left out whole."""


# ── the code: fingerprints and what each page reads ────────────────────────

_IMPORT = re.compile(
    r"""(?:\bfrom\s*|\bimport\s*\(\s*|\bimport\s+)['"](\.{1,2}/[^'"]+)['"]""")
_LAZY = re.compile(r"""const\s+(\w+)\s*=\s*\w+\(\s*\(\)\s*=>\s*import\(\s*['"](\.[^'"]+)['"]""")
_STATIC_IMPORT = re.compile(r"""import\s+(\w+)\s+from\s+['"](\.[^'"]+)['"]""")
_ROUTE = re.compile(r'<Route\s+path="([^"]+)"\s+element=\{(.*?)\}\s*/>', re.S)
_TAG = re.compile(r"<([A-Z]\w*)\b")


def app_routes(app_jsx: str) -> dict[str, str | None]:
    """Each `<Route path>` in App.jsx -> the component it renders (the innermost
    one, inside any `Require`), or None for a route with no component tag."""
    out: dict[str, str | None] = {}
    for path, element in _ROUTE.findall(app_jsx):
        tags = [t for t in _TAG.findall(element) if t != "Require"]
        out[path] = tags[-1] if tags else None
    return out


def _resolve(base: Path, spec: str) -> Path | None:
    target = (base.parent / spec).resolve()
    for cand in (target, *(target.with_name(target.name + e) for e in (".jsx", ".js", ".css")),
                 target / "index.jsx", target / "index.js"):
        if cand.is_file():
            return cand
    return None


def route_files(web_src: Path) -> dict[str, frozenset[Path]]:
    """Route path -> its component's file and everything it imports from
    web/src, transitively. App.jsx itself is not included: a route added
    elsewhere does not change this page."""
    app_jsx = web_src / "App.jsx"
    root = web_src.resolve()
    text = app_jsx.read_text(encoding="utf-8")
    sources = {name: spec for name, spec in _LAZY.findall(text)}
    sources.update({name: spec for name, spec in _STATIC_IMPORT.findall(text)})
    memo: dict[Path, frozenset[Path]] = {}
    out: dict[str, frozenset[Path]] = {}
    for route, component in app_routes(text).items():
        spec = sources.get(component or "")
        start = _resolve(app_jsx, spec) if spec else None
        if start is None:
            continue
        if start not in memo:
            seen: set[Path] = set()
            todo = [start]
            while todo:
                f = todo.pop()
                if f in seen:
                    continue
                seen.add(f)
                if f.suffix in (".js", ".jsx"):
                    for dep in _IMPORT.findall(f.read_text(encoding="utf-8")):
                        r = _resolve(f, dep)
                        if r is not None and root in r.parents:
                            todo.append(r)
            memo[start] = frozenset(seen)
        out[route] = memo[start]
    return out


def code_fingerprints(web_src: Path) -> dict[str, str]:
    """Route path -> sha256 over the files `route_files` gives it."""
    root = web_src.resolve()
    out: dict[str, str] = {}
    for route, files in route_files(web_src).items():
        h = hashlib.sha256()
        for f in sorted(files):
            h.update(f.relative_to(root).as_posix().encode() + b"\0")
            h.update(f.read_bytes() + b"\0")
        out[route] = h.hexdigest()
    return out


_API_EXPORT = re.compile(r"^export\s+(?:async\s+)?(?:const|function)\s+(\w+)", re.M)
_REQUEST = re.compile(r"""request\(\s*[`'"](/[^`'"?$]*)([`'"?$])""")
_API_IMPORT = re.compile(
    r"""import\s*\{([^}]*)\}\s*from\s*['"]([^'"]*\bapi(?:/index(?:\.js)?)?)['"]""")


def api_endpoints(web_src: Path) -> dict[str, str]:
    """Each READ helper exported by web/src/api/index.js -> the fixed API path
    it asks for. A helper that sends a body (a write), asks a path with a
    parameter in it (`/assistants/${id}`: a child page's data, fingerprinted
    with that child), or asks nothing (a formatter) is left out."""
    text = (web_src / "api" / "index.js").read_text(encoding="utf-8")
    marks = list(_API_EXPORT.finditer(text))
    out: dict[str, str] = {}
    for i, m in enumerate(marks):
        block = text[m.start():marks[i + 1].start() if i + 1 < len(marks) else len(text)]
        if "method:" in block:
            continue
        hit = _REQUEST.search(block)
        if hit and not (hit.group(2) == "$" and hit.group(1).endswith("/")):
            out[m.group(1)] = hit.group(1).rstrip("/") or "/"
    return out


def page_endpoints(web_src: Path) -> dict[str, frozenset[str]]:
    """Route path -> the fixed API paths its code reads (`api_endpoints`), found
    from the api helpers each of its files imports."""
    root = web_src.resolve()
    api_file = root / "api" / "index.js"
    helpers = api_endpoints(web_src)
    per_file: dict[Path, frozenset[str]] = {}
    out: dict[str, frozenset[str]] = {}
    for route, files in route_files(web_src).items():
        found: set[str] = set()
        for f in files:
            if f not in per_file:
                names: set[str] = set()
                if f.suffix in (".js", ".jsx") and f != api_file:
                    for imported, spec in _API_IMPORT.findall(f.read_text(encoding="utf-8")):
                        if _resolve(f, spec) == api_file:
                            names |= {n.strip().split(" as ")[0].strip()
                                      for n in imported.split(",") if n.strip()}
                per_file[f] = frozenset(helpers[n] for n in names if n in helpers)
            found |= per_file[f]
        out[route] = frozenset(found)
    return out


# ── the change log ─────────────────────────────────────────────────────────


def record(conn, pages: list[dict], code: dict[str, str]) -> dict[str, dict]:
    """Store each page's fingerprints; return path -> {"first_listed",
    "content_updated", "code_updated", "new"}, the dates as lastmod strings.

    A fingerprint that differs from the stored one moves its date to now, or to
    the page's own recorded date when that is newer than the stored date. A new
    page's content date is its recorded date when it has one, else now; its code
    date is empty until its code first changes. Pages no longer listed keep their
    rows (`last_listed_at` stops moving).
    """
    if not pages:
        return {}
    cols = ([p["path"] for p in pages], [p["family"] for p in pages],
            [p["content"] for p in pages], [code.get(p["route"]) for p in pages],
            [_moment(p["recorded"]) for p in pages])
    # The table is named literally, not as {TABLE}: the column audit
    # (tests/test_column_states.py) reads the SQL text to find who writes and reads.
    rows = conn.execute(
        """
        INSERT INTO internal_sitemap_page AS t (path, family, content_fingerprint, code_fingerprint,
                                  recorded_at, content_changed_at, code_changed_at)
        SELECT path, family, content, code, recorded, COALESCE(recorded, now()), NULL
        FROM unnest(%s::text[], %s::text[], %s::text[], %s::text[], %s::timestamptz[])
             AS u(path, family, content, code, recorded)
        ON CONFLICT (path) DO UPDATE SET
          family = EXCLUDED.family,
          recorded_at = EXCLUDED.recorded_at,
          -- A content change: the data hashes differently, OR the page's own
          -- recorded date moved (a re-approval of the same text is an event the
          -- team approves too).
          content_changed_at = CASE
            WHEN t.content_fingerprint IS DISTINCT FROM EXCLUDED.content_fingerprint
              OR t.recorded_at IS DISTINCT FROM EXCLUDED.recorded_at
              THEN CASE WHEN EXCLUDED.recorded_at > t.content_changed_at
                        THEN EXCLUDED.recorded_at ELSE now() END
            ELSE t.content_changed_at END,
          -- Code has no history before its first fingerprint: NULL until a
          -- fingerprint is replaced by a different one.
          code_changed_at = CASE
            WHEN t.code_fingerprint IS NOT NULL
             AND t.code_fingerprint IS DISTINCT FROM EXCLUDED.code_fingerprint THEN now()
            ELSE t.code_changed_at END,
          content_fingerprint = EXCLUDED.content_fingerprint,
          code_fingerprint = EXCLUDED.code_fingerprint,
          last_listed_at = now()
        RETURNING path, first_listed_at, content_changed_at, code_changed_at, (xmax = 0)
        """,
        cols,
    ).fetchall()
    return {path: {"first_listed": lastmod(first), "content_updated": lastmod(content),
                   "code_updated": lastmod(code_at), "new": bool(new)}
            for path, first, content, code_at, new in rows}


def removed(conn, *, unread_families: Iterable[str] = (),
            unread_paths: Iterable[str] = ()) -> tuple[list[tuple[str, str, str]], int]:
    """Pages listed before but not by `record` in THIS transaction (whose rows
    carry the transaction's now()), dropped in the last 30 days, most recent
    first: ([(path, family, last listed)] up to MAX_REMOVED_SHOWN, how many in all).

    A page this read could not read is not "removed": rows of an unread family,
    or an unread page, are left out (#706 review, point 1). The database's
    clock, not ours.
    """
    where = ("WHERE last_listed_at < now() AND last_listed_at > now() - interval '30 days' "
             "AND NOT (family = ANY(%s)) AND NOT (path = ANY(%s))")
    args = (sorted(unread_families), sorted(unread_paths))
    total = conn.execute("SELECT count(*) FROM internal_sitemap_page " + where, args).fetchone()[0]
    rows = conn.execute(
        "SELECT path, family, last_listed_at FROM internal_sitemap_page " + where
        + " ORDER BY last_listed_at DESC LIMIT %s", (*args, MAX_REMOVED_SHOWN),
    ).fetchall()
    return [(p, family, lastmod(at)) for p, family, at in rows], int(total)


# ── the XML ────────────────────────────────────────────────────────────────

_XML = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&apos;"}


def _esc(text: str) -> str:
    return "".join(_XML.get(c, c) for c in str(text))


def render(site: str, pages: list[dict], dates: dict[str, dict], *, generated_at: str,
           notes: Iterable[str] = (), gone: Iterable[tuple[str, str, str]] = (),
           gone_total: int = 0) -> str:
    """The <urlset>. Each <url> carries <lastmod> (the later of the content and
    code dates; the recorded date alone when the change log is not there) and,
    in our namespace, both dates, when it was first listed, who can open it and
    its family. A comment at the top says when it was built, how many pages each
    family gave, what could not be read, and what was dropped in the last 30 days."""
    site = site.rstrip("/")
    counts: dict[str, int] = {}
    for p in pages:
        counts[p["family"]] = counts.get(p["family"], 0) + 1
    head = [f"generated {generated_at}",
            "pages: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())), *notes]
    gone = list(gone)
    head += [f"no longer listed: {path} ({family}, last listed {at})" for path, family, at in gone]
    if gone_total > len(gone):
        head.append(f"... and {gone_total - len(gone)} more no longer listed")
    comment = "\n".join("  " + h.replace("--", "- -") for h in head)
    urls = []
    for p in pages:
        d = dates.get(p["path"]) or {}
        when = max((x for x in (d.get("content_updated"), d.get("code_updated")) if x),
                   default=None) or p["recorded"]
        parts = [f"<loc>{_esc(site + p['path'])}</loc>"]
        if when:
            parts.append(f"<lastmod>{when}</lastmod>")
        for tag, value in (("content-updated", d.get("content_updated")),
                           ("code-updated", d.get("code_updated")),
                           ("first-listed", d.get("first_listed")),
                           ("access", p["access"]), ("family", p["family"])):
            if value:
                parts.append(f"<mib:{tag}>{_esc(value)}</mib:{tag}>")
        urls.append("  <url>" + "".join(parts) + "</url>")
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f"<!--\n{comment}\n-->\n"
        f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:mib="{MIB_NS}">\n'
        + "\n".join(urls) + "\n</urlset>\n"
    )
