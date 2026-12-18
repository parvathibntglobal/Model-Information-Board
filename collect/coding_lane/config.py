"""Load contract/coding_lane.yaml. Every key is required and an unknown key is
refused (rule 12): a missing setting must fail here, never fall back to a value
that looks right."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

CONTRACT = Path(__file__).resolve().parents[2] / "contract" / "coding_lane.yaml"

_TOP = {
    "version",
    "status",
    "proposed_on",
    "proposed_by",
    "pipeline_version",
    "ambiguous_window",
    "beside_ai",
    "platforms",
    "topics",
    "signals",
    "run",
    "order",
}
#: The groups a stored post can be listed in (collect/coding_lane/view.py), and the
#: orders within a group the view implements. The contract must list every group once.
ORDER_GROUPS = ("names_a_file", "general_term_with_platform")
_WITHIN_GROUP = {"newest_first"}
#: The platforms the fetch knows, and each one's required settings.
FETCH_PLATFORMS = ("reddit", "x", "hackernews", "devto", "github", "bluesky", "arxiv",
                   "feeds", "forum")
_RUN = {"window_days", "delete_unseen_after_days", "body_max_chars", "max_requests",
        *FETCH_PLATFORMS}
_RUN_PLATFORM = {
    "reddit": {"sort", "pages", "search", "subreddits"},
    "x": {"pages", "search", "suffix"},
    "hackernews": {"per_page", "search"},
    "devto": {"search", "max_fetch_per_query"},
    "github": {"max_requests_per_query", "search", "discussions"},
    "bluesky": {"search"},
    # arXiv carries its OWN window (papers are few); `window_of` reads it.
    "arxiv": {"window_days", "pages", "search"},
    "feeds": {"ids"},
    "forum": {"id", "pages", "max_fetch"},
}


def window_of(run: dict, platform: str) -> int:
    """The window in days for a platform: its own when the contract requires one,
    else the run's. Never a number from code (rule 12)."""
    if "window_days" in _RUN_PLATFORM[platform]:
        return int(run[platform]["window_days"])
    return int(run["window_days"])
_REDDIT_SORTS = {"NEW", "RELEVANCE", "TOP"}
_PLATFORM = {"name", "group", "terms"}
_PLATFORM_OPTIONAL = {"ambiguous"}
_GROUPS = {"kite_pulse", "other"}
_TOPIC = {"name", "strong_heading", "strong", "with_platform", "beside_ai", "search"}
#: `beside_ai:` at the top - what "beside an AI word" means (collect/coding_lane/rules.py).
_BESIDE_AI = {"window", "words"}
#: The platforms a topic may give its OWN searches for. Feeds and the forum are
#: listings, not searches: they are read once, by a topic whose `search` is `run`.
TOPIC_SEARCH_PLATFORMS = ("reddit", "x", "hackernews", "devto", "github", "bluesky", "arxiv")
#: `search: run` - the topic uses the queries written under `run:`.
SEARCH_FROM_RUN = "run"
_SIGNALS = {
    "stored_length_unknown",
    "words_floor",
    "words_long",
    "indented_code_lines",
    "inline_code_spans",
    "specifics_min",
    "structure_min",
    "emoji_heavy",
    "ai_tells_min",
    "ai_tells",
    "first_hand",
    "listicle",
    "engagement_bait",
    "promo",
    "question_open",
}
_PATTERN_LISTS = ("ai_tells", "engagement_bait", "promo")
_PATTERNS = ("first_hand", "listicle", "question_open")


class ContractError(ValueError):
    """The contract file is missing a key, has an unknown one, or a bad value."""


@dataclass(frozen=True)
class BesideAI:
    """What "beside an AI word" means: one of `words` within `window` words of the
    term, before or after it, the term's own words not counted."""

    window: int
    words: tuple[str, ...]


@dataclass(frozen=True)
class Platform:
    key: str
    name: str
    group: str
    terms: tuple[str, ...]
    #: ordinary-word name -> the context words that make it this platform
    ambiguous: dict[str, tuple[str, ...]]


@dataclass(frozen=True)
class Topic:
    key: str
    name: str
    strong: tuple[str, ...]
    with_platform: tuple[str, ...]
    #: the `with_platform` terms that ALSO file a post with an AI word beside them
    #: (the top-level `beside_ai:` says which words, how near); may be empty
    beside_ai: tuple[str, ...]
    #: the listing's heading for posts a `strong` term filed (collect/coding_lane/view.py)
    strong_heading: str
    #: None: the queries under `run:` (`search: run`); else platform -> the topic's
    #: own queries, and the topic runs on those platforms only. No default: only
    #: `load` builds a Topic, from a contract that must say which (rule 12).
    search: dict[str, tuple[str, ...]] | None

    def platforms(self) -> tuple[str, ...]:
        """The platforms this topic fetches: every fetch platform for `search: run`,
        else the ones its own searches name, in the contract's platform order."""
        if self.search is None:
            return FETCH_PLATFORMS
        return tuple(p for p in FETCH_PLATFORMS if p in self.search)


@dataclass(frozen=True)
class Config:
    pipeline_version: str
    ambiguous_window: int
    beside_ai: BesideAI
    platforms: dict[str, Platform]
    topics: dict[str, Topic]
    signals: dict
    #: contract `run:` - the fetch's settings, checked by `_run`.
    run: dict
    #: contract `order:` - how stored posts are listed, checked by `_order`.
    order: dict


def _keys(where: str, got: dict, required: set, optional: set = frozenset()) -> None:
    missing = required - set(got)
    unknown = set(got) - required - set(optional)
    if missing:
        raise ContractError(f"{where}: missing {sorted(missing)}")
    if unknown:
        raise ContractError(f"{where}: unknown {sorted(unknown)}")


def _words(where: str, values) -> tuple[str, ...]:
    if (
        not isinstance(values, list)
        or not values
        or not all(isinstance(v, str) and v.strip() for v in values)
    ):
        raise ContractError(f"{where}: must be a non-empty list of strings")
    return tuple(v.strip() for v in values)


def load(path: Path = CONTRACT) -> Config:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    _keys("coding_lane", raw, _TOP)

    platforms = {}
    for key, p in raw["platforms"].items():
        _keys(f"platforms.{key}", p, _PLATFORM, _PLATFORM_OPTIONAL)
        if p["group"] not in _GROUPS:
            raise ContractError(f"platforms.{key}.group: {p['group']!r} not in {sorted(_GROUPS)}")
        amb = {
            w: _words(f"platforms.{key}.ambiguous.{w}", ctx)
            for w, ctx in (p.get("ambiguous") or {}).items()
        }
        platforms[key] = Platform(
            key, p["name"], p["group"], _words(f"platforms.{key}.terms", p["terms"]), amb
        )

    topics = {}
    for key, t in raw["topics"].items():
        _keys(f"topics.{key}", t, _TOPIC)
        heading = t["strong_heading"]
        if not isinstance(heading, str) or not heading.strip():
            raise ContractError(f"topics.{key}.strong_heading: must be a non-empty string")
        with_platform = _words(f"topics.{key}.with_platform", t["with_platform"])
        topics[key] = Topic(
            key,
            t["name"],
            _words(f"topics.{key}.strong", t["strong"]),
            with_platform,
            _beside_terms(key, t["beside_ai"], with_platform),
            heading.strip(),
            _search(key, t["search"]),
        )

    sig = raw["signals"]
    _keys("signals", sig, _SIGNALS)
    for name in _PATTERN_LISTS:
        for pat in _words(f"signals.{name}", sig[name]):
            _compiles(f"signals.{name}", pat)
    for name in _PATTERNS:
        _compiles(f"signals.{name}", sig[name])
    for name in (
        "words_floor",
        "words_long",
        "indented_code_lines",
        "inline_code_spans",
        "specifics_min",
        "structure_min",
        "emoji_heavy",
        "ai_tells_min",
    ):
        if not isinstance(sig[name], int) or isinstance(sig[name], bool) or sig[name] < 1:
            raise ContractError(f"signals.{name}: must be a positive whole number")
    if not isinstance(raw["ambiguous_window"], int) or raw["ambiguous_window"] < 1:
        raise ContractError("ambiguous_window: must be a positive whole number")

    beside = raw["beside_ai"]
    if not isinstance(beside, dict):
        raise ContractError("beside_ai: must be a mapping with window and words")
    _keys("beside_ai", beside, _BESIDE_AI)
    beside_ai = BesideAI(_positive("beside_ai.window", beside["window"]),
                         _words("beside_ai.words", beside["words"]))

    return Config(
        raw["pipeline_version"], raw["ambiguous_window"], beside_ai, platforms, topics,
        sig, _run(raw["run"]), _order(raw["order"]),
    )


def _beside_terms(key: str, terms, with_platform: tuple[str, ...]) -> tuple[str, ...]:
    """A topic's `beside_ai` list: required, may be empty, and every term in it must
    be one of the topic's `with_platform` terms, so a post it files carries that
    term in `general_terms` like any general-word filing."""
    where = f"topics.{key}.beside_ai"
    if not isinstance(terms, list) or not all(isinstance(v, str) and v.strip() for v in terms):
        raise ContractError(f"{where}: must be a list of strings (empty for none)")
    out = tuple(v.strip() for v in terms)
    stray = [v for v in out if v not in with_platform]
    if stray:
        raise ContractError(f"{where}: {stray} not in topics.{key}.with_platform")
    return out


def _search(key: str, search) -> dict[str, tuple[str, ...]] | None:
    """A topic's `search`: the word `run`, or platform -> a non-empty list of queries.
    Anything else is refused, so a topic can never quietly run another topic's
    queries (rule 12)."""
    if search == SEARCH_FROM_RUN:
        return None
    if not isinstance(search, dict) or not search:
        raise ContractError(f"topics.{key}.search: must be `{SEARCH_FROM_RUN}` or a mapping "
                            f"of platform to queries, for any of {TOPIC_SEARCH_PLATFORMS}")
    unknown = set(search) - set(TOPIC_SEARCH_PLATFORMS)
    if unknown:
        raise ContractError(f"topics.{key}.search: {sorted(unknown)} take no searches of a "
                            f"topic's own; the platforms that do are {TOPIC_SEARCH_PLATFORMS}")
    return {p: _words(f"topics.{key}.search.{p}", qs) for p, qs in search.items()}


def _order(order: dict) -> dict:
    _keys("order", order, {"groups", "listed_last", "within_group"})
    last = order["listed_last"]
    if (not isinstance(last, list) or not set(last) <= set(FETCH_PLATFORMS)
            or len(set(last)) != len(last)):
        raise ContractError(f"order.listed_last: {last!r} must list fetch platforms "
                            f"({FETCH_PLATFORMS}) once each, in order; [] for none")
    groups = order["groups"]
    if not isinstance(groups, list) or sorted(groups) != sorted(ORDER_GROUPS):
        raise ContractError(f"order.groups: {groups!r} must list each of {ORDER_GROUPS} once")
    if order["within_group"] not in _WITHIN_GROUP:
        raise ContractError(
            f"order.within_group: {order['within_group']!r} not in {sorted(_WITHIN_GROUP)}"
        )
    return order


def _positive(where: str, value) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ContractError(f"{where}: must be a positive whole number")
    return value


def _run(run: dict) -> dict:
    _keys("run", run, _RUN)
    _positive("run.window_days", run["window_days"])
    _positive("run.delete_unseen_after_days", run["delete_unseen_after_days"])
    _positive("run.body_max_chars", run["body_max_chars"])
    _keys("run.max_requests", run["max_requests"], set(FETCH_PLATFORMS))
    for p in FETCH_PLATFORMS:
        _positive(f"run.max_requests.{p}", run["max_requests"][p])
        _keys(f"run.{p}", run[p], _RUN_PLATFORM[p])
        if "search" in _RUN_PLATFORM[p]:
            _words(f"run.{p}.search", run[p]["search"])
    if run["reddit"]["sort"] not in _REDDIT_SORTS:
        sort = run["reddit"]["sort"]
        raise ContractError(f"run.reddit.sort: {sort!r} not in {sorted(_REDDIT_SORTS)}")
    _positive("run.reddit.pages", run["reddit"]["pages"])
    _words("run.reddit.subreddits", run["reddit"]["subreddits"])
    _positive("run.x.pages", run["x"]["pages"])
    if not isinstance(run["x"]["suffix"], str):
        raise ContractError("run.x.suffix: must be a string (empty for none)")
    _positive("run.hackernews.per_page", run["hackernews"]["per_page"])
    _positive("run.devto.max_fetch_per_query", run["devto"]["max_fetch_per_query"])
    _words("run.github.discussions", run["github"]["discussions"])
    _positive("run.github.max_requests_per_query", run["github"]["max_requests_per_query"])
    _positive("run.arxiv.window_days", run["arxiv"]["window_days"])
    _positive("run.arxiv.pages", run["arxiv"]["pages"])
    ids = run["feeds"]["ids"]
    if ids != "all":
        _words("run.feeds.ids", ids)
    if not str(run["forum"]["id"]).startswith("forum:"):
        raise ContractError(f"run.forum.id: {run['forum']['id']!r} is not a forum: source id")
    _positive("run.forum.pages", run["forum"]["pages"])
    _positive("run.forum.max_fetch", run["forum"]["max_fetch"])
    return run


def _compiles(where: str, pattern: str) -> None:
    try:
        re.compile(pattern)
    except re.error as e:
        raise ContractError(f"{where}: {pattern!r} does not compile: {e}") from e
