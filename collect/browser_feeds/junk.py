"""Junk flags: the team's skip rules, flagged and measured, never a drop.

Adopted from the team's pipeline (ytvideocollection, read 2026-12-10):

    short     fewer than `min_words` words (src/x/reddit/tweet_generator.py,
              MIN_WORD_COUNT = 15, over title + selftext)
    pattern   their SKIP_PATTERNS, each searched in the title and in the body
              separately (same file): `[removed]`, `[deleted]`, and a title or
              body that STARTS with hiring / job / position / career
    negative  their negative keywords (src/keyword_monitoring_collector.py): a
              term found in the text. Theirs live in a database table this
              branch cannot read, so the terms here are ours, written from the
              kinds of post a person has ruled out (contract `junk.negative_terms`).

Where ours differs from theirs, and why:

- A term is matched on word boundaries; theirs is a substring, and a substring
  finds `free` inside "freeze" (docs/measurements/control-and-reshape.md).
- A post the feed cut at "Show more" and that was not expanded is never `short`:
  its shown words are only a lower bound.
- On X a post has no title, so the start patterns read the start of the text.

Shadow: on each post, off the review page, deciding nothing. The Industry AI
lane's own filters still tier a post `filtered`; these flags sit beside that.
`browser_feeds.py junk <p>` sets each flag beside the verdicts.
"""

from __future__ import annotations

import re
from typing import Any

from collect.browser_feeds.config import Junk

METHOD = "browser_feeds.junk/1"


def _parts(post: dict[str, Any]) -> list[str]:
    text = post.get("text") or ""
    if post.get("platform") == "reddit":
        return [x for x in text.split("\n", 1) if x.strip()]  # title, body
    return [text]


def term_pattern(term: str) -> re.Pattern[str]:
    """A term as whole words, case ignored, any run of spaces between its words."""
    words = [re.escape(w) for w in term.split()]
    return re.compile(r"(?<!\w)" + r"\s+".join(words) + r"(?!\w)", re.IGNORECASE)


def flag_post(post: dict[str, Any], cfg: Junk, compiled) -> dict[str, Any]:
    if post.get("text") is None:
        return {"flags": None, "missing": "text"}
    patterns, terms = compiled
    text = post["text"]
    words = len(text.split())
    flags: list[str] = []
    if words < cfg.min_words and not (post.get("truncated") and not post.get("expanded")):
        flags.append("short")
    hit_patterns = [
        name for name, rx in patterns.items() if any(rx.search(p) for p in _parts(post))
    ]
    flags += hit_patterns
    hits = [t for t, rx in terms.items() if rx.search(text)]
    if hits:
        flags.append("negative")
    return {"flags": flags, "words": words, "negative_hits": hits}


def compile_cfg(cfg: Junk):
    patterns = {n: re.compile(p, re.IGNORECASE) for n, p in cfg.patterns.items()}
    terms = {t: term_pattern(t) for t in cfg.negative_terms}
    return patterns, terms


def flag_all(posts: list[dict[str, Any]], cfg: Junk) -> dict[str, Any]:
    """Put `junk` on every post; return the session's counts (organic posts)."""
    compiled = compile_cfg(cfg)
    counts: dict[str, int] = {}
    organic = flagged = 0
    for p in posts:
        p["junk"] = flag_post(p, cfg, compiled)
        if p.get("promoted") or p["junk"]["flags"] is None:
            continue
        organic += 1
        flagged += bool(p["junk"]["flags"])
        for f in p["junk"]["flags"]:
            counts[f] = counts.get(f, 0) + 1
    return {"method": METHOD, "organic": organic, "flagged": flagged, "flags": counts}


def report_lines(summary: dict[str, Any] | None) -> list[str]:
    if not summary:
        return ["  junk: not flagged"]
    f = summary["flags"]
    return [
        f"  junk (shadow): {summary['flagged']} of {summary['organic']} organic posts flagged"
        + (": " + ", ".join(f"{k} {v}" for k, v in sorted(f.items())) if f else "")
    ]


def scores(recs, judged, drawn) -> dict[str, dict[str, list]]:
    """Each judged organic post's flags and verdict, all judged and sample only."""
    out: dict[str, dict[str, list]] = {"all judged": {}, "random sample only": {}}
    for rec in recs:
        sampled = drawn.get(rec.get("session_id", ""), set())
        for p in rec.get("posts", []):
            v = (judged.get(p["post_id"]) or {}).get("verdict")
            j = p.get("junk") or {}
            if p.get("promoted") or v not in ("useful", "not_useful") or j.get("flags") is None:
                continue
            keys = [*j["flags"], "any flag"] if j["flags"] else ["no flag"]
            for scope in out:
                if scope == "random sample only" and p["post_id"] not in sampled:
                    continue
                for k in keys:
                    out[scope].setdefault(k, []).append(v == "useful")
    return out


def score_lines(groups: dict[str, dict[str, list]]) -> list[str]:
    if not any(groups.values()):
        return ["junk: no judged post has been flagged yet"]
    lines = ["junk flags against your verdicts (shadow; counts, not a ruling):"]
    for scope, by in groups.items():
        lines.append(f"  {scope}:")
        for k in sorted(by, key=lambda k: (k in ("any flag", "no flag"), k)):
            rows = by[k]
            lines.append(f"    {k:<14} {sum(rows)} useful of {len(rows)}")
    return lines


def term_hits(recs, judged) -> dict[str, list]:
    """Per negative term: the verdicts of the judged organic posts it hit."""
    out: dict[str, list] = {}
    for rec in recs:
        for p in rec.get("posts", []):
            v = (judged.get(p["post_id"]) or {}).get("verdict")
            if p.get("promoted") or v not in ("useful", "not_useful"):
                continue
            for t in (p.get("junk") or {}).get("negative_hits") or []:
                out.setdefault(t, []).append(v == "useful")
    return out
