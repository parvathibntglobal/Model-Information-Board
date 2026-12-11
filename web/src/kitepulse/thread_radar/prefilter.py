"""THREAD RADAR, X: drop repeats and engagement bait BEFORE the model is asked.

Added 2026-11-25. In the 13 try_one_phrase.py --topic runs of that day, 13 of
agent-failing's 20 judged posts were one account's copies of one viral post,
each with a word or two changed, so the exact "same words" check let every one
through and each cost a model call. Three checks, all plain code, no model:

    bait         the text matches one of `bait_patterns` (engine.yaml): the
                 hype openings of a reposted thread ("THIS IS ACTUAL F*CKING
                 GOLD"), never a word a real complaint uses on its own
    near copy    its words overlap a post already seen in this run by at
                 least `near_duplicate_min_overlap` (Jaccard over word
                 `shingle_words`-grams, @handles and links removed)
    author cap   its author already has `max_posts_per_author` posts judged
                 in this run. A post whose author X did not give is never
                 capped: an unknown author is not one author.

A dropped post is not hidden: the caller lists it with the reason (run.py's
threads.jsonl, try_one_phrase.py's result.json), and phrase_report.py counts
it in its `filtered` column.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from engine import ConfigError, Thread, _need

KEYS = ("bait_patterns", "near_duplicate_min_overlap", "shingle_words", "max_posts_per_author")
PREFIX = "prefilter: "      # every drop reason from here starts with this


@dataclass(frozen=True)
class PrefilterConfig:
    bait: tuple[re.Pattern[str], ...]
    near_min: float
    shingle_words: int
    max_per_author: int


def load(flow: dict[str, Any]) -> PrefilterConfig:
    """engine.yaml x_flow.prefilter. Every key is required; nothing has a default."""
    pf = _need(flow, "prefilter", "engine.yaml x_flow")
    for k in KEYS:
        _need(pf, k, "engine.yaml x_flow.prefilter")
    try:
        bait = tuple(re.compile(str(p), re.IGNORECASE) for p in pf["bait_patterns"])
    except re.error as exc:
        raise ConfigError(f"engine.yaml x_flow.prefilter.bait_patterns: {exc}") from exc
    near = float(pf["near_duplicate_min_overlap"])
    k, cap = int(pf["shingle_words"]), int(pf["max_posts_per_author"])
    if not 0 < near <= 1 or k < 1 or cap < 1:
        raise ConfigError("engine.yaml x_flow.prefilter: need 0 < near_duplicate_min_overlap "
                          "<= 1, shingle_words >= 1, max_posts_per_author >= 1")
    return PrefilterConfig(bait, near, k, cap)


def words(text: str) -> list[str]:
    """Lower-case words, without @handles and links."""
    kept = " ".join(w for w in text.lower().split() if not w.startswith(("@", "http")))
    return re.findall(r"\w+", kept)


def shingles(text: str, k: int) -> frozenset[tuple[str, ...]]:
    w = words(text)
    if len(w) < k:
        return frozenset({tuple(w)}) if w else frozenset()
    return frozenset(tuple(w[i:i + k]) for i in range(len(w) - k + 1))


def overlap(a: frozenset, b: frozenset) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def author(t: Thread) -> str | None:
    """The handle from the post's link, or None when X gave none ("/i/")."""
    parts = t.url.split("/")
    handle = parts[3] if len(parts) > 3 else ""
    return handle.lower() if handle and handle not in ("i", "None") else None


class Prefilter:
    """One per run. `copy_or_bait` when a post is collected, `author_full`
    just before it would be judged, `judged` once it is."""

    def __init__(self, pc: PrefilterConfig) -> None:
        self.pc = pc
        self._seen: list[tuple[str, frozenset]] = []   # (post id, shingles)
        self._authors: Counter[str] = Counter()

    def copy_or_bait(self, t: Thread) -> tuple[str, str] | None:
        """(tally, reason) when the post is bait or a near copy, else None.
        The post's words are remembered either way, so a copy of a dropped
        post is dropped too."""
        flat = " ".join(t.text.split())
        hit = next((p for p in self.pc.bait if p.search(flat)), None)
        sh = shingles(t.text, self.pc.shingle_words)
        best = max(((overlap(sh, s), pid) for pid, s in self._seen), default=(0.0, None))
        self._seen.append((t.id, sh))
        if hit:
            return "bait", f"{PREFIX}engagement bait (matches {hit.pattern!r})"
        if best[0] >= self.pc.near_min:
            return "near copy", (f"{PREFIX}near copy of {best[1]} ({best[0]:.0%} of word "
                                 f"{self.pc.shingle_words}-grams shared)")
        return None

    def author_full(self, t: Thread) -> tuple[str, str] | None:
        a = author(t)
        if a is not None and self._authors[a] >= self.pc.max_per_author:
            return "author cap", (f"{PREFIX}@{a} already has {self._authors[a]} posts judged "
                                  f"in this run (max_posts_per_author)")
        return None

    def judged(self, t: Thread) -> None:
        a = author(t)
        if a is not None:
            self._authors[a] += 1
