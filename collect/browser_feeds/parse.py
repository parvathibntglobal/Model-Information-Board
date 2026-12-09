"""Posts out of a saved feed page. Runs on the raw snapshot, so a parser fix is
re-run over stored pages (`scripts/browser_feeds.py reparse`), never re-fetched.

Each parser returns the posts in DOM order. `Feed` turns a session's
snapshots into one ranked list: a post's position is the order in which the
feed FIRST showed it. Feeds drop posts from the page as they scroll away, so
a post is kept from the snapshot that first held it.

`promoted` is True, False or None. None means the page did not say either way
- never read as "not an ad" (rule 6).

The selectors are what the pages carried when this was written (2026-12-09)
and NOT yet checked on a live logged-in page. `PARSER_VERSION` goes in every
session record so rows from a changed parser can be told apart.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from bs4 import BeautifulSoup

PARSER_VERSION = "browser_feeds.parse/1"

_X_STATUS = re.compile(r"^/([A-Za-z0-9_]{1,15})/status/(\d+)")


@dataclass(frozen=True)
class Post:
    platform: str
    post_id: str
    url: str
    author: str | None
    community: str | None  # subreddit for Reddit; None elsewhere
    promoted: bool | None
    social_context: bool  # X: "reposted" / "liked" line above the post
    kind: str | None  # Reddit post-type; None elsewhere

    def as_dict(self) -> dict:
        return asdict(self)


def parse_x(html: str) -> list[Post]:
    soup = BeautifulSoup(html, "lxml")
    out: list[Post] = []
    for art in soup.select('article[data-testid="tweet"]'):
        # The post's own link is the one wrapping its timestamp. A promoted post
        # carries no timestamp, so fall back to the first status link.
        link = None
        t = art.find("time")
        if t is not None and t.find_parent("a") is not None:
            link = t.find_parent("a")
        if link is None:
            link = next(
                (a for a in art.find_all("a", href=True) if _X_STATUS.match(a["href"])), None
            )
        if link is None:
            continue
        m = _X_STATUS.match(link["href"])
        if m is None:
            continue
        author, pid = m.group(1), m.group(2)
        ad_label = any(s.get_text(strip=True) == "Ad" for s in art.find_all("span"))
        promoted = True if ad_label else (False if t is not None else None)
        out.append(
            Post(
                platform="x",
                post_id=pid,
                url=f"https://x.com/{author}/status/{pid}",
                author=author,
                community=None,
                promoted=promoted,
                social_context=art.select_one('[data-testid="socialContext"]') is not None,
                kind=None,
            )
        )
    return out


def parse_reddit(html: str) -> list[Post]:
    soup = BeautifulSoup(html, "lxml")
    out: list[Post] = []
    for el in soup.find_all(["shreddit-post", "shreddit-ad-post"]):
        is_ad = el.name == "shreddit-ad-post"
        pid = el.get("id") or el.get("post-id")
        permalink = el.get("permalink") or el.get("content-href")
        if not pid or not permalink:
            continue
        url = permalink if permalink.startswith("http") else f"https://www.reddit.com{permalink}"
        out.append(
            Post(
                platform="reddit",
                post_id=pid,
                url=url,
                author=el.get("author"),
                community=el.get("subreddit-prefixed-name"),
                # Reddit's page marks an ad by its element, so both answers are
                # read from the page, not inferred.
                promoted=is_ad,
                social_context=False,
                kind=el.get("post-type"),
            )
        )
    return out


PARSERS = {"x": parse_x, "reddit": parse_reddit}


class Feed:
    """A session's posts in first-seen order."""

    def __init__(self, platform: str):
        self.platform = platform
        self._parse = PARSERS[platform]
        self.posts: list[dict] = []
        self._seen: set[str] = set()

    def add_snapshot(self, html: str, snapshot_index: int) -> int:
        """Fold one snapshot in; return how many posts it added."""
        added = 0
        for p in self._parse(html):
            if p.post_id in self._seen:
                continue
            self._seen.add(p.post_id)
            self.posts.append(
                {"position": len(self.posts) + 1, "first_snapshot": snapshot_index, **p.as_dict()}
            )
            added += 1
        return added
