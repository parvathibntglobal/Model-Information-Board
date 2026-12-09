"""THREAD RADAR: find public threads whose author has a problem Kite Pulse solves.

Separate from outreach on purpose: it imports nothing from `outreach/`, has no
reply step and no database. One run does, in order:

    1. load      config/reddit_keywords.yaml (14 topics + Reddit phrases),
                 config/engine.yaml
    2. fetch     Reddit search, round-robin over the problems, until
                 (X has its own per-topic flow since 2026-11-24: x_flow.py)
                 every problem has `max_per_problem` threads, `max_threads`
                 threads are kept, or `max_calls` calls are spent
    3. check     code only: every word of a phrase in the text, a context word
                 where the problem needs one, not too old, not a duplicate,
                 and room left under the problem it counts toward
    4. sort      DeepSeek, one forced tool call per kept thread; it PROPOSES a
                 problem, a kind and a fit. Code checks every field. It hides
                 nothing: a thread it rates low is still in the review file.
    5. write     review.json, model-picks.json and review.csv for the person,
                 and the full logs

Every API response, every check and every model call is logged (see
`RunLog`). An LLM may propose, it may never decide (CLAUDE.md rule 2): the
model's answer only orders the review file.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
CONFIG_DIR = HERE / "config"
PROMPT_FILE = HERE / "prompts" / "system.md"
# Reddit's phrases, and the topic list both platforms use (x_keywords.yaml
# must name the same topics). Was keywords.yaml until 2026-11-26.
REDDIT_KEYWORDS = "reddit_keywords.yaml"

REDDIT_SEARCH = "/getSearchPosts"
REDDIT_COMMENTS = "/getPostComments"
X_SEARCH = "/search-v2"
X_REPLIES = "/comments"
BEST_REPLY_MAX_WORDS = 30
OPENROUTER_URL = "https://openrouter.ai/api/v1"

KINDS = ("asking_for_help", "complaint", "discussion", "showing_own_tool",
         "guide_or_tutorial", "news_or_release", "benchmark_or_experiment", "other")
# "other" joined 2026-11-23: the prompt files jokes, memes, ads and promos
# there, and says they are always low.
LOW_ONLY_KINDS = ("showing_own_tool", "guide_or_tutorial", "news_or_release",
                  "benchmark_or_experiment", "other")
YES_NO = ("yes", "no", "unclear")
WHO = ("team", "individual", "unclear")
FIT = ("high", "medium", "low")
REASON_MAX_WORDS = 30


class ConfigError(RuntimeError):
    pass


# --------------------------------------------------------------------- config

@dataclass(frozen=True)
class Problem:
    key: str
    number: int
    title: str
    description: str
    example: str
    needs_context: bool
    phrases: tuple[str, ...]


@dataclass(frozen=True)
class Config:
    problems: tuple[Problem, ...]
    context_words: tuple[str, ...]
    engine: dict[str, Any]

    def problem(self, key: str) -> Problem:
        return next(p for p in self.problems if p.key == key)


def _need(mapping: Any, key: str, where: str) -> Any:
    if not isinstance(mapping, dict) or key not in mapping or mapping[key] is None:
        raise ConfigError(f"{where}: missing {key!r}")
    return mapping[key]


def load_config(config_dir: Path = CONFIG_DIR) -> Config:
    kw = yaml.safe_load((config_dir / REDDIT_KEYWORDS).read_text(encoding="utf-8"))
    eng = yaml.safe_load((config_dir / "engine.yaml").read_text(encoding="utf-8"))
    problems = []
    for key, p in _need(kw, "problems", REDDIT_KEYWORDS).items():
        where = f"{REDDIT_KEYWORDS} problems.{key}"
        phrases = tuple(_need(p, "phrases", where))
        if not phrases:
            raise ConfigError(f"{where}: no phrases")
        problems.append(Problem(key, int(_need(p, "number", where)), _need(p, "title", where),
                                " ".join(str(_need(p, "description", where)).split()),
                                " ".join(str(_need(p, "example", where)).split()),
                                bool(_need(p, "needs_context", where)), phrases))
    # X's own settings (`x_flow`) are checked by x_flow.load_x_config.
    for path in (("sources", "reddit", "max_threads"), ("sources", "reddit", "max_calls"),
                 ("sources", "reddit", "max_per_problem"),
                 ("sources", "reddit", "sort"), ("sources", "reddit", "rapidapi_host"),
                 ("sources", "reddit", "key_env"), ("sources", "x", "rapidapi_host"),
                 ("sources", "x", "key_env"), ("x_flow",), ("max_thread_age_days",),
                 ("min_interval_seconds",), ("phrase_window_extra_words",),
                 ("long_post_chars",),
                 ("model", "name"), ("model", "max_output_tokens"), ("model", "reasoning"),
                 ("model", "run_budget_usd"), ("model", "max_input_chars"),
                 ("sources", "reddit", "time"), ("sources", "reddit", "subreddits"),
                 ("replies", "min_replies"),
                 ("replies", "max_fetches"), ("replies", "max_shown"),
                 ("replies", "max_chars_each")):
        node = eng
        for i, k in enumerate(path):
            node = _need(node, k, "engine.yaml " + ".".join(path[:i]) if i else "engine.yaml")
    return Config(tuple(sorted(problems, key=lambda p: p.number)),
                  tuple(_need(kw, "context_words", REDDIT_KEYWORDS)), eng)


# -------------------------------------------------------------------- matching

_WORD = re.compile(r"\w+")
_ENDINGS = r"(?:s|es|d|ed|ing)?"


@cache
def _patterns(phrase: str) -> tuple[re.Pattern[str], ...]:
    words = _WORD.findall(phrase.lower())
    if not words:
        raise ValueError(f"phrase has no words: {phrase!r}")
    return tuple(re.compile(rf"{re.escape(w)}{_ENDINGS}", re.I) for w in words)


def phrase_span(phrase: str, text: str) -> int | None:
    """The fewest consecutive words of `text` that hold every word of `phrase`
    (whole words, any order, one plain ending allowed). None when a word is
    missing. "claude weekly limit" in "hit my Claude weekly limit" is 3."""
    pats = _patterns(phrase)
    hits = sorted((i, k) for i, tok in enumerate(_WORD.findall(text))
                  for k, p in enumerate(pats) if p.fullmatch(tok))
    need = len(pats)
    best, count, have, left = None, 0, Counter(), 0
    for right in range(len(hits)):
        k = hits[right][1]
        have[k] += 1
        if have[k] == 1:
            count += 1
        while count == need:
            width = hits[right][0] - hits[left][0] + 1
            best = width if best is None else min(best, width)
            lk = hits[left][1]
            have[lk] -= 1
            if have[lk] == 0:
                count -= 1
            left += 1
    return best


def phrase_in(phrase: str, text: str, extra_words: int = 0) -> bool:
    """Every word of `phrase` is in `text`, within len(phrase) + extra_words
    consecutive words. extra_words=0 means the words stand together."""
    span = phrase_span(phrase, text)
    return span is not None and span <= len(_patterns(phrase)) + extra_words


def matched_phrases(cfg: Config, text: str) -> list[tuple[str, str]]:
    """Every (problem key, phrase) whose phrase is in the text and whose context
    rule holds. Several problems can match one thread; all are kept."""
    extra = cfg.engine["phrase_window_extra_words"]
    has_context = any(phrase_in(w, text) for w in cfg.context_words)
    return [(p.key, ph) for p in cfg.problems for ph in p.phrases
            if phrase_in(ph, text, extra) and (has_context or not p.needs_context)]


def reddit_query(cfg: Config, phrase: str) -> str:
    """One Reddit search: the phrase, limited to the configured subreddits."""
    subs = cfg.engine["sources"]["reddit"]["subreddits"]
    return f"{phrase} (" + " OR ".join(f"subreddit:{s}" for s in subs) + ")"


# --------------------------------------------------------------------- threads

@dataclass
class Thread:
    platform: str
    id: str
    url: str
    title: str
    text: str
    place: str                       # subreddit, or "@handle"
    created: str | None              # ISO UTC
    comments: int | None
    found_by: str                    # "problem-key: search"
    matched: list[tuple[str, str]] = field(default_factory=list)
    counted_under: str | None = None  # the ONE problem whose cap this thread uses
    status: str = "new"              # kept | dropped
    drop_reason: str | None = None
    model: dict[str, Any] | None = None
    replies: list[str] | None = None  # None = not fetched; [] = fetched, none came back
    # X only (2026-11-24); None on Reddit and in runs written before then.
    conversation_id: str | None = None   # the root post of the conversation
    reply_to: str | None = None          # handle this post replies to, no "@"
    # Keyword points of x_flow's first version. Nothing reads it since the
    # second version (2026-11-24); kept so threads.jsonl from earlier runs
    # still load for --resort.
    match_points: int | None = None


def _iso(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts, UTC).isoformat() if ts else None


def reddit_threads(payload: dict[str, Any], found_by: str) -> tuple[list[Thread], str | None]:
    data = payload.get("data")
    if not isinstance(data, dict) or "posts" not in data:
        raise ValueError(f"Reddit response has no data.posts: {str(payload)[:200]}")
    out = []
    for raw in data["posts"] or []:
        p = raw.get("data", raw)
        out.append(Thread(
            "reddit", f"reddit:{p.get('id')}",
            "https://www.reddit.com" + (p.get("permalink") or ""),
            p.get("title") or "", p.get("selftext") or "", f"r/{p.get('subreddit')}",
            _iso(p.get("created_utc")), p.get("num_comments"), found_by))
    return out, data.get("cursor") or None


_TWEET_TYPES = ("Tweet", "TweetWithVisibilityResults")


def _tweets_in(node: Any, found: list[dict[str, Any]]) -> None:
    """Every tweet object under `node`, except ads. An object with a
    `__typename` counts only when X calls it a tweet: a User has `rest_id`,
    `legacy` and `core` too, and was read as a post with no handle, date or
    count (4 or 5 per search in the 2026-11-25 probe runs, every one an
    advertiser's profile). A promoted entry (one carrying `promotedMetadata`)
    is skipped whole: the ad tweet and its advertiser."""
    if isinstance(node, dict):
        if node.get("promotedMetadata"):
            return
        if node.get("rest_id") and ("legacy" in node or "core" in node):
            if node.get("__typename", "Tweet") in _TWEET_TYPES:
                found.append(node)
            return
        for v in node.values():
            _tweets_in(v, found)
    elif isinstance(node, list):
        for v in node:
            _tweets_in(v, found)


def x_threads(payload: dict[str, Any], found_by: str) -> tuple[list[Thread], str | None]:
    if "result" not in payload:
        raise ValueError(f"X response has no result: {str(payload)[:200]}")
    found: list[dict[str, Any]] = []
    _tweets_in(payload["result"], found)
    out, seen = [], set()
    for r in found:
        if r.get("__typename") == "TweetWithVisibilityResults" and "tweet" in r:
            r = r["tweet"]
        leg = r.get("legacy") or {}
        user = ((r.get("core") or {}).get("user_results") or {}).get("result") or {}
        handle = ((user.get("core") or {}).get("screen_name")
                  or (user.get("legacy") or {}).get("screen_name"))
        note = ((r.get("note_tweet") or {}).get("note_tweet_results") or {}).get("result") or {}
        tid = r.get("rest_id") or leg.get("id_str")
        if not tid or tid in seen:
            continue
        seen.add(tid)
        created = None
        if leg.get("created_at"):
            created = datetime.strptime(leg["created_at"], "%a %b %d %H:%M:%S %z %Y") \
                .astimezone(UTC).isoformat()
        reply_to = leg.get("in_reply_to_screen_name")
        out.append(Thread("x", f"x:{tid}", f"https://x.com/{handle or 'i'}/status/{tid}", "",
                          note.get("text") or leg.get("full_text") or "",
                          f"@{handle}" + (f", replying to @{reply_to}" if reply_to else ""),
                          created, leg.get("reply_count"), found_by,
                          conversation_id=leg.get("conversation_id_str"), reply_to=reply_to))
    cursor = payload.get("cursor") or {}
    return out, (cursor.get("bottom") if isinstance(cursor, dict) else None)


def x_replies(payload: dict[str, Any], root_id: str) -> list[str]:
    """Reply texts in one X /comments response, in the order received. Only
    tweets in the thread's own conversation: the response also carries
    promoted tweets (fitness-app ads in the 2026-11-23 probe), which belong to
    other conversations and are left out."""
    found: list[dict[str, Any]] = []
    _tweets_in(payload, found)
    out, seen = [], set()
    for r in found:
        if r.get("__typename") == "TweetWithVisibilityResults" and "tweet" in r:
            r = r["tweet"]
        leg = r.get("legacy") or {}
        tid = r.get("rest_id") or leg.get("id_str")
        if not tid or tid == root_id or tid in seen:
            continue
        if leg.get("conversation_id_str") != root_id:
            continue
        seen.add(tid)
        note = ((r.get("note_tweet") or {}).get("note_tweet_results") or {}).get("result") or {}
        text = note.get("text") or leg.get("full_text") or ""
        if text.strip():
            out.append(text)
    return out


def reddit_replies(payload: dict[str, Any]) -> list[str]:
    """Comment bodies in one Reddit /getPostComments response: each top-level
    comment followed by its direct replies. Deleted and removed ones left out."""
    data = payload.get("data")
    if not isinstance(data, list) or len(data) < 2:
        raise ValueError(f"Reddit comments response has no comment listing: {str(payload)[:200]}")
    out: list[str] = []

    def take(children: list[dict[str, Any]], depth: int) -> None:
        for c in children or []:
            if c.get("kind") != "t1":
                continue
            d = c.get("data") or {}
            body = d.get("body") or ""
            if body.strip() and body not in ("[deleted]", "[removed]"):
                out.append(body)
            replies = d.get("replies")
            if depth == 0 and isinstance(replies, dict):
                take(((replies.get("data") or {}).get("children")) or [], 1)

    take(((data[1] or {}).get("data") or {}).get("children") or [], 0)
    return out


# ------------------------------------------------------------------------ logs

class RunLog:
    """Everything a run did, in three forms:

    run.log        one human-readable line per step, timestamped
    events.jsonl   the same steps as JSON, with every field
    raw/NNN-*.json every API response body exactly as received
    """

    def __init__(self, out_dir: Path, echo: bool = True):
        self.dir = out_dir
        (out_dir / "raw").mkdir(parents=True, exist_ok=True)
        self._text = (out_dir / "run.log").open("a", encoding="utf-8")
        self._json = (out_dir / "events.jsonl").open("a", encoding="utf-8")
        self.echo = echo
        self.raw_count = 0

    def event(self, step: str, message: str, **fields: Any) -> None:
        now = datetime.now(UTC).isoformat(timespec="seconds")
        self._text.write(f"{now} [{step}] {message}\n")
        self._json.write(json.dumps({"at": now, "step": step, "message": message, **fields},
                                    ensure_ascii=False, default=str) + "\n")
        self._text.flush()
        self._json.flush()
        if self.echo:
            print(f"[{step}] {message}", flush=True)

    def raw(self, name: str, body: str) -> str:
        self.raw_count += 1
        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()[:12]
        path = self.dir / "raw" / f"{self.raw_count:03d}-{name}-{digest}.json"
        path.write_text(body, encoding="utf-8")
        return path.name

    def close(self) -> None:
        self._text.close()
        self._json.close()


# ----------------------------------------------------------------------- fetch

@dataclass
class SourceStats:
    calls: int = 0
    http_errors: int = 0
    posts_read: int = 0
    kept: int = 0
    dropped: Counter = field(default_factory=Counter)
    quota_left: str | None = None
    stopped_because: str | None = None
    reply_calls: int = 0             # on top of `calls`; capped by replies.max_fetches
    reply_threads: int = 0           # threads whose replies came back readable
    per_problem: Counter = field(default_factory=Counter)  # kept, by counted_under
    skipped_searches: int = 0        # searches not sent because their problem was full

    def as_dict(self) -> dict[str, Any]:
        # Not dataclasses.asdict: it rebuilds a Counter from (key, value)
        # pairs and counts the pairs, which made tuple keys.
        return {**{k: v for k, v in vars(self).items() if k not in ("dropped", "per_problem")},
                "dropped": dict(self.dropped), "per_problem": dict(self.per_problem)}


def assign_problem(t: Thread, searched: str, counts: Counter, cap: int) -> str | None:
    """The one problem a kept thread counts toward: the problem whose search
    found it, when the thread matched that problem and it has room; otherwise
    the lowest-numbered matched problem with room (`t.matched` is in problem
    order). None when every problem it matched is full."""
    keys = list(dict.fromkeys(k for k, _ in t.matched))
    if searched in keys:
        keys.remove(searched)
        keys.insert(0, searched)
    return next((k for k in keys if counts[k] < cap), None)


def _api_get(http: Any, log: RunLog, platform: str, host: str, key: str, user_agent: str,
             path: str, params: dict[str, Any], stats: SourceStats,
             replies: bool = False) -> dict[str, Any] | None:
    if replies:
        stats.reply_calls += 1
        label, n = "reply call", stats.reply_calls
    else:
        stats.calls += 1
        label, n = "call", stats.calls
    try:
        resp = http.get(f"https://{host}{path}", params=params, headers={
            "x-rapidapi-key": key, "x-rapidapi-host": host,
            "User-Agent": user_agent, "Accept": "application/json"})
    except Exception as exc:  # noqa: BLE001 - logged, counted, and the run goes on
        stats.http_errors += 1
        log.event("fetch", f"{platform} {label} {n} FAILED: {exc!r}",
                  platform=platform, path=path, params=params)
        return None
    stats.quota_left = resp.headers.get("x-ratelimit-requests-remaining", stats.quota_left)
    raw_file = log.raw(f"{platform}-{'replies-' if replies else ''}{n:02d}", resp.text)
    log.event("fetch", f"{platform} {label} {n}: {path} {params} -> HTTP "
              f"{resp.status_code}, quota left {stats.quota_left}, saved raw/{raw_file}",
              platform=platform, path=path, params=params, status=resp.status_code,
              quota_left=stats.quota_left, raw_file=raw_file)
    if resp.status_code != 200:
        stats.http_errors += 1
        return None
    try:
        return resp.json()
    except ValueError:
        stats.http_errors += 1
        log.event("fetch", f"{platform} {label} {n}: body is not JSON", platform=platform)
        return None


def check_thread(cfg: Config, t: Thread, seen: set[str], now: datetime) -> str | None:
    """Code-only checks. Returns the drop reason, or None to keep."""
    if t.id in seen:
        return "duplicate"
    max_age = timedelta(days=cfg.engine["max_thread_age_days"])
    if t.created and now - datetime.fromisoformat(t.created) > max_age:
        return f"older than {cfg.engine['max_thread_age_days']} days"
    t.matched = matched_phrases(cfg, f"{t.title}\n{t.text}")
    if not t.matched:
        extra = cfg.engine["phrase_window_extra_words"]
        has_any = any(phrase_in(ph, f"{t.title}\n{t.text}", extra)
                      for p in cfg.problems for ph in p.phrases)
        return "phrase found but no AI-tool word" if has_any else "no phrase in the text"
    return None


def fetch_platform(cfg: Config, http: Any, log: RunLog, platform: str, *, key: str, host: str,
                   user_agent: str, now: datetime, sleep: Any = time.sleep
                   ) -> tuple[list[Thread], list[Thread], SourceStats]:
    """Round-robin over the problems so every problem gets searched before any
    gets a second page. Each problem keeps at most `max_per_problem` threads
    (see `assign_problem`); a full problem's remaining searches are skipped
    without a call. Returns (kept, dropped, stats)."""
    src = cfg.engine["sources"][platform]
    cap = src["max_per_problem"]
    stats = SourceStats()
    queue: list[tuple[str, str, str | None]] = []      # (problem, search text, cursor)
    # Both platforms: one search per phrase, taken in turns (phrase 1 of every
    # topic, then phrase 2, ...), so a run that stops early has still searched
    # every topic at least once.
    longest = max(len(p.phrases) for p in cfg.problems)
    for i in range(longest):
        for p in cfg.problems:
            if i < len(p.phrases):
                ph = p.phrases[i]
                queue.append((p.key, ph, None))
    kept: list[Thread] = []
    dropped: list[Thread] = []
    seen: set[str] = set()
    log.event("fetch", f"{platform}: start. limits {src['max_threads']} threads, "
              f"{cap} per problem, {src['max_calls']} calls; {len(queue)} searches queued",
              platform=platform, queue=[q[:2] for q in queue])
    while queue:
        if len(kept) >= src["max_threads"]:
            stats.stopped_because = f"kept {src['max_threads']} threads (the limit)"
            break
        if all(stats.per_problem[p.key] >= cap for p in cfg.problems):
            stats.stopped_because = f"every problem has {cap} threads (the per-problem limit)"
            break
        if stats.calls >= src["max_calls"]:
            stats.stopped_because = f"spent {src['max_calls']} calls (the limit)"
            break
        problem, search, cursor = queue.pop(0)
        if stats.per_problem[problem] >= cap:
            stats.skipped_searches += 1
            log.event("fetch", f"{platform}: skip '{search[:80]}': {problem} already has "
                      f"{cap} threads", platform=platform, problem=problem)
            continue
        if stats.calls:
            sleep(cfg.engine["min_interval_seconds"])
        if platform != "reddit":
            raise ValueError(f"fetch_platform is Reddit only; {platform} runs in x_flow.py")
        params = {"query": reddit_query(cfg, search), "sort": src["sort"]}
        if src["sort"] == "TOP":
            params["time"] = src["time"]
        path = REDDIT_SEARCH
        if cursor:
            params["cursor"] = cursor
        payload = _api_get(http, log, platform, host, key, user_agent, path, params, stats)
        if payload is None:
            continue
        try:
            parse = reddit_threads if platform == "reddit" else x_threads
            threads, next_cursor = parse(payload, f"{problem}: {search}")
        except ValueError as exc:
            stats.http_errors += 1
            log.event("fetch", f"{platform}: could not read the response: {exc}")
            continue
        stats.posts_read += len(threads)
        new_kept = 0
        for t in threads:
            reason = check_thread(cfg, t, seen, now)
            detail = reason
            if reason is None and len(kept) >= src["max_threads"]:
                reason = detail = "over the thread limit"
            if reason is None:
                t.counted_under = assign_problem(t, problem, stats.per_problem, cap)
                if t.counted_under is None:
                    reason = "topic full"
                    detail = ("topic full: every matched topic ("
                              + ", ".join(dict.fromkeys(k for k, _ in t.matched))
                              + f") already has {cap}")
            seen.add(t.id)
            if reason:
                t.status, t.drop_reason = "dropped", detail
                stats.dropped[reason] += 1
                dropped.append(t)
                log.event("check", f"{platform} DROP {t.id}: {detail}",
                          thread=t.id, reason=detail, title=(t.title or t.text)[:120])
            else:
                t.status = "kept"
                kept.append(t)
                stats.per_problem[t.counted_under] += 1
                new_kept += 1
                log.event("check", f"{platform} KEEP {t.id} under {t.counted_under}: matched "
                          + "; ".join(f"{k}: {ph}" for k, ph in t.matched),
                          thread=t.id, matched=t.matched, counted_under=t.counted_under,
                          title=(t.title or t.text)[:120])
        log.event("fetch", f"{platform}: '{search[:80]}' gave {len(threads)} posts, kept "
                  f"{new_kept}; total kept {len(kept)}", platform=platform, problem=problem)
        if next_cursor and threads:
            queue.append((problem, search, next_cursor))
    else:
        stats.stopped_because = "every search was used up"
    stats.kept = len(kept)
    # Every problem named, including the ones with 0: "searched, nothing kept"
    # must read differently from "never reached" (the stop reason says which).
    log.event("fetch", f"{platform}: kept per problem: " + ", ".join(
        f"#{p.number} {p.key} {stats.per_problem[p.key]}" for p in cfg.problems)
        + f"; {stats.skipped_searches} searches skipped because their problem was full",
        platform=platform, per_problem={p.key: stats.per_problem[p.key] for p in cfg.problems})
    fetch_replies(cfg, http, log, platform, kept, key=key, host=host,
                  user_agent=user_agent, stats=stats, sleep=sleep)
    log.event("fetch", f"{platform}: done. {stats.calls} search calls, {stats.posts_read} posts "
              f"read, {stats.kept} kept; {stats.reply_calls} reply calls, replies read for "
              f"{stats.reply_threads} threads. Stopped: {stats.stopped_because}",
              platform=platform, stats=stats.as_dict())
    return kept, dropped, stats


def fetch_replies(cfg: Config, http: Any, log: RunLog, platform: str, kept: list[Thread], *,
                  key: str, host: str, user_agent: str, stats: SourceStats,
                  sleep: Any = time.sleep) -> None:
    """Read the replies of the busiest kept threads: at least
    `replies.min_replies` replies as the platform reports them, busiest first,
    at most `replies.max_fetches` calls. A thread whose replies were not read
    keeps `replies = None`, and the review file says so."""
    rc = cfg.engine["replies"]
    busy = sorted((t for t in kept if (t.comments or 0) >= rc["min_replies"]),
                  key=lambda t: -(t.comments or 0))
    picked = busy[: rc["max_fetches"]]
    log.event("replies", f"{platform}: {len(busy)} kept threads have {rc['min_replies']}+ "
              f"replies; reading {len(picked)} (cap {rc['max_fetches']})",
              platform=platform, threads=[t.id for t in picked],
              left_out=[t.id for t in busy[rc["max_fetches"]:]])
    for t in picked:
        sleep(cfg.engine["min_interval_seconds"])
        root = t.id.split(":", 1)[1]
        if platform == "reddit":
            path, params = REDDIT_COMMENTS, {"post_url": t.url}
        else:
            path, params = X_REPLIES, {"pid": root, "count": 40}
        payload = _api_get(http, log, platform, host, key, user_agent, path, params, stats,
                           replies=True)
        if payload is None:
            continue
        try:
            got = reddit_replies(payload) if platform == "reddit" else x_replies(payload, root)
        except ValueError as exc:
            stats.http_errors += 1
            log.event("replies", f"{t.id}: could not read the replies: {exc}", thread=t.id)
            continue
        t.replies = got
        stats.reply_threads += 1
        log.event("replies", f"{t.id}: {len(got)} replies read (platform reports "
                  f"{t.comments})", thread=t.id, count=len(got))


# ------------------------------------------------------------------------ sort

def sort_tool(cfg: Config) -> dict[str, Any]:
    keys = [p.key for p in cfg.problems] + ["none"]
    return {
        "name": "sort_thread",
        "description": "Sort one thread for the person who reads it.",
        "parameters": {
            "type": "object",
            "properties": {
                "problem": {"type": "string", "enum": keys},
                "author_has_problem": {"type": "string", "enum": list(YES_NO)},
                "thread_kind": {"type": "string", "enum": list(KINDS)},
                "who": {"type": "string", "enum": list(WHO)},
                "kite_pulse_fit": {"type": "string", "enum": list(FIT)},
                "best_reply": {"type": "string"},
                "reason": {"type": "string"},
            },
            "required": ["problem", "author_has_problem", "thread_kind", "who",
                         "kite_pulse_fit", "best_reply", "reason"],
            "additionalProperties": False,
        },
    }


def system_prompt(cfg: Config) -> str:
    lines = [PROMPT_FILE.read_text(encoding="utf-8").strip(), "",
             f"THE {len(cfg.problems)} TOPICS (each with an example of a thread worth "
             "reading first; real threads are worded differently):"]
    for p in cfg.problems:
        lines += [f"- {p.key} (#{p.number}): {p.title}. {p.description}",
                  f"  Example worth reading: {p.example}"]
    return "\n".join(lines)


def shown_replies(cfg: Config, t: Thread) -> list[str]:
    """The replies the model is shown: the first `max_shown`, each cut to
    `max_chars_each`, whitespace folded. The best_reply check runs against
    exactly this text, so a quote from a part the model never saw fails."""
    rc = cfg.engine["replies"]
    return [" ".join(r.split())[: rc["max_chars_each"]] for r in (t.replies or [])][
        : rc["max_shown"]]


def user_message(cfg: Config, t: Thread) -> str:
    body = f"Title: {t.title}\n\n{t.text}" if t.title else t.text
    body = body[: cfg.engine["model"]["max_input_chars"]]
    if t.replies is None:
        replies = "Replies: not read."
    elif not t.replies:
        replies = "Replies: read, none came back."
    else:
        shown = shown_replies(cfg, t)
        replies = (f"Replies: {len(shown)} shown of {len(t.replies)} read.\n<<<REPLIES\n"
                   + "\n".join(f"[{i}] {r}" for i, r in enumerate(shown, 1)) + "\nREPLIES>>>")
    return (f"Platform: {t.platform}, posted in {t.place}. The platform reports "
            f"{t.comments if t.comments is not None else 'an unknown number of'} replies.\n"
            f"Keyword check matched: "
            f"{'; '.join(f'{k} ({ph})' for k, ph in t.matched) or 'nothing'}\n\n"
            f"<<<THREAD\n{body}\nTHREAD>>>\n\n{replies}")


def check_answer(cfg: Config, args: dict[str, Any] | None,
                 replies: list[str] | None = None) -> list[str]:
    """Every field checked in code. A failing answer is stored as invalid, never
    corrected, and the thread stays in the review file. `replies` is exactly
    what the model was shown (shown_replies)."""
    if not isinstance(args, dict):
        return ["no tool call arguments"]
    best = args.get("best_reply")
    if not isinstance(best, str):
        best_problem = "best_reply is missing"
    elif best.strip() and not replies:
        best_problem = "best_reply given but no replies were shown"
    elif best.strip() and not any(" ".join(best.split()) in r for r in replies):
        best_problem = "best_reply is not an exact part of any reply shown"
    elif len(best.split()) > BEST_REPLY_MAX_WORDS:
        best_problem = f"best_reply is {len(best.split())} words, over {BEST_REPLY_MAX_WORDS}"
    else:
        best_problem = None
    problems = []
    allowed = {"problem": [p.key for p in cfg.problems] + ["none"],
               "author_has_problem": YES_NO, "thread_kind": KINDS, "who": WHO,
               "kite_pulse_fit": FIT}
    for k, values in allowed.items():
        if args.get(k) not in values:
            problems.append(f"{k}={args.get(k)!r} is not one of {list(values)}")
    reason = args.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        problems.append("reason is empty")
    elif len(reason.split()) > REASON_MAX_WORDS:
        problems.append(f"reason is {len(reason.split())} words, over {REASON_MAX_WORDS}")
    if not problems and args["kite_pulse_fit"] != "low":
        if args["problem"] == "none":
            problems.append("fit is not low but problem is none")
        if args["thread_kind"] in LOW_ONLY_KINDS:
            problems.append(f"fit is not low but kind is {args['thread_kind']}")
        # The prompt's bar for high, the same for every topic (2026-11-24).
        if args["kite_pulse_fit"] == "high" and args["author_has_problem"] != "yes":
            problems.append(f"fit is high but author_has_problem is "
                            f"{args['author_has_problem']}")
    if best_problem:
        problems.append(best_problem)
    return problems


def call_model(cfg: Config, api_key: str, user_agent: str, system: str, user: str,
               http: Any, tool: dict[str, Any] | None = None) -> dict[str, Any]:
    """One forced tool call. `tool` defaults to `sort_tool`; x_flow passes its
    own rating tools."""
    m = cfg.engine["model"]
    tool = tool or sort_tool(cfg)
    resp = http.post(f"{os.environ.get('OPENROUTER_BASE_URL') or OPENROUTER_URL}/chat/completions",
                     json={"model": m["name"],
                           "messages": [{"role": "system", "content": system},
                                        {"role": "user", "content": user}],
                           "tools": [{"type": "function", "function": tool}],
                           "tool_choice": {"type": "function", "function": {"name": tool["name"]}},
                           "temperature": 0, "max_tokens": m["max_output_tokens"],
                           "reasoning": {"enabled": bool(m["reasoning"])},
                           "usage": {"include": True}},
                     headers={"Authorization": f"Bearer {api_key}", "User-Agent": user_agent},
                     timeout=60)
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:300]}")
    body = resp.json()
    if body.get("error"):
        raise RuntimeError(f"provider error: {str(body['error'])[:300]}")
    usage = body.get("usage") or {}
    cost = usage.get("cost")
    choice = (body.get("choices") or [{}])[0]
    calls = [c for c in (choice.get("message") or {}).get("tool_calls") or []
             if (c.get("function") or {}).get("name") == tool["name"]]
    args = None
    if calls:
        raw = calls[0]["function"].get("arguments")
        try:
            args = json.loads(raw) if isinstance(raw, str) else raw
        except json.JSONDecodeError:
            args = None
    return {"arguments": args, "served_by": body.get("model"),
            "input_tokens": usage.get("prompt_tokens"),
            "output_tokens": usage.get("completion_tokens"),
            "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get(
                "reasoning_tokens"),
            "usd": (str(Decimal(str(cost))) if isinstance(cost, (int, float)) else None),
            "finish_reason": choice.get("finish_reason")}


def sort_threads(cfg: Config, threads: list[Thread], log: RunLog, http: Any) -> dict[str, Any]:
    budget = Decimal(str(cfg.engine["model"]["run_budget_usd"]))
    spent = Decimal("0")
    api_key = (os.environ.get("OPENROUTER_API_KEY") or "").strip()
    ua = (os.environ.get("USER_AGENT") or "").strip()
    summary = {"model": cfg.engine["model"]["name"], "calls": 0, "valid": 0, "invalid": 0,
               "failed": 0, "not_sorted": 0, "usd": "0", "stopped_because": None}
    if not api_key or not ua:
        summary["stopped_because"] = "OPENROUTER_API_KEY or USER_AGENT not set; no call made"
    system = system_prompt(cfg)
    log.event("sort", f"model {summary['model']}, budget ${budget}, {len(threads)} threads",
              system_prompt=system, tool=sort_tool(cfg))
    for t in threads:
        if summary["stopped_because"]:
            t.model = {"state": "not_sorted", "why": summary["stopped_because"]}
            summary["not_sorted"] += 1
            continue
        user = user_message(cfg, t)
        summary["calls"] += 1
        try:
            ans = call_model(cfg, api_key, ua, system, user, http)
        except Exception as exc:  # noqa: BLE001
            t.model = {"state": "failed", "why": str(exc)[:300]}
            summary["failed"] += 1
            log.event("sort", f"{t.id} FAILED: {exc}", thread=t.id, user_message=user)
            if str(exc).startswith(("HTTP 401", "HTTP 402", "HTTP 403")):
                # Out of credits or a bad key: every later call fails the same
                # way (2026-11-23: 100 of 100 got HTTP 402). Stop here.
                summary["stopped_because"] = f"OpenRouter refused: {str(exc)[:120]}"
            continue
        problems = check_answer(cfg, ans["arguments"], shown_replies(cfg, t))
        t.model = {"state": "invalid" if problems else "valid", "check_failures": problems, **ans}
        summary["invalid" if problems else "valid"] += 1
        if ans["usd"] is None:
            summary["stopped_because"] = "a call reported no cost (an unpriced call is not free)"
        else:
            spent += Decimal(ans["usd"])
            if spent >= budget:
                summary["stopped_because"] = f"spend ${spent} reached the budget ${budget}"
        a = ans["arguments"] or {}
        log.event("sort", f"{t.id}: {t.model['state']} problem={a.get('problem')} "
                  f"fit={a.get('kite_pulse_fit')} kind={a.get('thread_kind')} "
                  f"who={a.get('who')} tokens {ans['input_tokens']}/{ans['output_tokens']} "
                  f"${ans['usd']}" + (f" CHECK FAILED: {problems}" if problems else ""),
                  thread=t.id, user_message=user, answer=ans, check_failures=problems)
    summary["usd"] = str(spent)
    log.event("sort", f"done. {summary['calls']} calls, {summary['valid']} valid, "
              f"{summary['invalid']} invalid, {summary['failed']} failed, "
              f"{summary['not_sorted']} not sorted, ${spent}", summary=summary)
    return summary


# ---------------------------------------------------------------------- review

_FIT_RANK = {"high": 0, "medium": 1, "low": 2}


def review_group(t: Thread) -> int:
    """The order's groups, in words, top first:
    0 fit high, 1 fit medium, 2 fit low, 3 answer failed its checks or the
    call failed, 4 not sorted (budget or keys). Nothing is left out."""
    m = t.model or {}
    if m.get("state") == "valid":
        # X sets `fit` in code from its score; Reddit's comes from the model.
        return _FIT_RANK[m.get("fit") or m["arguments"]["kite_pulse_fit"]]
    return 3 if m.get("state") in ("invalid", "failed") else 4


def review_order(threads: list[Thread], long_post_chars: int) -> list[Thread]:
    """Within a group: team before individual, then posts up to
    `long_post_chars` before longer ones, then most replies, then newest.
    An unknown reply count sorts after every known one, not as zero."""
    def key(t: Thread) -> tuple[int, int, int, int, float]:
        who = ((t.model or {}).get("arguments") or {}).get("who")
        ts = datetime.fromisoformat(t.created).timestamp() if t.created else 0.0
        replies = -t.comments if t.comments is not None else 1
        long = 1 if len(f"{t.title}\n{t.text}".strip()) > long_post_chars else 0
        return (review_group(t), 0 if who == "team" else 1, long, replies, -ts)
    return sorted(threads, key=key)


GROUP_TITLES = {0: "Model says: good fit (high)", 1: "Model says: maybe (medium)",
                2: "Model says: weak fit (low)",
                3: "Model answer failed its checks, or the call failed",
                4: "Not sorted by the model"}


def review_entry(cfg: Config, n: int, t: Thread) -> dict[str, Any]:
    """One kept thread as the person reads it in review.json / model-picks.json."""
    m = t.model or {}
    a = m.get("arguments") or {}
    model: dict[str, Any] = {"state": m.get("state") or "not_sorted"}
    if a:
        model.update(problem=a.get("problem"), fit=m.get("fit") or a.get("kite_pulse_fit"),
                     kind=a.get("thread_kind"), who=a.get("who"),
                     author_has_problem=a.get("author_has_problem"), reason=a.get("reason"),
                     best_reply=a.get("best_reply") or None)
        # X flow only (x_flow.py): the score the fit came from (step 1's, or
        # step 2's when comments were read), the need and Kite Pulse's angle
        # (step 1), the quote, and step 1's whole answer under `post_check`.
        for k in ("score", "need", "kite_pulse_angle", "who_has_it", "evidence",
                  "developer_problems", "needs_comments", "needs_more_replies",
                  "feature_area"):
            if k in a:
                model[k] = a[k]
    for k in ("stage", "post_check", "conversation_check", "high_quality", "unique", "note"):
        if k in m:
            model[k] = m[k]
    if m.get("check_failures"):
        model["check_failures"] = m["check_failures"]
    if m.get("why"):
        model["why"] = m["why"]
    return {
        "order": n,
        "group": GROUP_TITLES[review_group(t)],
        "platform": t.platform,
        "place": t.place,
        "title": t.title or " ".join(t.text.split())[:90],
        "url": t.url,
        "posted": t.created,
        # None = the platform gave no count / replies were not read; never 0.
        "replies_reported": t.comments,
        "replies_read": None if t.replies is None else len(t.replies),
        "keyword_matches": [{"topic": k, "number": cfg.problem(k).number, "phrase": ph}
                            for k, ph in t.matched],
        "counted_under": t.counted_under,
        "model": model,
        "snippet": " ".join(t.text.split())[:500],
    }


def _write_json(path: Path, body: dict[str, Any]) -> None:
    path.write_text(json.dumps(body, indent=2, ensure_ascii=False, default=str),
                    encoding="utf-8")


def write_review(cfg: Config, threads: list[Thread], out_dir: Path,
                 run_info: dict[str, Any]) -> None:
    """review.json: every kept thread, in review order. model-picks.json: only
    the threads the model rated high or medium (an answer that failed a check
    is included and carries its `check_failures`). review.csv: the same list
    as review.json, with empty person_verdict / person_note columns."""
    long_chars = cfg.engine["long_post_chars"]
    ordered = review_order(threads, long_chars)
    entries = [review_entry(cfg, n, t) for n, t in enumerate(ordered, 1)]
    _write_json(out_dir / "review.json", {
        **run_info,
        "how_ordered": (
            "By the model's answer to \"would the person want to read this thread first?\" "
            "(high, medium, low), then answers that failed a check, then threads not sorted. "
            "Within each: a team before one person, then posts up to "
            f"{long_chars} characters before longer ones, then most replies, then newest. "
            "The model only orders the list; every thread the keyword check kept is here."),
        "threads": entries,
    })
    picks = [e for e in entries if e["model"].get("fit") in ("high", "medium")]
    picks.sort(key=lambda e: (_FIT_RANK[e["model"]["fit"]], e["model"]["state"] != "valid",
                              -(e["replies_reported"] or 0)))
    _write_json(out_dir / "model-picks.json", {
        **run_info,
        "how_ordered": ("Only threads the model rated high or medium. High before medium; "
                        "within each, answers that passed every code check first, then most "
                        "replies. Every other kept thread is in review.json."),
        "picked": {"high": sum(e["model"]["fit"] == "high" for e in picks),
                   "medium": sum(e["model"]["fit"] == "medium" for e in picks),
                   "of_kept": len(entries)},
        "threads": picks,
    })
    with (out_dir / "review.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["order", "platform", "place", "title", "url", "posted", "keyword_problems",
                    "counted_under", "model_problem", "model_fit", "model_kind", "model_who",
                    "model_author_has_problem", "model_reason", "model_best_reply",
                    "replies_reported", "replies_read", "model_state",
                    "person_verdict", "person_note"])
        for n, t in enumerate(ordered, 1):
            m = t.model or {}
            a = m.get("arguments") or {}
            w.writerow([n, t.platform, t.place, t.title or " ".join(t.text.split())[:90], t.url,
                        t.created, ";".join(sorted({k for k, _ in t.matched})),
                        t.counted_under or "", a.get("problem"),
                        m.get("fit") or a.get("kite_pulse_fit"),
                        a.get("thread_kind"),
                        a.get("who"), a.get("author_has_problem"), a.get("reason"),
                        a.get("best_reply"), t.comments,
                        "" if t.replies is None else len(t.replies), m.get("state"), "", ""])


def write_threads(threads: list[Thread], out_dir: Path) -> None:
    with (out_dir / "threads.jsonl").open("w", encoding="utf-8") as fh:
        for t in threads:
            fh.write(json.dumps(asdict(t), ensure_ascii=False, default=str) + "\n")
