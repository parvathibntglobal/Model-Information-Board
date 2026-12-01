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

    content   a hash of the data the page shows, from the same reader the page
              calls (for a page per item, that item's row in its list)
    code      a hash of the page's own source in web/src: its route component and
              every file it imports, transitively. A deploy that changes a page's
              look moves this, and only for the pages it touched.

When a fingerprint differs from the stored one, its date moves. `<lastmod>` is
the later of the two. A fingerprint is recorded when this sitemap is read, so a
date is when a change was FIRST SEEN here - as precise as the agent's schedule,
never earlier than the change. Where the content records its own date (a blog's
approval, a report's approval, a headline's publication, the newest board entry
on a page) and it is newer, that date is used instead.

Fields that change on every read without the page changing (`generated_at`,
`counted_at`, ...) are left out of the content hash (VOLATILE). A field missed
there shows as a page "updated" on every read - visible, and fixed by adding
it - which is the safe direction: a change missed is invisible (rule 8).

No model takes part (rule 2).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

#: The table this module owns; only this module names it.
TABLE = "internal_sitemap_page"

#: The sitemaps.org limit for one file.
MAX_URLS = 50_000

#: Our own XML namespace for the fields the protocol has no room for.
MIB_NS = "urn:model-information-board:internal-sitemap:1"

PUBLIC, SIGNED_IN = "public", "signed-in"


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
    "/model-finder": excluded("redirect to /ai-model-pricing"),
    "/ai-models": "static",
    "/ai-models/*": "catalogue",
    "/catalog/*": excluded("redirects to /ai-models"),
    "/evidence/*": "evidence_feed",
    "/discussions": "static",
    "/ai-community": "static",
    "/ai-community/:key": "community_term",
    "/models": excluded("the signed-in mirror of /ai-models, which is listed"),
    "/compare": "static",
    "/ai-assistants/*": "assistant",
    "/compare/:pair": "evidence_page",
    "/token-counter": "static",
    "/local-llm-vram-calculator": "static",
    "/ai-benchmarks/*": "static",
    "/ai-model-pricing": "static",
    "/models/*": excluded("the signed-in mirror of /ai-models/<id>, which is listed"),
    "/admin": excluded("an admin tool, not content"),
    "/benchmarks": "static",
    "/seo-keywords": excluded("an admin tool, not content"),
    "/price-changes": "static",
    "/ai-in-industries": "static",
    "/ai-in-industries/:key": "industry_domain",
    "/ai-watch": "static",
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

#: The pages with a fixed address: path -> (route in ROUTES, access, the reader
#: whose answer is the page's content, or None when its content is its child
#: pages, which are listed themselves, or fixed copy that only code changes).
STATIC: dict[str, tuple[str, str, str | None]] = {
    "/": ("/", PUBLIC, None),
    "/blogs": ("/blogs/*", PUBLIC, None),
    "/glossary": ("/glossary/*", PUBLIC, None),
    "/methodology": ("/methodology", PUBLIC, None),
    "/best-ai-model": ("/best-ai-model", PUBLIC, None),
    "/ai-model-pricing": ("/ai-model-pricing", PUBLIC, "catalogue"),
    "/token-counter": ("/token-counter", PUBLIC, None),
    "/local-llm-vram-calculator": ("/local-llm-vram-calculator", PUBLIC, "local_models"),
    "/ai-models": ("/ai-models", PUBLIC, None),
    "/ai-models/latest": ("/ai-models/*", PUBLIC, None),
    "/compare": ("/compare", PUBLIC, None),
    "/ai-benchmarks": ("/ai-benchmarks/*", PUBLIC, "ai_benchmarks"),
    "/ai-assistants": ("/ai-assistants/*", PUBLIC, None),
    "/evidence": ("/evidence/*", PUBLIC, None),
    "/discussions": ("/discussions", PUBLIC, "discussions"),
    "/ai-community": ("/ai-community", PUBLIC, None),
    "/ai-news": ("/ai-news", PUBLIC, None),
    "/ai-news-headlines": ("/ai-news-headlines", PUBLIC, "updates"),
    "/news": ("/news", SIGNED_IN, "news"),
    "/ai-watch": ("/ai-watch", SIGNED_IN, "ai_watch"),
    "/ai-in-industries": ("/ai-in-industries", SIGNED_IN, "industry"),
    "/price-changes": ("/price-changes", SIGNED_IN, "price_changes"),
    "/benchmarks": ("/benchmarks", SIGNED_IN, "benchmarks_table"),
}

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


def fingerprint(payload: Any) -> str:
    """sha256 of the payload as canonical JSON, VOLATILE keys left out."""
    text = json.dumps(_strip(payload), sort_keys=True, default=str, ensure_ascii=False,
                      separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _page(path: str, family: str, route: str, access: str, payload: Any,
          recorded: Any = None) -> dict:
    return {"path": path, "family": family, "route": route, "access": access,
            "content": fingerprint(payload), "recorded": lastmod(recorded)}


# ── the families: a reader's answer -> the pages it lists ──────────────────


def _evidence_pages(indexable: list[dict]) -> Iterable[dict]:
    route = {"section": "/best-ai-model/:job", "model": "/alternatives/:model",
             "provider_alt": "/alternatives/:model", "compare_pair": "/compare/:pair",
             "model_type": "/ai-models/*", "guides_hub": "/blogs/*",
             "glossary_term": "/glossary/*"}
    for p in indexable:
        kind = p.get("kind")
        if kind in ("blog_post", "always"):
            continue  # posts are read fresh below; `always` pages are STATIC
        path = p["path"]
        if path.startswith("/best-ai-model/capability/"):
            r = "/best-ai-model/capability/:capability"
        elif path.startswith("/ai-models/"):
            r = "/ai-models/*"
        else:
            r = route.get(kind)
        if r is None:
            raise SitemapError(f"judge/seo.py gave a page kind this list does not route: {kind!r}")
        yield _page(path, "evidence_page" if kind != "glossary_term" else "glossary", r, PUBLIC,
                    {k: p.get(k) for k in ("kind", "voices", "lastmod")}, p.get("lastmod"))


def _catalogue(get) -> Iterable[dict]:
    # A model's page shows its catalogue facts AND, since 2026-12-01, what
    # engineers reported on it - so both are its content.
    fresh = (get("freshness") or {}).get("models") or {}
    for m in get("catalogue").get("models") or []:
        if m.get("id"):
            ev = fresh.get(m["id"]) or {}
            yield _page(f"/ai-models/{segments(m['id'])}", "catalogue", "/ai-models/*", PUBLIC,
                        {"model": m, "evidence": ev}, ev.get("updated_at"))


def _assistants(get) -> Iterable[dict]:
    v = get("assistants")
    every = [a for g in v.get("groups") or [] for a in g.get("assistants") or []]
    for a in every + list(v.get("unclassified") or []):
        if a.get("canonical_id"):
            yield _page(f"/ai-assistants/{segments(a['canonical_id'])}", "assistant",
                        "/ai-assistants/*", PUBLIC, a, a.get("newest"))


def _evidence_feeds(get) -> Iterable[dict]:
    # A feed lists the board entries behind a model's counts: it changes when
    # the model's newest entry does (judge/freshness.py, per model).
    fresh = (get("freshness") or {}).get("models") or {}
    for cid in sorted(get("seated")):
        ev = fresh.get(cid) or {}
        yield _page(f"/evidence/{segments(cid)}", "evidence_feed", "/evidence/*", PUBLIC,
                    ev, ev.get("updated_at"))


def _listing(reader: str, key: str, id_field: str, prefix: str, family: str, route: str,
             access: str = PUBLIC, recorded: Callable[[dict], Any] = lambda x: None):
    """A family whose reader returns {key: [item...]} (or a bare list when key is
    None), one page per item at prefix + its id."""
    def pages(get) -> Iterable[dict]:
        v = get(reader)
        for x in (v if key is None else v.get(key)) or []:
            if x.get(id_field):
                yield _page(f"{prefix}{segments(x[id_field])}", family, route, access, x,
                            recorded(x))
    return pages


#: family -> how its pages are built from `get(reader)`. Glossary terms come in
#: with the indexable list (every term, no threshold), under `evidence_page`.
#: ORDER MATTERS where two families list one page: the first keeps it, with its
#: fingerprint. `catalogue` comes before `evidence_page` because a model page's
#: catalogue entry covers its specs AND its evidence date; the indexable list's
#: covers only the evidence (found on the shared database 2026-12-01: in the
#: other order, every model page the indexable list also names was
#: fingerprinted without its prices).
FAMILIES: dict[str, Callable[[Callable[[str], Any]], Iterable[dict]]] = {
    "catalogue": _catalogue,
    "evidence_page": lambda get: _evidence_pages(get("indexable")),
    "assistant": _assistants,
    "evidence_feed": _evidence_feeds,
    "blog": _listing("blogs", None, "slug", "/blogs/", "blog", "/blogs/*",
                     recorded=lambda b: b.get("published_at")),
    "report": _listing("reports", None, "slug", "/ai-news/reports/", "report",
                       "/ai-news/reports/:slug", recorded=lambda r: r.get("approved_at")),
    "news_item": _listing("news_all", "items", "id", "/news/", "news_item", "/news/:id",
                          recorded=lambda i: i.get("published_at") or i.get("first_seen_at")),
    "news_story": _listing("stories_all", "stories", "key", "/ai-news/", "news_story",
                           "/ai-news/:key"),
    "community_term": _listing("trends", "rows", "key", "/ai-community/", "community_term",
                               "/ai-community/:key"),
    "industry_domain": _listing("industry", "domains", "key", "/ai-in-industries/",
                                "industry_domain", "/ai-in-industries/:key", SIGNED_IN),
}


def collect(read: Callable[[str], Any]) -> tuple[list[dict], dict[str, str]]:
    """Every page once, with its content fingerprint and any recorded date, and
    the readers that failed: ({"path", "family", "route", "access", "content",
    "recorded"}..., {reader: why}).

    `read(name)` returns a reader's answer (judge/app.py supplies them) and is
    called once per name. A reader that raises is named in the second value and
    its pages are missing - said in the sitemap, never silent (rule 4).
    """
    answers: dict[str, Any] = {}
    failed: dict[str, str] = {}

    def get(name: str) -> Any:
        if name not in answers and name not in failed:
            try:
                answers[name] = read(name)
            except Exception as exc:  # noqa: BLE001 - reported in the sitemap, by name
                failed[name] = f"{type(exc).__name__}: {exc}"[:300]
        return answers.get(name)

    found: list[dict] = []
    for path, (route, access, reader) in STATIC.items():
        payload = get(reader) if reader else None
        if reader and reader in failed:
            continue
        found.append(_page(path, "static", route, access, payload))
    for build in FAMILIES.values():
        # A family is left out WHOLE when any reader it asked for failed: built
        # from part of its data, every page's fingerprint would move and read
        # as "updated" when nothing changed.
        touched: set[str] = set()

        def tracked(name: str, touched: set[str] = touched) -> Any:
            touched.add(name)
            return get(name)

        try:
            pages = list(build(tracked))
        except Exception:
            if touched & set(failed):
                continue
            raise
        if not touched & set(failed):
            found.extend(pages)

    # One entry per page. `/x%20y` and `/x y` are one page, so compare decoded
    # per segment; the first family to list a page keeps it.
    by_page: dict[str, dict] = {}
    for p in found:
        key = "/".join(unquote(s) for s in p["path"].split("/"))
        if key not in by_page:
            by_page[key] = p
        elif (p["recorded"] or "") > (by_page[key]["recorded"] or ""):
            by_page[key]["recorded"] = p["recorded"]
    pages = sorted(by_page.values(), key=lambda p: (p["family"] != "static", p["path"]))
    if len(pages) > MAX_URLS:
        raise SitemapError(f"{len(pages)} URLs is over the protocol's {MAX_URLS}; split it")
    return pages, failed


# ── the code fingerprint ───────────────────────────────────────────────────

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


def code_fingerprints(web_src: Path) -> dict[str, str]:
    """Route path -> sha256 over its component's file and everything it imports
    from web/src, transitively. App.jsx itself is not included: a route added
    elsewhere does not change this page."""
    app_jsx = web_src / "App.jsx"
    text = app_jsx.read_text(encoding="utf-8")
    sources = {name: spec for name, spec in _LAZY.findall(text)}
    sources.update({name: spec for name, spec in _STATIC_IMPORT.findall(text)})
    memo: dict[str, str] = {}
    out: dict[str, str] = {}
    for route, component in app_routes(text).items():
        spec = sources.get(component or "")
        start = _resolve(app_jsx, spec) if spec else None
        if start is None:
            continue
        key = str(start)
        if key not in memo:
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
                        if r is not None and web_src.resolve() in r.parents:
                            todo.append(r)
            h = hashlib.sha256()
            for f in sorted(seen):
                h.update(f.relative_to(web_src.resolve()).as_posix().encode() + b"\0")
                h.update(f.read_bytes() + b"\0")
            memo[key] = h.hexdigest()
        out[route] = memo[key]
    return out


# ── the change log ─────────────────────────────────────────────────────────


def record(conn, pages: list[dict], code: dict[str, str]) -> dict[str, dict]:
    """Store each page's fingerprints; return path -> {"first_listed",
    "content_updated", "code_updated"} as lastmod strings.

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
          content_changed_at = CASE
            WHEN t.content_fingerprint IS DISTINCT FROM EXCLUDED.content_fingerprint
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
        RETURNING path, first_listed_at, content_changed_at, code_changed_at
        """,
        cols,
    ).fetchall()
    return {path: {"first_listed": lastmod(first), "content_updated": lastmod(content),
                   "code_updated": lastmod(code_at)}
            for path, first, content, code_at in rows}


def removed(conn) -> list[tuple[str, str, str]]:
    """Pages listed before but not by `record` in THIS transaction (whose rows
    carry the transaction's now()), dropped in the last 30 days, most recent
    first, up to 200: [(path, family, last listed)]. The database's clock, not ours."""
    rows = conn.execute(
        "SELECT path, family, last_listed_at FROM internal_sitemap_page "
        "WHERE last_listed_at < now() AND last_listed_at > now() - interval '30 days' "
        "ORDER BY last_listed_at DESC LIMIT 200",
    ).fetchall()
    return [(p, family, lastmod(at)) for p, family, at in rows]


# ── the XML ────────────────────────────────────────────────────────────────

_XML = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&apos;"}


def _esc(text: str) -> str:
    return "".join(_XML.get(c, c) for c in str(text))


def render(site: str, pages: list[dict], dates: dict[str, dict], *, generated_at: str,
           notes: Iterable[str] = (), gone: Iterable[tuple[str, str, str]] = ()) -> str:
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
    head += [f"no longer listed: {path} ({family}, last listed {at})" for path, family, at in gone]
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
