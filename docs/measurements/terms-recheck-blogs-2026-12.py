"""Re-measure the terms evidence of every feed under `blog-class-a-self-hosted` (December 2026).

The ruling expires 2026-12-20, and nine of its feeds' evidence lapses on 17 or 20 Dec.
For each feed, the same three readings as the 2026-11-13 re-review (0a4ef37):

  1. robots.txt, read and applied by the board's own gate (collect/adapters/blog/robots.py
     `RobotsGate`, which honours `*` and `$` and most-specific-match, unlike the stdlib);
  2. the feed, only if robots.txt allows it: HTTP status, feed type, entry count;
  3. one current article, the feed's newest entry link, only if robots.txt allows it:
     HTTP status.

Every redirect hop is asked of robots.txt before it is followed. One request at a time,
with at least 2 s between requests to the same host. The identifying User-Agent comes
from USER_AGENT and is never written out. Counts, statuses and URLs only: no article
text is kept. `paywall_observed` and `login_required` are NOT re-examined here, as on
2026-11-13 (the article answering 200 to an anonymous request is recorded instead).

    python docs/measurements/terms-recheck-blogs-2026-12.py <out.json>
"""
from __future__ import annotations

import json
import sys
import time
from datetime import UTC, datetime
from urllib.parse import urljoin, urlsplit

from dotenv import load_dotenv

load_dotenv(override=False)

from collect.adapters.blog.parse import parse_feed  # noqa: E402
from collect.adapters.blog.robots import RobotsGate  # noqa: E402
from collect.config import settings  # noqa: E402
from collect.http import build_client  # noqa: E402
from collect.registry.sources import load_sources  # noqa: E402

RULING = "blog-class-a-self-hosted"
MAX_HOPS = 5
_last: dict[str, float] = {}


def polite_get(client, url):
    host = urlsplit(url).netloc
    wait = 2.0 - (time.monotonic() - _last.get(host, 0.0))
    if wait > 0:
        time.sleep(wait)
    try:
        return client.get(url)
    finally:
        _last[host] = time.monotonic()


def fetch(client, gate, url):
    """GET `url`, asking robots.txt for it and for every redirect hop.
    Returns (response or None, final url, refusal reason or None, hops)."""
    hops = []
    for _ in range(MAX_HOPS + 1):
        decision = gate.allows(url)
        if not decision.allowed:
            return None, url, f"robots: {decision.reason}", hops
        r = polite_get(client, url)
        if r.is_redirect and r.headers.get("location"):
            nxt = urljoin(url, r.headers["location"])
            hops.append({"from": url, "status": r.status_code, "to": nxt})
            url = nxt
            continue
        return r, url, None, hops
    return None, url, "too many redirects", hops


def feed_type(body: bytes) -> str:
    head = body[:2000].lower()
    if b"<rss" in head:
        return "rss20"
    if b"<feed" in head:
        return "atom10"
    return "unknown"


def main(out: str) -> None:
    feeds = [f for f in load_sources().source_rows() if f.get("terms_ruling") == RULING]
    rec = {"fetched_at": datetime.now(UTC).isoformat(timespec="seconds"), "ruling": RULING,
           "feeds": {}}
    with build_client(timeout=30.0, follow_redirects=False) as client:
        gate = RobotsGate(client, user_agent=settings().user_agent)
        for f in feeds:
            fid, endpoint = f["id"], f.get("endpoint")
            row: dict = {"endpoint": endpoint}
            rec["feeds"][fid] = row
            if not endpoint:
                row["error"] = "no endpoint"
                continue
            d = gate.allows(endpoint)
            # A group can only apply where robots.txt HAS rules: with no file (404) the
            # gate's reason is "no rules to break", which is not a group applying.
            applies = (d.ruling.status == "rules"
                       and "no group in this robots.txt applies" not in d.reason)
            row.update(robots_status=d.ruling.status, robots_http=d.ruling.http_status,
                       robots_group_applies=applies,
                       feed_path_allowed=d.allowed, feed_reason=d.reason)
            r, final, refused, hops = fetch(client, gate, endpoint)
            row["feed_hops"] = hops
            if r is None:
                row["feed_refused"] = refused
                continue
            row.update(feed_http=r.status_code, feed_final_url=final)
            if r.status_code != 200:
                continue
            row["feed_type"] = feed_type(r.content)
            parsed = parse_feed(r.content, feed_url=final,
                                content_type=r.headers.get("content-type"))
            row.update(entries=len(parsed.entries), malformed=parsed.malformed)
            dated = [e for e in parsed.entries if e.url]
            dated.sort(key=lambda e: e.published_at or datetime.min.replace(tzinfo=UTC),
                       reverse=True)
            if not dated:
                row["article"] = "no entry with a link"
                continue
            article = urljoin(final, dated[0].url)
            ad = gate.allows(article)
            row.update(article_url=article, robots_allows_article_path=ad.allowed,
                       article_reason=ad.reason)
            if not ad.allowed:
                continue
            ar, afinal, arefused, ahops = fetch(client, gate, article)
            row["article_hops"] = ahops
            if ar is None:
                row["article_refused"] = arefused
                continue
            row.update(article_http=ar.status_code, article_final_url=afinal)
            print(f"{fid}: robots {row['robots_status']} {row['robots_http']}, feed "
                  f"{row.get('feed_http')} {row.get('feed_type')} {row.get('entries')} entries, "
                  f"article allowed {row['robots_allows_article_path']} "
                  f"http {row.get('article_http')}",
                  flush=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(rec, fh, indent=1)


if __name__ == "__main__":
    main(sys.argv[1])
