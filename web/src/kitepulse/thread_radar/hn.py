"""THREAD RADAR, Hacker News. Phase 1 (2026-12-02): fetch and check in code,
no model. Config: config/hn.yaml. Try it with try_hn.py.

On HN the opening is a COMMENT (the story is usually a link), so a result is
a candidate comment with its own link, its parent and its story.

    search   comment, story and Ask HN queries, last `days` days (Algolia)
    group    every comment hit under its story; a comment found by several
             queries is kept once, with every query
    sort out a hiring thread (`skip_story_patterns`) gives no candidates; a
             launch (`launch_story_patterns`) goes to `research`, never replies
    trees    the stories with the most matched comments, then the biggest, up
             to `max_tree_reads`: one call each reads the whole tree. It gives
             each candidate its parent and reply count, and adds comments that
             match `tree_match_patterns` (found_by "tree")
    write    stories best first (most candidates, then most comments), each
             with its candidate comments

Separate from outreach/hackernews on purpose: Thread Radar imports nothing
from outreach/. Replies on HN are written by a person (HN forbids generated
text); nothing here drafts one.
"""

from __future__ import annotations

import html
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import engine
import yaml
from engine import ConfigError, _need

HN_FILE = engine.CONFIG_DIR / "hn.yaml"
BASE_URL = "https://hn.algolia.com/api/v1"
SEARCH = "/search"
ITEM = "/items/{id}"
ITEM_URL = "https://news.ycombinator.com/item?id={id}"
KEYS = ("days", "hits_per_query", "min_story_comments", "min_interval_seconds",
        "max_tree_reads", "comment_queries", "story_queries", "ask_queries",
        "tree_match_patterns", "skip_story_patterns", "launch_story_patterns")


def load(path: Path = HN_FILE) -> dict[str, Any]:
    """hn.yaml. Every key is required; nothing has a default. Patterns are
    compiled here, so a bad regex fails at load, not mid-run."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    for k in KEYS:
        _need(raw, k, "hn.yaml")
    cfg = dict(raw)
    for k in ("days", "hits_per_query", "min_story_comments", "max_tree_reads"):
        cfg[k] = int(raw[k])
        if cfg[k] < (1 if k != "min_story_comments" else 0):
            raise ConfigError(f"hn.yaml: {k} is {cfg[k]}")
    cfg["min_interval_seconds"] = float(raw["min_interval_seconds"])
    cfg["comment_queries"] = {str(t): [str(q) for q in qs or ()]
                              for t, qs in (raw["comment_queries"] or {}).items()}
    for k in ("story_queries", "ask_queries"):
        cfg[k] = [str(q) for q in raw[k] or ()]
    if not any(cfg["comment_queries"].values()):
        raise ConfigError("hn.yaml: comment_queries is empty")
    for k in ("tree_match_patterns", "skip_story_patterns", "launch_story_patterns"):
        try:
            cfg[k] = [re.compile(p, re.IGNORECASE) for p in raw[k] or ()]
        except re.error as exc:
            raise ConfigError(f"hn.yaml {k}: bad pattern: {exc}") from exc
    return cfg


def clean(text: str | None) -> str:
    """HN's HTML to plain text: paragraphs kept as blank lines, tags dropped,
    entities decoded."""
    if not text:
        return ""
    text = re.sub(r"<p>", "\n\n", text, flags=re.IGNORECASE)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    return "\n".join(" ".join(line.split()) for line in text.split("\n")).strip()


def story_class(cfg: dict[str, Any], title: str | None) -> tuple[str, str | None]:
    """("skip", pattern) / ("launch", pattern) / ("story", None)."""
    for kind, key in (("skip", "skip_story_patterns"), ("launch", "launch_story_patterns")):
        for p in cfg[key]:
            if title and p.search(title):
                return kind, p.pattern
    return "story", None


class Api:
    """GET calls to Algolia HN Search, spaced by `min_interval_seconds`. Every
    response body is saved raw; a failure is logged and returns None."""

    def __init__(self, http: Any, log: engine.RunLog, user_agent: str, interval: float,
                 sleep: Any = time.sleep):
        self.http, self.log, self.interval, self.sleep = http, log, interval, sleep
        self.headers = {"User-Agent": user_agent, "Accept": "application/json"}
        self.calls = 0
        self.errors = 0

    def get(self, path: str, params: dict[str, Any] | None, name: str) -> dict[str, Any] | None:
        if self.calls:
            self.sleep(self.interval)
        self.calls += 1
        try:
            resp = self.http.get(BASE_URL + path, params=params, headers=self.headers)
        except Exception as exc:  # noqa: BLE001 - logged, counted, the run goes on
            self.errors += 1
            self.log.event("fetch", f"hn call {self.calls} FAILED: {exc!r}", path=path,
                           params=params)
            return None
        raw = self.log.raw(f"hn-{name}", resp.text)
        self.log.event("fetch", f"hn call {self.calls}: {path} {params or ''} -> HTTP "
                       f"{resp.status_code}, saved raw/{raw}", path=path, params=params,
                       status=resp.status_code, raw_file=raw)
        if resp.status_code != 200:
            self.errors += 1
            return None
        try:
            return resp.json()
        except ValueError:
            self.errors += 1
            return None


def _walk(node: dict[str, Any], parent: dict[str, Any] | None, depth: int,
          out: list[tuple[dict[str, Any], dict[str, Any] | None, int]]) -> None:
    for child in node.get("children") or ():
        out.append((child, node, depth))
        _walk(child, child, depth + 1, out)


def collect(cfg: dict[str, Any], api: Api, log: engine.RunLog, now: datetime) -> dict[str, Any]:
    since = int((now - timedelta(days=cfg["days"])).timestamp())
    queries: list[dict[str, Any]] = []
    stories: dict[str, dict[str, Any]] = {}
    cands: dict[str, dict[str, Any]] = {}

    def story(sid: str, title: str | None) -> dict[str, Any]:
        s = stories.setdefault(sid, {"id": sid, "url": ITEM_URL.format(id=sid), "title": title,
                                     "link": None, "points": None, "comments": None,
                                     "created": None, "found_by": [], "tree_read": False})
        s["title"] = s["title"] or title
        return s

    # 1. searches
    searches = [("comment", t, q) for t, qs in cfg["comment_queries"].items() for q in qs]
    searches += [("story", None, q) for q in cfg["story_queries"]]
    searches += [("ask", None, q) for q in cfg["ask_queries"]]
    for kind, topic, q in searches:
        filt = f"created_at_i>{since}"
        if kind != "comment":
            filt += f",num_comments>={cfg['min_story_comments']}"
        tags = {"comment": "comment", "story": "story", "ask": "ask_hn"}[kind]
        d = api.get(SEARCH, {"query": q, "tags": tags, "numericFilters": filt,
                             "hitsPerPage": cfg["hits_per_query"]}, f"{kind}")
        hits = (d or {}).get("hits") or []
        label = f"{kind}: {q}"
        queries.append({"kind": kind, "topic": topic, "query": q, "failed": d is None,
                        "nb_hits": (d or {}).get("nbHits"), "returned": len(hits)})
        for h in hits:
            if kind == "comment":
                sid = str(h.get("story_id"))
                s = story(sid, h.get("story_title"))
                if label not in s["found_by"]:
                    s["found_by"].append(label)
                c = cands.setdefault(str(h["objectID"]), {
                    "id": str(h["objectID"]), "url": ITEM_URL.format(id=h["objectID"]),
                    "story_id": sid, "author": h.get("author"), "created": h.get("created_at"),
                    "text": clean(h.get("comment_text")), "parent_id": str(h.get("parent_id")),
                    "parent_text": None, "direct_replies": None, "replies": None,
                    "depth": None, "found_by": []})
                if label not in c["found_by"]:
                    c["found_by"].append(label)
            else:
                s = story(str(h["objectID"]), h.get("title"))
                s.update(points=h.get("points"), comments=h.get("num_comments"),
                         created=h.get("created_at"), link=h.get("url"))
                if label not in s["found_by"]:
                    s["found_by"].append(label)
        log.event("search", f"{label}: {len(hits)} hits (Algolia nbHits {(d or {}).get('nbHits')})",
                  kind=kind, topic=topic, query=q, hits=len(hits))

    # 2. sort out hiring threads and launches
    for s in stories.values():
        s["class"], s["class_pattern"] = story_class(cfg, s["title"])

    def matched(sid: str) -> int:
        return sum(1 for c in cands.values() if c["story_id"] == sid)

    # 3. trees: most matched comments first, then biggest
    order = sorted((s for s in stories.values() if s["class"] == "story"),
                   key=lambda s: (-matched(s["id"]), -(s["comments"] or 0)))
    to_read = order[: cfg["max_tree_reads"]]
    for s in to_read:
        root = api.get(ITEM.format(id=s["id"]), None, "item")
        if not root:
            continue
        s["tree_read"] = True
        s.update(title=root.get("title") or s["title"], points=root.get("points"),
                 created=root.get("created_at"), link=root.get("url") or s["link"])
        flat: list[tuple[dict[str, Any], dict[str, Any] | None, int]] = []
        _walk(root, None, 1, flat)
        s["comments_in_tree"] = sum(1 for n, _, _ in flat if n.get("text"))
        s["comments"] = s["comments"] or s["comments_in_tree"]
        added = 0
        for node, parent, depth in flat:
            cid = str(node.get("id"))
            text = clean(node.get("text"))
            if not text:
                continue
            c = cands.get(cid)
            if c is None:
                if (node.get("created_at_i") or 0) <= since:
                    continue
                pats = [p.pattern for p in cfg["tree_match_patterns"] if p.search(text)]
                if not pats:
                    continue
                c = cands[cid] = {
                    "id": cid, "url": ITEM_URL.format(id=cid), "story_id": s["id"],
                    "author": node.get("author"), "created": node.get("created_at"),
                    "text": text, "parent_id": str(node.get("parent_id")), "parent_text": None,
                    "direct_replies": None, "replies": None, "depth": None,
                    "found_by": [f"tree: {p}" for p in pats]}
                added += 1
            c["depth"] = depth
            # The direct replies' text: read by hn_model's step 2. None (not
            # []) for a comment whose tree was not read: unknown, not "none".
            c["replies"] = [t for t in (clean(k.get("text")) for k in node.get("children") or ())
                            if t]
            c["direct_replies"] = len(c["replies"])
            if parent is not root and parent is not None:
                c["parent_text"] = clean(parent.get("text"))
        log.event("tree", f"{s['id']} '{(s['title'] or '')[:70]}': {s['comments_in_tree']} "
                  f"comments, {added} added by tree_match_patterns", story=s["id"], added=added)
    not_read = [s["id"] for s in order[cfg["max_tree_reads"]:]]
    if not_read:
        log.event("tree", f"{len(not_read)} stories not read (max_tree_reads "
                  f"{cfg['max_tree_reads']}); they keep their search hits only",
                  stories=not_read)

    # 4. write
    def with_cands(s: dict[str, Any]) -> dict[str, Any]:
        cs = [c for c in cands.values() if c["story_id"] == s["id"]]
        cs.sort(key=lambda c: (c["found_by"][0].startswith("tree"),
                               -(c["direct_replies"] or 0), c["created"] or ""))
        return {**s, "candidates": cs}

    every = [with_cands(s) for s in stories.values() if s["class"] == "story"]
    replies = [s for s in every if s["candidates"]]
    # A story searched but left with no candidate is listed, not lost: "read,
    # nothing matched" differs from "never read" (tree_read says which).
    empty = [{"id": s["id"], "url": s["url"], "title": s["title"], "comments": s["comments"],
              "tree_read": s["tree_read"], "found_by": s["found_by"]}
             for s in every if not s["candidates"]]
    replies.sort(key=lambda s: (-len(s["candidates"]), -(s["comments"] or 0)))
    research = [with_cands(s) for s in stories.values() if s["class"] == "launch"]
    research.sort(key=lambda s: -(s["comments"] or 0))
    skipped = [{"id": s["id"], "url": s["url"], "title": s["title"],
                "reason": f"skip_story_patterns: {s['class_pattern']}",
                "comment_hits_ignored": matched(s["id"])}
               for s in stories.values() if s["class"] == "skip"]
    return {
        "since_epoch": since, "days": cfg["days"], "api_calls": api.calls,
        "api_errors": api.errors, "queries": queries,
        "counts": {"stories": len(stories), "reply_stories": len(replies),
                   "candidate_comments": sum(len(s["candidates"]) for s in replies),
                   "trees_read": sum(1 for s in stories.values() if s["tree_read"]),
                   "trees_not_read": len(not_read), "research": len(research),
                   "skipped": len(skipped), "no_candidates": len(empty)},
        "how_ordered": ("Stories with the most candidate comments first, then the most "
                        "comments. Within a story: comments a search found before those the "
                        "tree patterns added, then most direct replies, then oldest."),
        "stories": replies, "research": research, "skipped": skipped,
        "no_candidates": empty,
    }
