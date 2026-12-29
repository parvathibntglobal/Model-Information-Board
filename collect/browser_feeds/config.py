"""Load `contract/browser_feeds.yaml` and check all of it before anything runs.

A bad file stops at setup with every problem listed. A missing key is an
error, never a default in code (rule 12).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from collect.config import CONTRACT_DIR

CONFIG_PATH = CONTRACT_DIR / "browser_feeds.yaml"

#: Platforms with a parser in parse.py. Enabling any other is refused.
PARSED_PLATFORMS = frozenset({"x", "reddit", "dailydev", "substack", "github"})
ON_DISALLOW = frozenset({"record", "stop"})


class ConfigError(ValueError):
    """The file failed a check. `problems` lists every one, not just the first."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("; ".join(problems))


@dataclass(frozen=True)
class Span:
    min: float
    max: float


@dataclass(frozen=True)
class QuietHours:
    start: int
    end: int

    def contains(self, hour: int) -> bool:
        """True when `hour` (0-23, machine-local) is inside the quiet window.

        The window may wrap midnight (23 -> 6). start == end is refused at load,
        because it reads equally as "never quiet" and "always quiet".
        """
        if self.start < self.end:
            return self.start <= hour < self.end
        return hour >= self.start or hour < self.end


@dataclass(frozen=True)
class Platform:
    key: str
    enabled: bool
    account_label: str
    seed_list: str
    maker_list: str
    feed_url: str
    login_url: str
    robots_url: str
    sessions_per_day: int
    min_gap_minutes: int
    quiet_hours: QuietHours
    posts_per_session: int
    max_scrolls: int
    pause_seconds: Span
    scroll_pixels: Span
    challenge_urls: tuple[str, ...]
    challenge_texts: tuple[str, ...]
    expand: Expand
    pictures: Pictures
    # Named feeds of the same account (platforms.<p>.feeds); none listed = one
    # feed, "home", at feed_url. Every feed shares the account's guard.
    feeds: dict = field(default_factory=dict)
    # No parser yet: `run` is refused and `capture` saves the signed-in page for
    # one to be written from (session.capture). Required in the contract.
    capture_only: bool = False


@dataclass(frozen=True)
class FeedSpec:
    """One feed an account's sessions can read (platforms.<p>.feeds.<name>)."""

    name: str
    url: str  # where the page is opened
    tab: str | None = None  # X: the timeline tab clicked and checked before reading
    from_seed: str | None = None  # Reddit: a URL with {communities} from the seed list
    #: How long a session waits for `tab` to be visible before it stops (X, 2026-12-16):
    #: required with `tab`, no default in code. See session._select_tab.
    tab_wait_seconds: float | None = None


#: Platforms whose page has timeline tabs this branch has clicked on a live page.
TAB_PLATFORMS = frozenset({"x"})
#: Platforms whose seed list can build a combined community page.
SEED_FEED_PLATFORMS = frozenset({"reddit"})


@dataclass(frozen=True)
class Pictures:
    """Reading the text in a post's first picture (platforms.<p>.pictures)."""

    enabled: bool
    max_per_session: int
    max_bytes: int
    timeout_seconds: int
    min_confidence: int


#: Platforms whose parser keeps picture links (parse._x_media's photo_links).
PICTURE_PLATFORMS = frozenset({"x"})


@dataclass(frozen=True)
class Jev:
    """TypeSafe Jev's three shadow questions about each organic post (`jev:`, jev.py)."""

    enabled: bool
    model: str
    endpoint: str
    key_env: str
    env_file: str
    timeout_seconds: int
    max_per_session: int
    max_cost_usd_per_session: float
    questions: dict
    category_questions: dict  # asked in a second call; {} = not asked


#: The question types Jev answers (TypeSafe: choice, noul, score); the shadow step
#: reads choice and noul only.
JEV_TYPES = ("choice", "noul")


@dataclass(frozen=True)
class Virality:
    """Velocity tiers, the team's X rule (`virality:`, virality.py)."""

    min_age_hours: float
    breakout: float
    viral: float
    trending: float
    top_performer_percentile: int
    weights: dict  # platform -> {engagement count -> weight}


@dataclass(frozen=True)
class Junk:
    """The team's skip rules as shadow flags (`junk:`, junk.py)."""

    min_words: int
    patterns: dict  # flag name -> regex, searched in the title and the body
    negative_terms: tuple[str, ...]


@dataclass(frozen=True)
class Trust:
    """The team's channel trust rule, per account (`trust:`, trust.py)."""

    promote_above: float
    demote_below: float
    min_evaluated: int
    jev_useful_at: float
    #: An account NOT followed with at least this many SELECTED posts is marked
    #: worth a look, below `min_evaluated` (trust.py `worth_a_look`).
    suggest_at_selected: int


@dataclass(frozen=True)
class SearchPlatform:
    """One platform's keyword search for new accounts (account_search.py)."""

    source: str  # its contract/sources.yaml row: the adapter's terms gate asks it
    pages: int
    max_calls_per_run: int
    waits_for: tuple[str, ...]  # nightly_guard.yaml workflows a search never runs beside


@dataclass(frozen=True)
class AccountSearch:
    #: False refuses every keyword search (`search-accounts`, and after a run);
    #: what earlier searches found stays listed until `keep_days` passes.
    enabled: bool
    after_each_run: bool
    keep_days: int
    platforms: dict  # platform key -> SearchPlatform


#: The nightly workflows `waits_for` may name (#761 review, point 2).
NIGHTLY_GUARD_PATH = CONTRACT_DIR / "nightly_guard.yaml"


def nightly_workflows() -> set[str]:
    raw = yaml.safe_load(NIGHTLY_GUARD_PATH.read_text(encoding="utf-8"))
    return set((raw or {}).get("workflows") or {})


#: The platforms account_search.py can search: one API adapter each. A platform
#: listed in the contract beyond these is refused, not ignored.
SEARCHABLE = ("x", "reddit", "github")


@dataclass(frozen=True)
class Relevance:
    """The Industry AI tiers, a RECORDED FIELD since 2026-12-14 (tiers.py): they
    decide nothing; condition 8 counts Tier 1 + 2 (Parvathi, #746 review)."""

    priority_types: tuple[str, ...]
    maker_handle_min_chars: int
    maker_handle_max_words: int
    maker_general_words: tuple[str, ...]


@dataclass(frozen=True)
class Selection:
    """The YouTube lane's selection, adopted whole (`selection:`, selection.py)."""

    chunk_size: int
    round1_select_at: float
    round3_overturn_min_ai: float
    round3_overturn_min_interest: float  # ours: the industry note's way past PORT FIX #7
    age_full_days: float
    age_min_factor: float
    retention_days: float
    news_min_importance: float
    duplicate_similarity: float
    answered_by: str
    exchange_dir: str
    lane_inputs_file: str
    lane_database_env: str
    engagement: dict  # platform -> {views|likes|comments: [count names]}
    engagement_tags: dict  # velocity tier -> the team's engagement tag
    trusted_accounts: dict  # platform -> frozenset of accounts (review.account_of's form)
    news_accounts: dict
    model_names_drop_leading: tuple  # words a model name is also matched without
    model_names_file: str  # "" = no names, on purpose; a missing file refuses


#: The team's engagement tags (src/scoring/virality.py), which selection may map to.
TEAM_ENGAGEMENT_TAGS = (
    "viral_trending",
    "trending",
    "rising",
    "moderate",
    "low_engagement",
    "declining",
)


#: virality.TIERS (velocity), here so the config can check the names without importing it.
VIRALITY_TIERS = ("breakout", "viral", "top_performer", "trending", "normal")


#: The counts each platform's parser gives (parse.Post.engagement).
ENGAGEMENT_COUNTS = {
    "x": ("replies", "reposts", "likes", "bookmarks", "views"),
    "reddit": ("score", "comments"),
    # Impressions are printed rounded ("68K") and kept as text, so never weighed.
    "dailydev": ("upvotes", "comments"),
    # A rounded count ("10K") is None here and kept as text beside it.
    "substack": ("likes", "comments", "restacks"),
    # Stars are a repository's lifetime count, not a reaction to the card.
    "github": ("stars", "comments"),
}


@dataclass(frozen=True)
class Expand:
    """Clicking "Show more" on a cut post whose preview Round 1 SELECTs
    (platforms.<p>.expand)."""

    enabled: bool
    max_per_session: int
    pause_seconds: Span


#: Platforms whose "Show more" has been read on a live page (parse.SHOW_MORE).
EXPANDABLE_PLATFORMS = frozenset({"x"})


@dataclass(frozen=True)
class Config:
    enabled: bool
    lock_wait_seconds: int
    #: Asked for internet before a session (online.py): any one answering is online.
    network_hosts: tuple[str, ...]
    network_wait_seconds: int
    identify_user_agent: bool
    locale: str
    timezone_id: str
    chrome_path: str
    tesseract_path: str
    robots_on_disallow: str
    halt_after_stops: int
    halt_window_days: int
    #: A challenge address listed here is a sign-in page and pauses; every other
    #: challenge, and a 403 or 429 from the feed, is the platform objecting and
    #: switches the platform off (guard.objection, #743 review condition 5).
    sign_in_url_contains: tuple[str, ...]
    #: Session ids whose objection the team agreed to lift, in a reviewed change.
    objections_cleared: tuple[str, ...]
    clear_text_after_days: int
    review: Review
    jev: Jev
    virality: Virality
    junk: Junk
    trust: Trust
    account_search: AccountSearch
    relevance: Relevance
    selection: Selection
    platforms: dict[str, Platform]


@dataclass(frozen=True)
class Sample:
    """An equal-chance draw of a session's organic posts for a person to judge (sample.py)."""

    size: int


@dataclass(frozen=True)
class Quota:
    """The posts To do asks a person to judge, per platform per ISO week: a fixed
    random `selected` of that week's SELECTED posts and `skipped` of its SKIPPED
    ones (sample.quota_members; anooj, 2026-12-15)."""

    selected: int
    skipped: int


QUOTA_KEYS = ("selected", "skipped")


def quota_of(q: Any, where: str = "review.quota.") -> tuple[Quota | None, list[str]]:
    """`review.quota`, checked: both counts required, whole numbers, at least 0,
    and not both 0 (a quota of nothing would empty To do and read as "nothing
    waits"). No default in code (rules 5 and 12). Shared by parse() and the
    board's To do (judge/lane_admin_copy.py), which reads the contract alone."""
    if not isinstance(q, dict):
        return None, [f"{where.rstrip('.')}: missing, or not a mapping"]
    problems = [f"{where}{k}: unknown key" for k in q if k not in QUOTA_KEYS]
    vals = {}
    for k in QUOTA_KEYS:
        v = q.get(k)
        if not isinstance(v, int) or isinstance(v, bool) or v < 0:
            problems.append(f"{where}{k}: must be a whole number, at least 0; got {v!r}")
        vals[k] = v
    if not problems and not any(vals.values()):
        problems.append(f"{where}: selected and skipped are both 0, so To do would ask nothing")
    return (None if problems else Quota(**vals)), problems


@dataclass(frozen=True)
class Review:
    bookmark_max: int  # SELECTED posts, highest importance first
    follow_min_selected_posts: int
    unfollow_min_posts: int
    unfollow_max_selected_posts: int
    sample: Sample
    quota: Quota


def load(path: Path | None = None) -> Config:
    raw = yaml.safe_load((path or CONFIG_PATH).read_text(encoding="utf-8"))
    return parse(raw)


def parse(raw: Any) -> Config:
    problems: list[str] = []
    if not isinstance(raw, dict):
        raise ConfigError(["the file is not a mapping"])

    def need(d: dict, key: str, kind: type | tuple[type, ...], where: str) -> Any:
        if key not in d:
            problems.append(f"{where}{key}: missing")
            return None
        v = d[key]
        # bool is an int in Python; never accept True where a number is meant.
        if kind in (int, float, (int, float)) and isinstance(v, bool):
            problems.append(f"{where}{key}: expected a number, got {v!r}")
            return None
        if not isinstance(v, kind):
            problems.append(f"{where}{key}: expected {getattr(kind, '__name__', kind)}, got {v!r}")
            return None
        return v

    def span(d: dict, key: str, where: str, *, positive: bool) -> Span | None:
        v = need(d, key, dict, where)
        if v is None:
            return None
        lo = need(v, "min", (int, float), f"{where}{key}.")
        hi = need(v, "max", (int, float), f"{where}{key}.")
        if lo is None or hi is None:
            return None
        if positive and lo <= 0:
            problems.append(f"{where}{key}.min: must be above 0, got {lo}")
        if hi < lo:
            problems.append(f"{where}{key}: max {hi} is below min {lo}")
        return Span(float(lo), float(hi))

    enabled = need(raw, "enabled", bool, "")
    lock_wait = need(raw, "lock_wait_seconds", int, "")
    network = need(raw, "network", dict, "")
    net_hosts = need(network, "hosts", list, "network.") if network is not None else None
    if net_hosts is not None and (
        not net_hosts
        or not all(isinstance(h, str) and h.strip() and "/" not in h for h in net_hosts)
    ):
        problems.append("network.hosts: must list one or more host names, no scheme or path")
    net_wait = need(network, "wait_seconds", int, "network.") if network is not None else None
    if net_wait is not None and net_wait < 0:
        problems.append(f"network.wait_seconds: must be 0 or more, got {net_wait}")
    ua =need(raw, "user_agent", dict, "")
    identify = need(ua, "identify", bool, "user_agent.") if ua is not None else None
    browser = need(raw, "browser", dict, "")
    locale = timezone_id = chrome_path = None
    if browser is not None:
        locale = need(browser, "locale", str, "browser.")
        timezone_id = need(browser, "timezone_id", str, "browser.")
        chrome_path = need(browser, "chrome_path", str, "browser.")
        for name, v in (
            ("browser.locale", locale),
            ("browser.timezone_id", timezone_id),
            ("browser.chrome_path", chrome_path),
        ):
            if v is not None and not v.strip():
                problems.append(f"{name}: must not be empty")
    robots = need(raw, "robots", dict, "")
    on_disallow = need(robots, "on_disallow", str, "robots.") if robots is not None else None
    if on_disallow is not None and on_disallow not in ON_DISALLOW:
        problems.append(
            f"robots.on_disallow: expected one of {sorted(ON_DISALLOW)}, got {on_disallow!r}"
        )
    stops = need(raw, "stops", dict, "")
    halt_after = need(stops, "halt_after_stops", int, "stops.") if stops is not None else None
    halt_window = need(stops, "halt_window_days", int, "stops.") if stops is not None else None
    for name, v in (
        ("stops.halt_after_stops", halt_after),
        ("stops.halt_window_days", halt_window),
    ):
        if v is not None and v < 1:
            problems.append(f"{name}: must be at least 1, got {v}")
    sign_in = need(stops, "sign_in_url_contains", list, "stops.") if stops is not None else None
    if sign_in is not None and not all(isinstance(x, str) and x.strip() for x in sign_in):
        problems.append("stops.sign_in_url_contains: must be a list of non-empty strings")
    cleared = need(stops, "objections_cleared", list, "stops.") if stops is not None else None
    if cleared is not None and not all(isinstance(x, str) and x.strip() for x in cleared):
        problems.append("stops.objections_cleared: must be a list of session ids")
    if lock_wait is not None and lock_wait < 0:
        problems.append(f"lock_wait_seconds: must be 0 or more, got {lock_wait}")
    if "importance" in raw:
        problems.append("importance: was removed (2026-12-11); selection: replaces it")
    relevance = _relevance(need(raw, "relevance", dict, ""), problems, need)
    ret = need(raw, "retention", dict, "")
    clear_after = need(ret, "clear_text_after_days", int, "retention.") if ret is not None else None
    if clear_after is not None and clear_after < 1:
        problems.append(f"retention.clear_text_after_days: must be at least 1, got {clear_after}")
    review = _review(need(raw, "review", dict, ""), problems, need)
    pics = need(raw, "pictures", dict, "")
    tesseract = need(pics, "tesseract_path", str, "pictures.") if pics is not None else None
    if tesseract is not None and not tesseract.strip():
        problems.append("pictures.tesseract_path: must not be empty")
    jev = _jev(need(raw, "jev", dict, ""), problems, need)
    virality = _virality(need(raw, "virality", dict, ""), problems, need)
    junk = _junk(need(raw, "junk", dict, ""), problems, need)
    trust = _trust(need(raw, "trust", dict, ""), problems, need)
    account_search = _account_search(need(raw, "account_search", dict, ""), problems, need)
    selection = _selection(need(raw, "selection", dict, ""), problems, need)
    for key in need(raw, "platforms", dict, "") or {}:
        if virality is not None and key in ENGAGEMENT_COUNTS and key not in virality.weights:
            problems.append(
                f"virality.weights.{key}: missing; its parser gives counts, so it needs weights"
            )

    platforms: dict[str, Platform] = {}
    plats = need(raw, "platforms", dict, "")
    for key, p in (plats or {}).items():
        w = f"platforms.{key}."
        if not isinstance(p, dict):
            problems.append(f"{w[:-1]}: not a mapping")
            continue
        n_before = len(problems)
        p_enabled = need(p, "enabled", bool, w)
        capture_only = need(p, "capture_only", bool, w)
        strs = {
            k: need(p, k, str, w)
            for k in (
                "account_label",
                "seed_list",
                "maker_list",
                "feed_url",
                "login_url",
                "robots_url",
            )
        }
        for k in ("feed_url", "login_url", "robots_url"):
            if strs[k] is not None and not strs[k].startswith("https://"):
                problems.append(f"{w}{k}: must be an https:// URL, got {strs[k]!r}")
        ints = {
            k: need(p, k, int, w)
            for k in ("sessions_per_day", "min_gap_minutes", "posts_per_session", "max_scrolls")
        }
        for k, v in ints.items():
            if v is not None and v < 1:
                problems.append(f"{w}{k}: must be at least 1, got {v}")
        qh = need(p, "quiet_hours", dict, w)
        quiet = None
        if qh is not None:
            s = need(qh, "start", int, f"{w}quiet_hours.")
            e = need(qh, "end", int, f"{w}quiet_hours.")
            if s is not None and e is not None:
                if not (0 <= s <= 23 and 0 <= e <= 23):
                    problems.append(f"{w}quiet_hours: hours must be 0-23, got {s}-{e}")
                elif s == e:
                    problems.append(
                        f"{w}quiet_hours: start == end ({s}) is ambiguous; remove the window by "
                        "stating it"
                    )
                else:
                    quiet = QuietHours(s, e)
        pause = span(p, "pause_seconds", w, positive=True)
        scroll = span(p, "scroll_pixels", w, positive=True)
        ch = need(p, "challenge", dict, w)
        urls = texts = None
        if ch is not None:
            urls = need(ch, "url_contains", list, f"{w}challenge.")
            texts = need(ch, "text_contains", list, f"{w}challenge.")
            for name, lst in (("url_contains", urls), ("text_contains", texts)):
                if lst is not None and (
                    not lst or not all(isinstance(x, str) and x.strip() for x in lst)
                ):
                    problems.append(
                        f"{w}challenge.{name}: must be a non-empty list of non-empty strings"
                    )
        ex = need(p, "expand", dict, w)
        expand = None
        if ex is not None:
            ex_on = need(ex, "enabled", bool, f"{w}expand.")
            ex_max = need(ex, "max_per_session", int, f"{w}expand.")
            ex_pause = span(ex, "pause_seconds", f"{w}expand.", positive=True)
            if "tiers" in ex:
                problems.append(f"{w}expand.tiers: removed; Round 1 decides what is expanded")
            if ex_max is not None and ex_max < 0:
                problems.append(f"{w}expand.max_per_session: must be 0 or more, got {ex_max}")
            if ex_on and key not in EXPANDABLE_PLATFORMS:
                problems.append(
                    f"{w}expand.enabled: 'Show more' is not read for {key!r} yet "
                    f"(have {sorted(EXPANDABLE_PLATFORMS)})"
                )
            if None not in (ex_on, ex_max, ex_pause):
                expand = Expand(ex_on, ex_max, ex_pause)
        pictures = _pictures(key, need(p, "pictures", dict, w), problems, need, w)
        feeds = _feeds(key, p.get("feeds"), strs["feed_url"], problems, w)
        if p_enabled and key not in PARSED_PLATFORMS and not capture_only:
            problems.append(
                f"{w}enabled: no parser exists for {key!r} (have {sorted(PARSED_PLATFORMS)}); "
                "set capture_only: true to save its signed-in page for one to be written from"
            )
        if len(problems) == n_before:
            platforms[key] = Platform(
                key=key,
                enabled=p_enabled,
                account_label=strs["account_label"].strip(),
                seed_list=strs["seed_list"].strip(),
                maker_list=strs["maker_list"].strip(),
                feed_url=strs["feed_url"],
                login_url=strs["login_url"],
                robots_url=strs["robots_url"],
                sessions_per_day=ints["sessions_per_day"],
                min_gap_minutes=ints["min_gap_minutes"],
                quiet_hours=quiet,
                posts_per_session=ints["posts_per_session"],
                max_scrolls=ints["max_scrolls"],
                pause_seconds=pause,
                scroll_pixels=scroll,
                challenge_urls=tuple(x.lower() for x in urls),
                challenge_texts=tuple(x.lower() for x in texts),
                expand=expand,
                pictures=pictures,
                feeds=feeds,
                capture_only=capture_only,
            )

    if problems:
        raise ConfigError(problems)
    return Config(
        enabled=enabled,
        lock_wait_seconds=lock_wait,
        network_hosts=tuple(h.strip() for h in net_hosts),
        network_wait_seconds=net_wait,
        identify_user_agent=identify,
        locale=locale.strip(),
        timezone_id=timezone_id.strip(),
        chrome_path=chrome_path.strip(),
        tesseract_path=tesseract.strip(),
        robots_on_disallow=on_disallow,
        halt_after_stops=halt_after,
        halt_window_days=halt_window,
        sign_in_url_contains=tuple(x.strip().lower() for x in sign_in),
        objections_cleared=tuple(x.strip() for x in cleared),
        clear_text_after_days=clear_after,
        review=review,
        jev=jev,
        virality=virality,
        junk=junk,
        trust=trust,
        account_search=account_search,
        relevance=relevance,
        selection=selection,
        platforms=platforms,
    )


def _relevance(rel: dict | None, problems: list[str], need) -> Relevance | None:
    if rel is None:
        return None
    w = "relevance."
    if "model_names_file" in rel:
        problems.append(f"{w}model_names_file: moved to selection.model_names_file (2026-12-11)")
    priority = need(rel, "priority_types", list, w)
    if priority is not None and (
        not priority or not all(isinstance(t, str) and t.strip() for t in priority)
    ):
        problems.append(f"{w}priority_types: must be a non-empty list of content types")
    mk = need(rel, "maker", dict, w)
    bounds = {}
    for key in ("handle_min_chars", "handle_max_words"):
        v = need(mk, key, int, f"{w}maker.") if mk is not None else None
        if v is not None and v < 1:
            problems.append(f"{w}maker.{key}: must be at least 1, got {v}")
        bounds[key] = v
    general = need(mk, "general_words", list, f"{w}maker.") if mk is not None else None
    if general is not None and (
        not general or not all(isinstance(x, str) and x.strip() for x in general)
    ):
        problems.append(f"{w}maker.general_words: must be a non-empty list of words")
    if priority is None or general is None or None in bounds.values():
        return None
    return Relevance(
        priority_types=tuple(t.strip() for t in priority),
        maker_handle_min_chars=bounds["handle_min_chars"],
        maker_handle_max_words=bounds["handle_max_words"],
        maker_general_words=tuple(x.strip().lower() for x in general),
    )


def _selection(s: dict | None, problems: list[str], need) -> Selection | None:
    if s is None:
        return None
    w = "selection."
    n = {k: need(s, k, int, w) for k in ("chunk_size",)}
    f = {
        k: need(s, k, (int, float), w)
        for k in (
            "round1_select_at",
            "round3_overturn_min_ai",
            "round3_overturn_min_interest",
            "age_full_days",
            "age_min_factor",
            "retention_days",
            "news_min_importance",
            "duplicate_similarity",
        )
    }
    drop = need(s, "model_names_drop_leading", list, w)
    if drop is not None and not all(isinstance(x, str) and x.strip() for x in drop):
        problems.append(f"{w}model_names_drop_leading: must list words")
        drop = None
    txt = {
        k: need(s, k, str, w)
        for k in ("answered_by", "exchange_dir", "lane_inputs_file", "lane_database_env")
    }
    # "" is a value here (no names, on purpose), so it is read apart from txt.
    names_file = need(s, "model_names_file", str, w)
    eng = need(s, "engagement", dict, w)
    tags = need(s, "engagement_tags", dict, w)
    lists = {k: need(s, k, dict, w) for k in ("trusted_accounts", "news_accounts")}
    if n["chunk_size"] is not None and n["chunk_size"] < 1:
        problems.append(f"{w}chunk_size: must be at least 1")
    for k in ("round1_select_at", "age_min_factor", "duplicate_similarity"):
        if f[k] is not None and not 0 < f[k] <= 1:
            problems.append(f"{w}{k}: must be above 0 and at most 1, got {f[k]!r}")
    if None not in (f["age_full_days"], f["retention_days"]) and not (
        0 <= f["age_full_days"] < f["retention_days"]
    ):
        problems.append(f"{w}age_full_days must be below retention_days")
    if tags is not None and (
        set(tags) != set(VIRALITY_TIERS) or not set(tags.values()) <= set(TEAM_ENGAGEMENT_TAGS)
    ):
        problems.append(
            f"{w}engagement_tags: must map each of {list(VIRALITY_TIERS)} "
            f"to one of {list(TEAM_ENGAGEMENT_TAGS)}"
        )
    if eng is not None:
        for p, m in eng.items():
            if (
                not isinstance(m, dict)
                or set(m) != {"views", "likes", "comments"}
                or not all(
                    isinstance(v, list) and all(isinstance(x, str) for x in v) for v in m.values()
                )
            ):
                problems.append(
                    f"{w}engagement.{p}: must list count names for views, likes and comments"
                )
            elif not {x for v in m.values() for x in v} <= set(ENGAGEMENT_COUNTS.get(p, ())):
                problems.append(f"{w}engagement.{p}: names a count the {p} parser does not give")
    for k, v in lists.items():
        if v is not None and not all(isinstance(x, list) for x in v.values()):
            problems.append(f"{w}{k}: each platform must list accounts")
    if None in (
        *n.values(),
        *f.values(),
        *txt.values(),
        eng,
        tags,
        *lists.values(),
        drop,
        names_file,
    ):
        return None
    return Selection(
        chunk_size=n["chunk_size"],
        **{k: float(v) for k, v in f.items()},
        **{k: v.strip() for k, v in txt.items()},
        engagement=eng,
        engagement_tags=dict(tags),
        trusted_accounts=_folded(lists["trusted_accounts"]),
        news_accounts=_folded(lists["news_accounts"]),
        model_names_drop_leading=tuple(x.strip().lower() for x in drop),
        model_names_file=names_file.strip(),
    )


def _folded(by_platform: dict) -> dict:
    return {p: frozenset(str(a).lower() for a in v) for p, v in by_platform.items()}


def _feeds(key: str, raw: Any, feed_url: str | None, problems: list[str], w: str) -> dict:
    """`platforms.<p>.feeds`: absent = the one feed, home, at feed_url."""
    if raw is None:
        return {"home": FeedSpec("home", feed_url or "")}
    if not isinstance(raw, dict) or not raw:
        problems.append(f"{w}feeds: must map a feed name to its settings")
        return {}
    out = {}
    for name, f in raw.items():
        fw = f"{w}feeds.{name}."
        f = f or {}
        if not isinstance(f, dict):
            problems.append(f"{fw[:-1]}: not a mapping")
            continue
        unknown = set(f) - {"url", "tab", "from_seed", "tab_wait_seconds"}
        if unknown:
            problems.append(f"{fw[:-1]}: unknown keys {sorted(unknown)}")
        if not re.fullmatch(r"[a-z_]+", str(name)):
            problems.append(f"{fw[:-1]}: a feed name is lower_case letters")
        url = f.get("url", feed_url)
        tab, seed = f.get("tab"), f.get("from_seed")
        if url is not None and not str(url).startswith("https://"):
            problems.append(f"{fw}url: must be an https:// URL, got {url!r}")
        if tab is not None and (not isinstance(tab, str) or not tab.strip()):
            problems.append(f"{fw}tab: must name the tab as the page shows it")
        if tab is not None and key not in TAB_PLATFORMS:
            problems.append(f"{fw}tab: tabs are not read for {key!r}")
        # THE WAIT FOR THE TAB IS SAID, NOT DEFAULTED (2026-12-16): X stopped a session
        # with "tab 'Following' not found" on a page whose tabs were there at load; the
        # lookup counted once, at once, after the reading pause. A named tab therefore
        # names how long to wait for it to be visible.
        wait = f.get("tab_wait_seconds")
        if tab is not None and (not _number(wait) or not 0 < wait <= 120):
            problems.append(f"{fw}tab_wait_seconds: a tab needs how long to wait for it, "
                            f"seconds above 0 and at most 120, got {wait!r}")
        if tab is None and wait is not None:
            problems.append(f"{fw}tab_wait_seconds: only with a tab")
        if seed is not None:
            if key not in SEED_FEED_PLATFORMS:
                problems.append(f"{fw}from_seed: a seed-built page is not read for {key!r}")
            if not isinstance(seed, str) or not seed.startswith("https://"):
                problems.append(f"{fw}from_seed: must be an https:// URL")
            elif "{communities}" not in seed:
                problems.append(f"{fw}from_seed: must hold {{communities}}")
        out[name] = FeedSpec(name, seed or url or "", tab, seed,
                             float(wait) if tab is not None and _number(wait) else None)
    return out


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _trust(t: dict | None, problems: list[str], need) -> Trust | None:
    if t is None:
        return None
    w = "trust."
    rates = {
        k: need(t, k, (int, float), w) for k in ("promote_above", "demote_below", "jev_useful_at")
    }
    n = need(t, "min_evaluated", int, w)
    for k, v in rates.items():
        if v is not None and (isinstance(v, bool) or not 0 < v < 1):
            problems.append(f"{w}{k}: must be between 0 and 1, got {v!r}")
    if None not in (rates["promote_above"], rates["demote_below"]) and not (
        rates["demote_below"] < rates["promote_above"]
    ):
        problems.append(f"{w}demote_below must be under promote_above")
    if n is not None and n < 1:
        problems.append(f"{w}min_evaluated: must be at least 1, got {n}")
    look = need(t, "suggest_at_selected", int, w)
    if look is not None and (isinstance(look, bool) or look < 1):
        problems.append(f"{w}suggest_at_selected: must be a whole number, at least 1, got {look!r}")
        look = None
    if None in rates.values() or n is None or look is None:
        return None
    return Trust(
        promote_above=float(rates["promote_above"]),
        demote_below=float(rates["demote_below"]),
        min_evaluated=n,
        jev_useful_at=float(rates["jev_useful_at"]),
        suggest_at_selected=look,
    )


def _account_search(a: dict | None, problems: list[str], need) -> AccountSearch | None:
    if a is None:
        return None
    w = "account_search."
    enabled = need(a, "enabled", bool, w)
    after = need(a, "after_each_run", bool, w)
    keep = need(a, "keep_days", int, w)
    if keep is not None and keep < 1:
        problems.append(f"{w}keep_days: must be at least 1, got {keep}")
    unknown = set(a) - {"enabled", "after_each_run", "keep_days", "platforms"}
    if unknown:
        problems.append(f"{w[:-1]}: unknown keys {sorted(unknown)}")
    nightly = nightly_workflows()
    plats: dict[str, SearchPlatform] = {}
    for key, p in (need(a, "platforms", dict, w) or {}).items():
        pw = f"{w}platforms.{key}."
        if key not in SEARCHABLE:
            problems.append(f"{pw[:-1]}: no search adapter; only {', '.join(SEARCHABLE)}")
            continue
        if not isinstance(p, dict):
            problems.append(f"{pw[:-1]}: not a mapping")
            continue
        n_before = len(problems)
        unknown = set(p) - {"source", "pages", "max_calls_per_run", "waits_for"}
        if unknown:
            problems.append(f"{pw[:-1]}: unknown keys {sorted(unknown)}")
        source = need(p, "source", str, pw)
        pages = need(p, "pages", int, pw)
        cap = need(p, "max_calls_per_run", int, pw)
        waits = need(p, "waits_for", list, pw)
        if source is not None and not source.strip():
            problems.append(f"{pw}source: must not be empty")
        if pages is not None and pages < 1:
            problems.append(f"{pw}pages: must be at least 1, got {pages}")
        if cap is not None and pages is not None and cap < pages:
            problems.append(f"{pw}max_calls_per_run: {cap} is below one keyword's {pages} pages")
        for name in waits or []:
            if name not in nightly:
                problems.append(f"{pw}waits_for: {name!r} is not a workflow in nightly_guard.yaml")
        if len(problems) == n_before and None not in (source, pages, cap, waits):
            plats[key] = SearchPlatform(source=source.strip(), pages=pages,
                                        max_calls_per_run=cap, waits_for=tuple(waits))
    if enabled is None or after is None or keep is None:
        return None
    return AccountSearch(enabled=enabled, after_each_run=after, keep_days=keep, platforms=plats)


#: Flag names junk.py sets itself; a pattern may not take one.
JUNK_OWN_FLAGS = ("short", "negative")


def _junk(j: dict | None, problems: list[str], need) -> Junk | None:
    if j is None:
        return None
    w = "junk."
    n = need(j, "min_words", int, w)
    pats = need(j, "patterns", dict, w)
    terms = need(j, "negative_terms", list, w)
    if n is not None and n < 1:
        problems.append(f"{w}min_words: must be at least 1, got {n}")
    for name, rx in (pats or {}).items():
        if name in JUNK_OWN_FLAGS or not re.fullmatch(r"[a-z_]+", str(name)):
            problems.append(f"{w}patterns.{name}: a lower_case name, not {list(JUNK_OWN_FLAGS)}")
        try:
            re.compile(rx)
        except (re.error, TypeError) as e:
            problems.append(f"{w}patterns.{name}: not a regex ({e})")
    if terms is not None:
        bad = [t for t in terms if not isinstance(t, str) or not t.strip()]
        if bad:
            problems.append(f"{w}negative_terms: every term must be non-empty words")
        folded = [t.strip().lower() for t in terms if isinstance(t, str)]
        dupes = sorted({t for t in folded if folded.count(t) > 1})
        if dupes:
            problems.append(f"{w}negative_terms: listed twice: {dupes}")
    if None in (n, pats, terms):
        return None
    return Junk(
        min_words=n,
        patterns=dict(pats),
        negative_terms=tuple(t.strip() for t in terms if isinstance(t, str)),
    )


def _virality(v: dict | None, problems: list[str], need) -> Virality | None:
    if v is None:
        return None
    w = "virality."
    nums = {
        k: need(v, k, (int, float), w) for k in ("min_age_hours", "breakout", "viral", "trending")
    }
    pct = need(v, "top_performer_percentile", int, w)
    weights = need(v, "weights", dict, w)
    for k, n in nums.items():
        if n is not None and (isinstance(n, bool) or n <= 0):
            problems.append(f"{w}{k}: must be above 0, got {n!r}")
    if None not in nums.values() and not (nums["breakout"] > nums["viral"] > nums["trending"]):
        problems.append(f"{w}breakout > viral > trending must hold")
    if pct is not None and not 1 <= pct <= 99:
        problems.append(f"{w}top_performer_percentile: must be 1..99, got {pct}")
    if weights is not None:
        for plat, ws in weights.items():
            known = ENGAGEMENT_COUNTS.get(plat)
            if known is None:
                problems.append(f"{w}weights.{plat}: no parser gives counts for it")
                continue
            if not isinstance(ws, dict) or not ws:
                problems.append(f"{w}weights.{plat}: must map a count to a weight")
                continue
            for k, x in ws.items():
                if k not in known:
                    problems.append(f"{w}weights.{plat}.{k}: expected one of {list(known)}")
                if isinstance(x, bool) or not isinstance(x, (int, float)) or x <= 0:
                    problems.append(f"{w}weights.{plat}.{k}: must be a number above 0")
    if None in nums.values() or pct is None or weights is None:
        return None
    return Virality(
        min_age_hours=float(nums["min_age_hours"]),
        breakout=float(nums["breakout"]),
        viral=float(nums["viral"]),
        trending=float(nums["trending"]),
        top_performer_percentile=pct,
        weights={p: {k: float(x) for k, x in ws.items()} for p, ws in weights.items()},
    )


def _jev(j: dict | None, problems: list[str], need) -> Jev | None:
    if j is None:
        return None
    w = "jev."
    on = need(j, "enabled", bool, w)
    strs = {k: need(j, k, str, w) for k in ("model", "endpoint", "key_env", "env_file")}
    for k, v in strs.items():
        if v is not None and not v.strip():
            problems.append(f"{w}{k}: must not be empty")
    if strs["endpoint"] and not strs["endpoint"].startswith("https://"):
        problems.append(f"{w}endpoint: must be an https:// URL, got {strs['endpoint']!r}")
    timeout = need(j, "timeout_seconds", int, w)
    cap = need(j, "max_per_session", int, w)
    budget = need(j, "max_cost_usd_per_session", (int, float), w)
    if timeout is not None and timeout < 1:
        problems.append(f"{w}timeout_seconds: must be at least 1, got {timeout}")
    if cap is not None and cap < 0:
        problems.append(f"{w}max_per_session: must be 0 or more, got {cap}")
    if budget is not None and budget <= 0:
        problems.append(f"{w}max_cost_usd_per_session: must be above 0, got {budget}")
    qs = need(j, "questions", dict, w)
    _jev_questions(qs, f"{w}questions", problems, need)
    # A second set, asked in its own call and stored apart (`jev_category` on a
    # post), so the frozen trial set and its pinned hash never change. Empty: off.
    cats = need(j, "category_questions", dict, w)
    if cats:
        _jev_questions(cats, f"{w}category_questions", problems, need)
        clash = sorted(set(cats) & set(qs or {}))
        if clash:
            problems.append(f"{w}category_questions: ids also in questions: {clash}")
    if on is None or None in strs.values() or None in (timeout, cap, budget, qs, cats):
        return None
    return Jev(
        enabled=on,
        model=strs["model"].strip(),
        endpoint=strs["endpoint"].strip(),
        key_env=strs["key_env"].strip(),
        env_file=strs["env_file"].strip(),
        timeout_seconds=timeout,
        max_per_session=cap,
        max_cost_usd_per_session=float(budget),
        questions=qs,
        category_questions=cats,
    )


def _jev_questions(qs: dict | None, w: str, problems: list[str], need) -> None:
    if qs is None:
        return
    if not qs:
        problems.append(f"{w}: must name at least one question")
    for qid, q in qs.items():
        qw = f"{w}.{qid}."
        if not isinstance(q, dict):
            problems.append(f"{qw[:-1]}: not a mapping")
            continue
        kind = need(q, "type", str, qw)
        need(q, "instructions", str, qw)
        crit = need(q, "criteria", dict, qw)
        if kind is not None and kind not in JEV_TYPES:
            problems.append(f"{qw}type: expected one of {list(JEV_TYPES)}, got {kind!r}")
        if crit is not None and (
            not crit or not all(isinstance(v, str) and v.strip() for v in crit.values())
        ):
            problems.append(f"{qw}criteria: must map each option to a non-empty description")
        if kind == "noul" and crit is not None and set(crit) != {"true", "false"}:
            problems.append(f"{qw}criteria: a noul question takes exactly 'true' and 'false'")


def _review(rv: dict | None, problems: list[str], need) -> Review | None:
    """The `review:` block; `need` is parse()'s strict key reader."""
    if rv is None:
        return None
    w = "review."
    ints = {}
    for key, floor in (
        ("bookmark_max", 0),
        ("follow_min_selected_posts", 1),
        ("unfollow_min_posts", 1),
        ("unfollow_max_selected_posts", 0),
    ):
        v = need(rv, key, int, w)
        if v is not None and v < floor:
            problems.append(f"{w}{key}: must be at least {floor}, got {v}")
        ints[key] = v
    for gone in (
        "bookmark_tiers",
        "not_interested_tiers",
        "follow_min_tier1_posts",
        "unfollow_max_relevant_posts",
    ):
        if gone in rv:
            problems.append(f"{w}{gone}: removed with the tiers (SELECTED / SKIPPED since 12-11)")
    sample = _sample(need(rv, "sample", dict, w), problems, need)
    quota, qp = quota_of(rv.get("quota"), f"{w}quota.")
    problems.extend(qp)
    if None in ints.values() or sample is None or quota is None:
        return None
    return Review(sample=sample, quota=quota, **ints)


def _pictures(key: str, pc: dict | None, problems: list[str], need, w: str) -> Pictures | None:
    if pc is None:
        return None
    w = f"{w}pictures."
    on = need(pc, "enabled", bool, w)
    ints = {
        k: need(pc, k, int, w)
        for k in ("max_per_session", "max_bytes", "timeout_seconds", "min_confidence")
    }
    for k, floor in (("max_per_session", 0), ("max_bytes", 1), ("timeout_seconds", 1)):
        if ints[k] is not None and ints[k] < floor:
            problems.append(f"{w}{k}: must be at least {floor}, got {ints[k]}")
    mc = ints["min_confidence"]
    if mc is not None and not 0 <= mc <= 100:
        problems.append(f"{w}min_confidence: must be 0-100 (Tesseract's scale), got {mc}")
    if on and key not in PICTURE_PLATFORMS:
        problems.append(
            f"{w}enabled: no picture links are read for {key!r} yet "
            f"(have {sorted(PICTURE_PLATFORMS)})"
        )
    if on is None or None in ints.values():
        return None
    return Pictures(enabled=on, **ints)


def _sample(s: dict | None, problems: list[str], need) -> Sample | None:
    if s is None:
        return None
    w = "review.sample."
    size = need(s, "size", int, w)
    if size is not None and size < 1:
        problems.append(f"{w}size: must be at least 1, got {size}")
    for gone in ("min_per_tier", "tiers"):
        if gone in s:
            problems.append(f"{w}{gone}: removed with the tiers; the draw is equal-chance")
    if size is None or size < 1:
        return None
    return Sample(size=size)
