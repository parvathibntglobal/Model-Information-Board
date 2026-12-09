"""The public pages, kept for a while (2026-12-07, Parvathi).

WHY. The public pages read endpoints that are worked out live on every request.
Measured from a developer machine against the shared database on 2026-11-02/03:
`/reports` (the Best AI model picker) 25-43 s per request, `/blog-posts` ~20 s.
The data behind them changes when a scheduled job writes - nightly for the
evidence, a few times a day for News - not between two visitors, so one answer
can serve every anonymous visitor for a while.

ONE CACHE FOR ALL OF THEM, as middleware (`install`), rather than a decorator per
route: a public read added later is covered by naming it in
`contract/page_cache.yaml`, and tests/test_page_cache.py fails until it is named.
The paths that already keep their own answer (the AI in industries pages, News
stories, community trends, the updates reads, `/seo/indexable`, `/blog-posts`)
are named there as `skip`, with the cache that keeps them.

THE SAME SHAPE AS judge/admin_cache.py and judge/industry_ai/cache.py:

  * The first request for a page works it out while it waits, and keeps it.
  * Within its `fresh_seconds` a kept answer is sent at once.
  * After that it is still sent at once, and ONE background recount replaces it.
  * Past `max_age_seconds`, or worked out on an earlier UTC day, it is recounted
    while the visitor waits, and only if that recount fails is the old answer
    sent. (Some answers count days from the server's "today".)
  * An error, a non-JSON answer and an answer that says it could not read its
    data (`reason` / `unreadable` at the top level) are sent and never kept, so a
    reconnect or a migration shows on the next load.

ONLY ANONYMOUS READS ARE KEPT. A request carrying an Authorization header is
always worked out live and never stored. Two public routes (`/compare`, `/news`)
answer a signed-in caller with more than an anonymous one, so a key that does not
say who is asking may only ever hold the anonymous answer - and the team, signed
in, always sees the page as it is now.

WHAT CLEARS IT: any successful write through the API (judge/app.py middleware),
except the one public write, `/discussions/posts`, which stores a post as pending
and changes no page; an answer being worked out when a write lands is not stored.
`X-Recount` does not reach this cache: Admin's Refresh is sent signed in, and an
anonymous caller cannot force a recount. A write outside the API (a harvest,
the nightly fetch, a CLI command) shows once the page's fresh time has passed and
a visit recounts it.

NOT DONE: concurrent first visits to a page nobody has kept yet each work it out;
only a recount past max age is claimed by one visitor. Startup warm-up of the
slowest pages would cover the first visit after a deploy.

EVERY KEPT ANSWER SAYS HOW OLD IT IS: `Age` (seconds since it was worked out) and
`X-Page-Cache` (`hit`, `stale`, `miss`, `recount`) on the response, so a kept
answer never passes for a live one (rule 11).

Per process, in memory, like the other caches here: a second worker or replica
keeps its own, and a write handled by one does not clear another's.
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Hashable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

log = logging.getLogger(__name__)

CONTRACT = Path(__file__).resolve().parents[1] / "contract" / "page_cache.yaml"

#: Off in the test suite (tests/conftest.py), where a test may write to the
#: database directly and read an endpoint twice; tests/test_page_cache.py turns it
#: on for itself. The contract's `enabled` is the switch in a deployment.
ENABLED = True

#: The one write a caller with no token may make: it changes no page, so it clears
#: nothing (a reader posting repeatedly must not be able to empty the cache).
_PUBLIC_WRITE = "/discussions/posts"

#: Set on the background recount's own request, so the middleware works it out
#: and stores it instead of answering it from the cache. Its value is a secret
#: made when the process starts: a caller who sends the header without it gets
#: the kept answer like anyone else, so nobody outside can force a recount of a
#: slow page on every request.
_REFRESH_HEADER = "x-page-cache-refresh"
_REFRESH_TOKEN = secrets.token_hex(16)

#: How long a background recount may take before it is given up and the page
#: may be recounted again (a route that hangs must not hold its page for good).
_RECOUNT_TIMEOUT_SECONDS = 600.0

#: Response headers never stored: recomputed for each answer, or per caller.
_UNSTORED_HEADERS = frozenset({"content-length", "date", "set-cookie", "age", "x-page-cache"})


# ── the contract ───────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Policy:
    fresh: float
    max_age: float


@dataclass(frozen=True)
class Rules:
    enabled: bool
    max_entries: int
    max_total_bytes: int
    max_body_bytes: int
    keep: dict[str, Policy]          # path or "prefix/" -> its times
    skip: dict[str, str]             # path or "prefix/" -> why this cache leaves it


def _times(where: str, raw: Any) -> Policy:
    if not isinstance(raw, dict) or set(raw) != {"fresh_seconds", "max_age_seconds"}:
        raise ValueError(
            f"page_cache.yaml {where}: needs exactly fresh_seconds and max_age_seconds")
    fresh, max_age = raw["fresh_seconds"], raw["max_age_seconds"]
    if not all(isinstance(v, int) and v > 0 for v in (fresh, max_age)) or fresh > max_age:
        raise ValueError(f"page_cache.yaml {where}: two positive whole seconds, fresh <= max_age")
    return Policy(float(fresh), float(max_age))


_NEED = {"enabled", "max_entries", "max_total_bytes", "max_body_bytes", "default", "paths",
         "industry_ai_cache"}


def _raw(path: Path) -> dict:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or set(raw) != _NEED:
        got = sorted(raw) if isinstance(raw, dict) else raw
        raise ValueError(f"page_cache.yaml: needs exactly {sorted(_NEED)}, has {got}")
    return raw


def _byte_limits(raw: dict) -> tuple[int, int]:
    """`industry_ai_cache`'s (max_total_bytes, max_body_bytes), checked."""
    block = raw["industry_ai_cache"]
    if not isinstance(block, dict) or set(block) != {"max_total_bytes", "max_body_bytes"}:
        raise ValueError(
            "page_cache.yaml industry_ai_cache: needs exactly max_total_bytes and max_body_bytes")
    total, body = block["max_total_bytes"], block["max_body_bytes"]
    if not all(isinstance(v, int) and not isinstance(v, bool) and v > 0 for v in (total, body)):
        raise ValueError("page_cache.yaml industry_ai_cache: two positive whole numbers")
    if body > total:
        raise ValueError("page_cache.yaml industry_ai_cache: max_body_bytes <= max_total_bytes")
    return total, body


def industry_ai_limits(path: Path = CONTRACT) -> tuple[int, int]:
    """The byte limits judge/industry_ai/cache.py keeps its answers under:
    (max_total_bytes, max_body_bytes).

    ONLY ITS OWN BLOCK IS CHECKED HERE (#735 review, point 1). The Industry AI cache
    reads this at import, so a mistake it checks stops the app at startup. A mistake
    in the public cache's own settings (a bad `paths` entry, say) must not: that
    breaks only anonymous public reads, lazily, and Admin stays up to look into it
    (the `_middleware` comment). So each cache fails on its own settings."""
    return _byte_limits(_raw(path))


def load(path: Path = CONTRACT) -> Rules:
    """The contract, checked. A missing or unknown key refuses to load (rule 12)."""
    raw = _raw(path)
    _byte_limits(raw)
    if not isinstance(raw["enabled"], bool):
        raise ValueError("page_cache.yaml enabled: true or false")
    for key in ("max_entries", "max_total_bytes", "max_body_bytes"):
        if not isinstance(raw[key], int) or raw[key] <= 0:
            raise ValueError(f"page_cache.yaml {key}: a positive whole number")
    default = _times("default", raw["default"])
    keep: dict[str, Policy] = {}
    skip: dict[str, str] = {}
    for p, how in (raw["paths"] or {}).items():
        if not isinstance(p, str) or not p.startswith("/"):
            raise ValueError(f"page_cache.yaml paths: {p!r} is not a path")
        if how == "keep":
            keep[p] = default
        elif isinstance(how, dict) and set(how) == {"skip"}:
            if not isinstance(how["skip"], str) or len(how["skip"].split()) < 3:
                raise ValueError(f"page_cache.yaml paths {p}: `skip` needs a reason in words")
            skip[p] = how["skip"]
        else:
            keep[p] = _times(f"paths {p}", how)
    return Rules(raw["enabled"], raw["max_entries"], raw["max_total_bytes"],
                 raw["max_body_bytes"], keep, skip)


_rules: Rules | None = None


def rules() -> Rules:
    global _rules
    if _rules is None:
        _rules = load()
    return _rules


def policy_for(path: str, r: Rules | None = None) -> Policy | None:
    """The times for `path`, or None when this cache leaves it alone: an exact
    entry first, else the longest prefix entry (a key ending in "/")."""
    r = r or rules()
    if path in r.skip:
        return None
    if path in r.keep:
        return r.keep[path]
    best = max((p for p in [*r.keep, *r.skip] if p.endswith("/") and path.startswith(p)),
               key=len, default=None)
    return r.keep.get(best) if best else None


# ── the store ──────────────────────────────────────────────────────────────────


@dataclass
class Entry:
    at: float                       # monotonic, when it was worked out
    status: int
    headers: list[tuple[str, str]]
    body: bytes
    media_type: str | None
    #: The UTC calendar day it was worked out on. AN ANSWER NEVER CROSSES UTC
    #: MIDNIGHT (2026-12-07): some answers are worked out from the server's
    #: "today" (the launch verdict's window state and days since release,
    #: judge/verdict.py), so one kept from yesterday is recounted while the
    #: visitor waits, however fresh its times say it is.
    day: str = ""


def _utc_day() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


_entries: OrderedDict[Hashable, Entry] = OrderedDict()
_bytes = 0
#: Moved on by every `clear()`. An answer worked out before a clear (a recount
#: already running when a write landed) is not stored: it may be the pre-write page.
_generation = 0
_refreshing: set[Hashable] = set()
_lock = threading.Lock()
#: The background recounts in flight (held so they are not garbage-collected).
_tasks: set[asyncio.Task] = set()


def _store(key: Hashable, entry: Entry, r: Rules, generation: int) -> None:
    global _bytes
    with _lock:
        if generation != _generation:
            return
        old = _entries.pop(key, None)
        if old is not None:
            _bytes -= len(old.body)
        _entries[key] = entry
        _bytes += len(entry.body)
        while _entries and (len(_entries) > r.max_entries or _bytes > r.max_total_bytes):
            _, gone = _entries.popitem(last=False)
            _bytes -= len(gone.body)


def clear() -> None:
    """Forget every kept answer: after a write, and in tests."""
    global _bytes, _generation
    with _lock:
        _entries.clear()
        _bytes = 0
        _generation += 1


def size() -> tuple[int, int]:
    """(answers kept, bytes kept) - for a health line or a test."""
    with _lock:
        return len(_entries), _bytes


def clears_on_write(method: str, path: str, status: int) -> bool:
    """Whether a finished request should empty the cache (judge/app.py).

    A 2xx only (#727 review, point 1): the router answers a write to a path with a
    trailing slash (`POST /discussions/posts/`) with a 307 BEFORE the gate runs, so
    "anything below 400" let one anonymous request empty every kept answer. No real
    write here answers 3xx."""
    return (method in ("POST", "PUT", "PATCH", "DELETE") and 200 <= status < 300
            and path != _PUBLIC_WRITE)


def _keepable(status: int, headers: list[tuple[str, str]], body: bytes, r: Rules) -> bool:
    if status != 200 or len(body) > r.max_body_bytes:
        return False
    names = {k.lower(): v for k, v in headers}
    if "set-cookie" in names or not names.get("content-type", "").startswith("application/json"):
        return False
    try:
        top = json.loads(body)
    except ValueError:
        return False
    # AN ANSWER THAT SAYS IT COULD NOT READ ITS DATA IS NEVER KEPT.
    return not (isinstance(top, dict) and (top.get("reason") or top.get("unreadable")))


# ── the middleware ─────────────────────────────────────────────────────────────

_app = None


def install(app) -> None:
    """Put the cache in front of `app`'s public reads. Call it BEFORE the CORS
    middleware is added, so CORS stays outside it: a kept answer must never carry
    the first caller's `Access-Control-Allow-Origin` to the next one."""
    global _app
    _app = app
    app.middleware("http")(_middleware)


def _cacheable_request(request) -> bool:
    from judge import gate

    return (request.method == "GET"
            and "authorization" not in request.headers
            and gate.is_public_read(request))


def _key(request) -> Hashable:
    return (request.url.path, tuple(sorted(request.query_params.multi_items())))


def _respond(entry: Entry, state: str):
    from starlette.responses import Response

    # The stored headers carry the content type: `call_next` hands back a
    # streaming response whose `media_type` is None, so it is never passed here.
    response = Response(content=entry.body, status_code=entry.status)
    for name, value in entry.headers:
        response.headers.append(name, value)
    response.headers["Age"] = str(int(time.monotonic() - entry.at))
    response.headers["X-Page-Cache"] = state
    return response


async def _work_out(request, call_next) -> tuple[Entry, Any]:
    """Run the route; return what it answered, read whole, and a response that
    sends the same bytes (the route's own was consumed in reading it)."""
    from starlette.responses import Response

    response = await call_next(request)
    body = b"".join([chunk async for chunk in response.body_iterator])
    headers = [(k, v) for k, v in response.headers.items() if k.lower() not in _UNSTORED_HEADERS]
    entry = Entry(time.monotonic(), response.status_code, headers, body, response.media_type,
                  _utc_day())
    replay = Response(content=body, status_code=response.status_code,
                      headers={k: v for k, v in response.headers.items()
                               if k.lower() != "content-length"},
                      media_type=response.media_type)
    return entry, replay


def _release(key: Hashable) -> None:
    with _lock:
        _refreshing.discard(key)


async def _recount_in_background(key: Hashable, path: str, query: str) -> None:
    """Ask the app for the page again, as an anonymous visitor would, marked so the
    middleware stores it. A failure keeps the old answer; the next visit tries
    again. The key is released by the task's done callback (`_middleware`), which
    runs even if the task is cancelled before it starts."""
    import httpx

    try:
        transport = httpx.ASGITransport(app=_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://page-cache",
                                     timeout=_RECOUNT_TIMEOUT_SECONDS) as client:
            await client.get(path + (f"?{query}" if query else ""),
                             headers={_REFRESH_HEADER: _REFRESH_TOKEN})
    except Exception:  # noqa: BLE001 - logged; the kept answer stays
        log.exception("page cache: recounting %r failed; the previous answer stays", key)


async def _middleware(request, call_next):
    # The switch and the request first: a contract that fails to load must not
    # break a signed-in or non-public request (it still raises on a public one).
    if not ENABLED or not _cacheable_request(request):
        return await call_next(request)
    r = rules()
    policy = policy_for(request.url.path, r) if r.enabled else None
    if policy is None:
        return await call_next(request)

    key = _key(request)
    # ONLY OUR OWN BACKGROUND RECOUNT forces a recount. Every request here is
    # anonymous, so `X-Recount` (Admin's Refresh, sent signed in, which never
    # reaches the cache) is ignored: an anonymous caller cannot make a slow page
    # be worked out on every request.
    refresh = request.headers.get(_REFRESH_HEADER) == _REFRESH_TOKEN
    now = time.monotonic()
    claimed = False
    with _lock:
        generation = _generation
        entry = None if refresh else _entries.get(key)
        age = None if entry is None else now - entry.at
        too_old = age is not None and (age >= policy.max_age or entry.day != _utc_day())
        if entry is not None and not too_old:
            _entries.move_to_end(key)
            if age >= policy.fresh and key not in _refreshing and _app is not None:
                _refreshing.add(key)
                task = asyncio.get_running_loop().create_task(
                    _recount_in_background(key, request.url.path, request.url.query))
                _tasks.add(task)
                task.add_done_callback(_tasks.discard)
                task.add_done_callback(lambda _t, k=key: _release(k))
                return _respond(entry, "stale")
            return _respond(entry, "hit" if age < policy.fresh else "stale")
        if too_old and key in _refreshing:
            # Someone else's recount of this page is running: the old answer now.
            return _respond(entry, "stale")
        if too_old:
            _refreshing.add(key)
            claimed = True
    try:
        fresh, replay = await _work_out(request, call_next)
    except Exception:
        if entry is None:
            raise
        log.exception("page cache: recounting %r failed; sending the old answer", key)
        return _respond(entry, "stale")
    finally:
        if claimed:
            _release(key)
    if _keepable(fresh.status, fresh.headers, fresh.body, r):
        # Not stored when a write cleared the cache while this was worked out.
        _store(key, fresh, r, generation)
    elif entry is not None and fresh.status >= 500:
        # A very old answer whose recount failed: the old answer, its Age saying
        # how old, rather than an error page.
        return _respond(entry, "stale")
    replay.headers["X-Page-Cache"] = "recount" if refresh else "miss"
    return replay
