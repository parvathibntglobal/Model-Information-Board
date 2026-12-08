"""The "AI in industries" pages, kept for a few minutes (2026-11-24, Parvathi).

WHY. Each page is worked out live from `iai_item`: the summary is about a dozen
grouped counts, and one domain's page about fifteen queries (its counts, eleven
breakdowns and a page of posts). Measured from a developer machine against the
shared database on 2026-11-24, one domain's page took ~6 s. The data changes only
when a harvest or `--relabel` writes - weekly at the most - not between two page
loads, so one answer serves everyone for `TTL_SECONDS`.

A SHORT WAIT AT MOST. The first request for a view works it out while it waits;
after that, an answer older than `TTL_SECONDS` is still sent at once and ONE
background refresh replaces it (the `/seo/indexable` pattern in judge/app.py).
A refresh that fails keeps the old answer, and the next request tries again.

RECOUNTED WHEN OVER `MAX_AGE_SECONDS` (#665 review, point 3). Refreshes happen
only when someone asks, so after a quiet weekend the kept answer predates the
weekend's harvest. An answer that old is recounted while the visitor waits (~5 s)
instead of being sent; only if that recount fails is the old answer sent, its
`counted_at` saying how old it is. ONE RECOUNT PER VIEW (#665, after merge): the
key is marked in `_refreshing` while it runs, so a visitor arriving meanwhile gets
the old answer at once rather than starting a recount of their own. An
error (an unknown domain, a bad filter) is raised and never kept. An answer that
carries a `reason` (the tables could not be read) is never kept either, so a
migration is seen on the next load.

At most `MAX_ENTRIES` views are kept, the least recently read dropped first: each
combination of a domain's tab, filters, order and page is its own view.

AND AT MOST `MAX_TOTAL_BYTES` IN ALL (2026-12-08, Parvathi): 256 views had no size
limit, on a web service whose memory is most of its bill. An answer's size is its
JSON as sent, counted once when it is stored; least recently read go first until
both limits hold. An answer larger than `MAX_BODY_BYTES` is sent and not kept, and
that is logged, because a page not kept is worked out again on every visit. The two
limits are `industry_ai_cache` in contract/page_cache.yaml, beside the public
cache's own (#727). THE JSON SIZE IS NOT THE MEMORY HELD: the same answer as Python
objects takes several times more, so these limits bound what is kept, not the
process's memory exactly. Measured 2026-12-08 against the shared database, by
building each view once: the largest answer was `trends-state` at 3,805,186 bytes,
then `news-stories-full` at 2,799,222 and the default `news-stories` at 750,711; a
domain's Kept page was 45-48 KB (3 domains), the summary 14 KB.

Every answer says when it was counted (`counted_at`, UTC), and the page shows it,
so a kept answer never reads as live (rule 11).
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Hashable
from datetime import UTC, datetime
from typing import Any

from judge import page_cache

log = logging.getLogger(__name__)

TTL_SECONDS = 600
MAX_AGE_SECONDS = 3600
MAX_ENTRIES = 256
#: From contract/page_cache.yaml `industry_ai_cache`; no default in code (rule 12).
MAX_TOTAL_BYTES, MAX_BODY_BYTES = page_cache.industry_ai_limits()

#: key -> (worked out at, monotonic; the answer)
_entries: OrderedDict[Hashable, tuple[float, dict]] = OrderedDict()
#: key -> the kept answer's size in JSON bytes; `_bytes` is their sum.
_sizes: dict[Hashable, int] = {}
_bytes = 0
_refreshing: set[Hashable] = set()
_lock = threading.Lock()


def _work(build: Callable[[], dict]) -> dict:
    answer = build()
    answer["counted_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    return answer


def _size(answer: dict) -> int:
    """The answer's size as sent: its JSON, in UTF-8 bytes. `default=str` because a
    route's answer may hold a date that FastAPI, not json, would serialise."""
    return len(json.dumps(answer, default=str).encode("utf-8"))


def _drop(key: Hashable) -> None:
    """Forget one kept answer and its bytes. The caller holds `_lock`."""
    global _bytes
    _entries.pop(key, None)
    _bytes -= _sizes.pop(key, 0)


def _store(key: Hashable, answer: dict) -> None:
    global _bytes
    if answer.get("reason"):
        return
    size = _size(answer)
    with _lock:
        if size > MAX_BODY_BYTES:
            # Not kept, and an older answer for this view is forgotten too, so the
            # page never keeps showing a count the newer one replaced.
            _drop(key)
            log.warning("industry-ai: %r is %s bytes, over max_body_bytes %s; sent, not kept",
                        key, size, MAX_BODY_BYTES)
            return
        _drop(key)
        _entries[key] = (time.monotonic(), answer)
        _sizes[key] = size
        _bytes += size
        while _entries and (len(_entries) > MAX_ENTRIES or _bytes > MAX_TOTAL_BYTES):
            _drop(next(iter(_entries)))


def size() -> tuple[int, int]:
    """(answers kept, JSON bytes kept) - for a health line or a test."""
    with _lock:
        return len(_entries), _bytes


def _refresh(key: Hashable, build: Callable[[], dict]) -> None:
    try:
        _store(key, _work(build))
    except Exception:  # noqa: BLE001 - a failed refresh keeps the last answer served
        log.exception("industry-ai: refreshing %r failed; the previous answer stays", key)
    finally:
        with _lock:
            _refreshing.discard(key)


def cached(key: Hashable, build: Callable[[], dict]) -> dict[str, Any]:
    """The kept answer for `key`, or `build()`'s - see the module docstring."""
    with _lock:
        entry = _entries.get(key)
        too_old = entry is not None and time.monotonic() - entry[0] >= MAX_AGE_SECONDS
        if entry is not None and not too_old:
            _entries.move_to_end(key)
            if time.monotonic() - entry[0] >= TTL_SECONDS and key not in _refreshing:
                _refreshing.add(key)
                threading.Thread(
                    target=_refresh, args=(key, build), name="industry-ai-refresh", daemon=True
                ).start()
            return entry[1]
        if too_old:
            # ONE RECOUNT AT A TIME: another visitor's recount (or a background
            # refresh) of this view is running, so send the old answer at once.
            if key in _refreshing:
                return entry[1]
            _refreshing.add(key)
    try:
        answer = _work(build)
        # Kept before the mark below is cleared, so no visitor sees the old answer
        # as unclaimed in between and starts a second recount.
        _store(key, answer)
    except Exception:
        if not too_old:
            raise
        # The recount of a very old answer failed: the old answer, whose counted_at
        # says its age, rather than no page. An error with nothing kept still raises.
        log.exception("industry-ai: recounting %r failed; sending the old answer", key)
        return entry[1]
    finally:
        if too_old:
            with _lock:
                _refreshing.discard(key)
    return answer


def clear() -> None:
    """Forget every kept answer (tests; and after a write, if one ever runs here)."""
    global _bytes
    with _lock:
        _entries.clear()
        _sizes.clear()
        _bytes = 0


def forget(prefix: Hashable) -> None:
    """Forget the kept answers whose key starts with `prefix`, after a write that
    changes them - the AI in industries blogs, when a story is approved, rejected or
    moved back (2026-12-01). The other pages kept here are left alone: recounting
    them takes seconds, and nothing they show has changed."""
    with _lock:
        for key in [k for k in _entries if isinstance(k, tuple) and k[:1] == (prefix,)]:
            _drop(key)
