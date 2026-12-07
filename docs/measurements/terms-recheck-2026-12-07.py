"""Re-check the facts the X, arXiv, Dev.to and Hacker News terms rulings rest on (2026-12-07).

robots.txt for each host with the project's identifying User-Agent (USER_AGENT, never
written out), then ONE request each to the arXiv, Dev.to and HN Algolia APIs to confirm the
response shape and that no credential is sent. NO X REQUEST: its evidence had gone stale on
2026-12-06, so the gate forbids one. Output: terms-recheck-2026-12-07.json beside this file.

    python docs/measurements/terms-recheck-2026-12-07.py <out.json>
"""
import json
import sys
import time
import urllib.robotparser
from datetime import UTC, datetime

from dotenv import load_dotenv

load_dotenv(override=False)
from collect.http import build_client  # noqa: E402

out = sys.argv[1]
HOSTS = {
    "export.arxiv.org": ["/api/query"],
    "arxiv.org": ["/abs/2401.00001", "/api/query"],
    "twitter241.p.rapidapi.com": ["/search-v2"],
    "dev.to": ["/api/articles/search", "/api/articles"],
    "hn.algolia.com": ["/api/v1/search", "/api/v1/search_by_date"],
    "news.ycombinator.com": ["/item"],
}
rec = {"fetched_at": datetime.now(UTC).isoformat(timespec="seconds"), "robots": {}, "api": {}}
with build_client(timeout=30.0, follow_redirects=True) as c:
    ua = c.headers["User-Agent"]
    for host, paths in HOSTS.items():
        r = c.get(f"https://{host}/robots.txt")
        text = r.text if r.status_code == 200 else ""
        lines = [ln.strip() for ln in text.splitlines()]
        rules = [ln for ln in lines if ln and not ln.startswith("#")]
        rp = urllib.robotparser.RobotFileParser()
        rp.parse(text.splitlines())
        rec["robots"][host] = {
            "http": r.status_code,
            "final_url_host": r.url.host,
            "lines": len(lines),
            "rule_lines": len(rules),
            "star_group": rules[:40],
            "allowed_for_our_agent": {p: (rp.can_fetch(ua, p) if r.status_code == 200 else None)
                                      for p in paths},
        }
        time.sleep(1)

    r = c.get("https://export.arxiv.org/api/query",
              params={"search_query": "all:language model", "max_results": 1})
    atom = "<feed" in r.text and "http://www.w3.org/2005/Atom" in r.text
    rec["api"]["arxiv"] = {"http": r.status_code, "content_type": r.headers.get("content-type"),
                           "atom_feed": atom, "has_entry": "<entry>" in r.text}
    time.sleep(3)  # arXiv's published rate: one request per three seconds
    r = c.get("https://dev.to/api/articles/search", params={"q": "llm", "per_page": 1})
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else None
    first = (body or [None])[0] if isinstance(body, list) else None
    rec["api"]["devto"] = {"http": r.status_code, "content_type": r.headers.get("content-type"),
                           "json_list": isinstance(body, list),
                           "first_keys": sorted(first)[:40] if isinstance(first, dict) else None}
    r = c.get("https://hn.algolia.com/api/v1/search", params={"query": "llm", "hitsPerPage": 1})
    body = r.json()
    hit = (body.get("hits") or [None])[0]
    rec["api"]["hackernews"] = {"http": r.status_code,
                                "content_type": r.headers.get("content-type"),
                                "has_hits": "hits" in body,
                                "hit_keys": sorted(hit)[:40] if isinstance(hit, dict) else None}
    rec["credential_headers_sent"] = sorted(k for k in c.headers if k.lower() in
                                            ("authorization", "x-rapidapi-key", "api-key"))

with open(out, "w", encoding="utf-8") as f:
    json.dump(rec, f, indent=1)
