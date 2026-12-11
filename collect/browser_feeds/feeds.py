"""Which of an account's feeds a session reads, and where that feed is.

An account can have more than one feed (platforms.<p>.feeds, anooj 2026-12-10):
X's "For you" and "Following" tabs, Reddit's home and one page of the joined
communities. They are the same account, so every feed shares its guard (daily
cap, gap, pauses); only what is read differs, and each session records its feed
so the reports can set the feeds side by side.

`pick` takes the feed whose last session is oldest (a feed never run first), so
`run` alternates without anyone choosing; a named feed overrides it. Every
session before feeds existed read the home feed, and is counted as `home`.
"""

from __future__ import annotations

import json
import re

from collect.browser_feeds import guard
from collect.browser_feeds.config import FeedSpec, Platform
from collect.browser_feeds.state import StateError, session_record_paths

#: A community name as Reddit allows it; anything else in the seed list is refused.
_COMMUNITY = re.compile(r"[A-Za-z0-9_]{2,21}")


def feed_of(rec: dict) -> str:
    """The feed a session read; one from before feeds existed read home."""
    return rec.get("feed") or "home"


def url_of(plat: Platform, spec: FeedSpec) -> str:
    """Where the feed is. A seed-built page names every community in the seed list,
    and refuses a list it cannot build from rather than reading a smaller page."""
    if not spec.from_seed:
        return spec.url
    seeds = guard.seed_accounts(plat)
    if not seeds:
        raise StateError(
            f"{plat.key}: feed {spec.name!r} is built from the seed list, which is empty"
        )
    names = [s.strip().removeprefix("/").removeprefix("r/") for s in seeds]
    bad = [n for n in names if not _COMMUNITY.fullmatch(n)]
    if bad:
        raise StateError(f"{plat.key}: seed list entries are not community names: {bad}")
    return spec.from_seed.format(communities="+".join(names))


def last_started(root, plat: Platform) -> dict[str, str]:
    out: dict[str, str] = {}
    for p in session_record_paths(root, plat.key):
        rec = json.loads(p.read_text(encoding="utf-8"))
        f = feed_of(rec)
        out[f] = max(out.get(f, ""), rec.get("started_at", ""))
    return out


def pick(root, plat: Platform, name: str | None = None) -> FeedSpec:
    if name is not None:
        if name not in plat.feeds:
            raise StateError(f"{plat.key}: no feed {name!r}; have {sorted(plat.feeds)}")
        return plat.feeds[name]
    last = last_started(root, plat)
    order = list(plat.feeds)
    return min(plat.feeds.values(), key=lambda s: (last.get(s.name, ""), order.index(s.name)))
