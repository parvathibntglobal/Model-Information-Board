"""contract/industry_ai.yaml, read strictly.

Every key the lane uses is required and checked here, once, before a request is
made (rule 12): a missing key, an UNKNOWN key, an unknown platform, a domain with
no terms, an X query too long for the platform or a pattern that is not a valid
regular expression stops the run with a message naming it. Nothing is defaulted,
and nothing unimplemented is silently accepted: a block the code does not read
(say `x: {accounts: [...]}` before the observer arm exists) is refused, because
a reader of the file would believe it is being watched (#644 review, point 8).

STRUCTURE (#644 review, point 3): a domain is an industry or a function
(`kind`), is `active` or not, and may hold `groups`, each with its own terms,
exclusions and queries. Terms and queries at the domain level apply to the
whole domain; a group's apply to that group, and its exclusions only to its own
terms.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from collect.adapters.x import MAX_QUERY_CHARS

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "contract" / "industry_ai.yaml"

#: The platforms this lane harvests. `feeds` is the blog/RSS arm.
PLATFORMS = ("reddit", "x", "github", "hackernews", "devto", "bluesky", "feeds")
#: The content types, in no particular order; `type_order` sets precedence.
CONTENT_TYPES = ("use_case", "how_to", "tool_or_product", "research", "news", "discussion")
STAGES = ("deployed", "pilot", "first_hand")
KINDS = ("industry", "function")
#: The fallback type, said by the contract's own `type_order`, never invented.
DEFAULT_TYPE = "discussion"

TOP_KEYS = {
    "version",
    "pipeline_version",
    "run",
    "query_suffix",
    "ai_terms",
    "global_exclude_phrases",
    "spam_patterns",
    "ad_patterns",
    "teach_patterns",
    "hiring_patterns",
    "promo_patterns",
    # FLAGGED, NEVER DROPPED (iai-7, 2026-11-26 kept-post review): `FLAG_NAMES`.
    "flag_patterns",
    # iai-17 (2026-12-09): a Reddit post's own flair, as a label (`FLAIR_FLAGS`).
    "flair_labels",
    "type_order",
    "type_patterns",
    "stage_patterns",
    "domains",
    "watch",
    "retention",
    # Text in a "not readable" post's first picture (#679 step 3), shadow mode.
    "ocr",
    # STAGE 7, SHADOW (iai-17): a decision model's "what kind of post". Read and
    # checked by judge/industry_ai/kind_read.py, never by these rules: no label here
    # depends on it.
    "kind_read",
    # THE SHOW BAR (iai-15, 2026-12-04): each signal's points and the bar
    # (collect/industry_ai/score.py). Below the bar, flag `below_score_bar`.
    "score",
    # What each pipeline_version changed, one line each, for the Info view
    # (judge/industry_ai/view.py reads it; the rules never do). #668, 2026-11-25.
    "versions",
    # iai-23 (2026-12-21): the model families whose registry names also count
    # without their brand ("Opus 5.5" for "Claude Opus 5.5"), `Config.registry_terms`.
    "registry_names",
}
REGISTRY_NAMES_KEYS = {"brandless_families"}
#: `retention:` (anooj, 2026-11-24): when a stored item's TEXT is cleared; and since
#: 2026-12-05 (anooj), which dropped rows are DELETED after labelling.
RETENTION_KEYS = {"clear_text_after_days", "dropped", "unread", "kept_domains",
                  "delete_dropped", "keep_dropped_stages"}
#: Every `drop_stage` a labelled row can carry (pipeline.evaluate). `pending` is not
#: one: it is a saved row nobody has labelled, and it is never deleted.
DROP_STAGES = ("sieve", "dedupe", "filter", "window", "unread")
#: `ocr:` (#679 step 3; CLAUDE.md's fourth fetch exception, #683).
OCR_KEYS = {"enabled", "affects_labels", "max_per_run", "max_bytes", "min_confidence",
            "timeout_seconds"}

# ── THE OBSERVER (watch lists; anooj, 2026-11-20) ────────────────────────────
#: The platforms whose watch lists the code READS today. A list for any other
#: platform (dev.to tags, GitHub repos, feeds) is refused as an unknown key
#: until its runner exists - a refused list cannot be mistaken for a watched one.
WATCH_PLATFORMS = ("reddit", "x", "bluesky", "hackernews", "instagram")
WATCH_KEYS = {"enabled", "lookback_days", "max_age_days", "max_requests", "x_pages",
              "x_club_max", "x_suffix", "people", "cross_post_hours", "stop_after_failures",
              # iai-21 (#760): the watch sources whose posts are kept and flagged when
              # they name no AI term, instead of dropped.
              "no_ai_term_flag_sources",
              # #768 (2026-12-15): how X is read, and the timeline's own limits.
              "x_read", "x_timeline_pages", "x_lookup_max", "x_thread_max_chars",
              *WATCH_PLATFORMS}
#: How AI Watch may read X (`watch.x_read`, #768): each account's timeline by its
#: user id, or the clubbed `from:` searches.
X_READS = ("timeline", "search")
#: The platforms whose watched ACCOUNTS a person can be mapped across (Reddit watches
#: communities, not people).
PEOPLE_PLATFORMS = ("x", "bluesky", "hackernews")
_PERSON_KEY = re.compile(r"^[a-z0-9_]{2,40}$")
#: A Bluesky account's permanent id. `did:plc:` is 24 base32 characters; `did:web:`
#: names a domain. A handle can change hands; a DID does not.
_BLUESKY_DID = re.compile(r"^did:(plc:[a-z2-7]{24}|web:[a-z0-9.-]+)$")
HN_WATCH_KEYS = {"lists", "authors"}
#: Algolia's own tags for Hacker News lists.
HN_LISTS = ("show_hn", "ask_hn", "front_page")
_REDDIT_SUB = re.compile(r"^[A-Za-z0-9_]{2,21}$")
_X_HANDLE = re.compile(r"^[A-Za-z0-9_]{1,15}$")
_BSKY_HANDLE = re.compile(r"^[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")
_HN_USER = re.compile(r"^[A-Za-z0-9_-]{2,15}$")
#: Instagram usernames: letters, digits, `.` and `_`, at most 30 (2026-11-25).
_IG_HANDLE = re.compile(r"^[A-Za-z0-9._]{1,30}$")
#: An Instagram account's numeric id (the provider's `user_id`): the account,
#: where the handle is only its current name.
_IG_ID = re.compile(r"^[0-9]{3,25}$")
#: The longest `since:` an X watch query carries ("since:2026-11-20").
_SINCE_CHARS = len(" since:2026-11-20")
RUN_KEYS = {
    "enabled",
    "cadence",
    "window_days",
    "max_requests",
    "pages_per_query",
    "x_clubbed_min_keywords",
    "min_text_chars",
    "context_window_words",
    "low_engagement_max",
    "rotation",
    "unread_media_max_chars",
    # iai-7 (2026-11-26 kept-post review): what matching ignores, and three flags' settings.
    "match_strip",
    "ai_near_industry_words",
    "reply_min_own_words",
    "heavy_poster_min_posts",
    "long_post_words",
    "weak_ai_terms",
    # iai-14 (2026-12-04): the generic AI words behind the `generic_ai_only` flag, and
    # the order the Reddit keyword search asks for.
    "generic_ai_terms",
    "reddit_search_sort",
    # iai-17 (2026-12-09): one author's posts linking one product, as a cluster.
    "author_cluster",
    # iai-17 (2026-12-09): a watched account's busy day, and a post that is a link only.
    "busy_account_day_max",
    "link_only",
    # iai-18 (2026-12-11): watch-only filing by terms, and the "made with" credit.
    "term_filing_min_terms",
    "made_with_credit",
    # iai-21 (2026-12-15, #760's relabel fix 3): how long a run record may stay
    # `running` before the next run treats its process as dead.
    "live_run_hours",
    # #769 (2026-12-15): the longest run log kept on the run's record.
    "log_max_chars",
}
#: Reddit's own search orders (collect/adapters/reddit.py SEARCH_SORTS).
REDDIT_SEARCH_SORTS = ("RELEVANCE", "NEW", "TOP")
#: What `run.match_strip` may take out of a post before its terms are matched.
MATCH_STRIP = ("links", "handles", "hashtags")
#: THE FLAGS A KEPT POST CAN CARRY FROM THE iai-7 REVIEW, never drops (rule 8). Fixed
#: here, not open in the contract, because each needs its words on the pages
#: (web/src/industry-ai/posts.jsx FLAG_LABEL) and in the Info view first; a name the
#: pages cannot say would reach a reader as a raw key (rule 9).
#:   by pattern (`flag_patterns`):  github_tracking, market_chatter, for_sale,
#:                                  support_chatter (iai-8), generated_looking (iai-17)
#:   by a `run:` setting:           ai_far_from_industry, reply_fragment, heavy_poster,
#:                                  weak_ai_long_post, generic_ai_only (iai-14)
#:   by `score:`:                   below_score_bar (iai-15)
#:   by the post's own hashtags:    ai_only_in_hashtags (iai-17)
#:   by `run.link_only` and `run.busy_account_day_max`: link_only, busy_account_day (iai-17)
#:   for the blog writer (iai-17):  promo_maker_launch, promo_referral, promo_course,
#:                                  promo_reseller, promo_sponsored, promo_giveaway,
#:                                  hiring_unconfirmed, list_post, prompt_share, voice_first_hand,
#:                                  voice_second_hand (patterns); undated, reply_parent_missing,
#:                                  cluster_lead (computed; a cluster's other posts carry
#:                                  `cluster_of:<lead id>`, a prefixed flag)
PATTERN_FLAGS = ("github_tracking", "market_chatter", "for_sale", "support_chatter",
                 "generated_looking", "promo_maker_launch", "promo_referral", "promo_course",
                 "promo_reseller", "promo_sponsored", "promo_giveaway", "hiring_unconfirmed",
                 "list_post", "prompt_share", "voice_first_hand",
                 "voice_second_hand",
                 # iai-18 (2026-12-11, the AI Watch run review).
                 "question_post", "solicitation")
FLAG_NAMES = (*PATTERN_FLAGS, "ai_far_from_industry", "reply_fragment", "heavy_poster",
              "weak_ai_long_post", "generic_ai_only", "below_score_bar", "ai_only_in_hashtags",
              "undated", "reply_parent_missing", "cluster_lead", "heavy_poster_community",
              "link_only", "busy_account_day", "made_with_only",
              # iai-21 (#760): kept though it names no AI term, from a watch source in
              # `watch.no_ai_term_flag_sources`.
              "no_ai_term",
              "flair_question",
              "flair_humor", "flair_promotion", "flair_showcase", "flair_news")
#: DESCRIPTIVE LABELS, NOT REVIEW FLAGS (iai-17): they say what a post is, not that it
#: may be noise, so a watch source's "flagged" share (pipeline.watch_sources) and the AI
#: Watch page's (judge/industry_ai/view.py LABEL_FLAGS, a copy) leave them out.
LABEL_FLAGS = ("voice_first_hand", "voice_second_hand", "cluster_lead", "flair_showcase",
               "flair_news")
#: FLAIR LABELS (iai-17): what a subreddit's own flair says a post is. The flags are
#: fixed here (each needs its words on the pages); the flair texts behind each live in
#: the contract (`flair_labels`). question, humor and promotion are review flags;
#: showcase and news describe a post and are `LABEL_FLAGS`.
FLAIR_FLAGS = ("flair_question", "flair_humor", "flair_promotion", "flair_showcase",
               "flair_news")
#: A cluster's non-lead posts carry `cluster_of:<lead item id>` (iai-17).
CLUSTER_OF_PREFIX = "cluster_of:"
#: `run.author_cluster` (iai-17).
AUTHOR_CLUSTER_KEYS = {"min_posts", "path_hosts", "skip_hosts"}
#: `run.link_only` (iai-17).
LINK_ONLY_KEYS = {"platforms", "max_words"}
#: The two rotation groups (`run.rotation.groups`), and how a scheduled run picks one.
ROTATION_GROUPS = ("a", "b")
ROTATION_BY = {"utc_day_parity"}
PAGE_KEYS = {"reddit", "x", "x_clubbed"}
DOMAIN_KEYS = {
    "name",
    "kind",
    "active",
    "definition",
    "domain_terms",
    "ambiguous_terms",
    "exclude_phrases",
    "queries",
    "groups",
}
GROUP_KEYS = {"name", "definition", "domain_terms", "ambiguous_terms", "exclude_phrases", "queries"}
QUERY_KEYS = {
    "reddit": {"subreddits", "search"},
    **{p: {"search"} for p in PLATFORMS if p not in ("reddit", "feeds")},
}

_QUOTED = re.compile(r'"[^"]+"')


class IndustryAIConfigError(ValueError):
    """contract/industry_ai.yaml is missing a key, holds an unknown one, or a wrong value."""


@dataclass(frozen=True)
class Terms:
    """What a domain or one of its groups matches, and how it is searched."""

    domain_terms: tuple[str, ...]
    ambiguous_terms: dict[str, tuple[str, ...]]
    exclude_phrases: tuple[re.Pattern, ...]
    queries: dict[str, Any]

    @property
    def any_terms(self) -> bool:
        return bool(self.domain_terms or self.ambiguous_terms)


@dataclass(frozen=True)
class Group:
    key: str
    name: str
    definition: str | None
    terms: Terms


@dataclass(frozen=True)
class Domain:
    key: str
    name: str
    kind: str
    active: bool
    definition: str
    terms: Terms
    groups: dict[str, Group] = field(default_factory=dict)

    # Kept for the domain-level terms, which most domains use alone.
    @property
    def domain_terms(self) -> tuple[str, ...]:
        return self.terms.domain_terms

    @property
    def exclude_phrases(self) -> tuple[re.Pattern, ...]:
        return self.terms.exclude_phrases


@dataclass(frozen=True)
class Config:
    pipeline_version: str
    run: dict[str, Any]
    query_suffix: dict[str, str]
    ai_terms: tuple[str, ...]
    global_exclude: tuple[re.Pattern, ...]
    spam: tuple[re.Pattern, ...]
    ads: tuple[re.Pattern, ...]
    teach: tuple[re.Pattern, ...]
    hiring: tuple[re.Pattern, ...]
    promo: tuple[re.Pattern, ...]
    #: flag -> (platforms it applies on, or None for all; its patterns; its `unless`
    #: patterns, empty when it has none). `PATTERN_FLAGS`.
    flag_patterns: dict[str, tuple[tuple[str, ...] | None, tuple[re.Pattern, ...],
                                   tuple[re.Pattern, ...]]]
    type_order: tuple[str, ...]
    type_patterns: dict[str, tuple[re.Pattern, ...]]
    stage_patterns: dict[str, tuple[re.Pattern, ...]]
    domains: dict[str, Domain]
    #: The observer's watch lists, parsed (`_watch`).
    watch: dict[str, Any] = field(default_factory=dict)
    #: `retention:`, parsed (`_retention`): clear_text_after_days, dropped, unread,
    #: kept_domains.
    retention: dict[str, Any] = field(default_factory=dict)
    #: `ocr:`, parsed (`_ocr`).
    ocr: dict[str, Any] = field(default_factory=dict)
    #: `score:`, parsed (`_score`): {"points": {signal: int}, "bar": int,
    #: "words_under_60_skip": frozenset of platforms, "order_points": {signal: int}}.
    score: dict[str, Any] = field(default_factory=dict)
    #: Registry model names, added to `ai_terms` at run time (read-only).
    extra_ai_terms: tuple[str, ...] = field(default=())
    #: `flair_labels:`, parsed (`_flair_labels`): a flair's key (`flair_key`) -> its
    #: flag in `FLAIR_FLAGS`.
    flair_labels: dict[str, str] = field(default_factory=dict)
    #: `registry_names.brandless_families`, parsed (`_registry_names`): the model
    #: families `registry_terms` also names without their brand.
    brandless_families: tuple[str, ...] = field(default=())

    @property
    def all_ai_terms(self) -> tuple[str, ...]:
        return self.ai_terms + self.extra_ai_terms

    def registry_terms(self, names) -> tuple[str, ...]:
        """The registry's model names as AI terms, each followed by its brand-less forms
        (`brandless_names`), for `extra_ai_terms`. A form already in `ai_terms` or
        among the names is not repeated. Both readers of the registry names call this
        (scripts/run_industry_ai.py and collect/browser_feeds/tiers.py), so the AI
        Watch run and the browser feeds count the same names."""
        names = tuple(names)
        seen = {t.lower() for t in self.ai_terms} | {n.lower() for n in names}
        extra = []
        for t in brandless_names(names, self.brandless_families):
            if t.lower() not in seen:
                seen.add(t.lower())
                extra.append(t)
        return names + tuple(extra)

    @property
    def active_domains(self) -> list[str]:
        return [k for k, d in self.domains.items() if d.active]

    def group_for(self, day: date) -> str:
        """The rotation group a scheduled run on `day` (UTC) harvests: `a` on an
        even proleptic ordinal, `b` on an odd one. The ordinal, not the day of the
        year, so the groups alternate across a year end (365 is odd)."""
        return ROTATION_GROUPS[day.toordinal() % 2]

    def group_domains(self, group: str) -> list[str]:
        """The group's domains, in the contract's order."""
        if group not in ROTATION_GROUPS:
            raise IndustryAIConfigError(
                f"no rotation group {group!r}; the groups are {ROTATION_GROUPS}")
        members = set(self.run["rotation"]["groups"][group])
        return [k for k in self.domains if k in members]

    def x_pages(self, query: str) -> int:
        """Pages for one X query: `x_clubbed` when it clubs at least
        `x_clubbed_min_keywords` quoted keywords, else `x` (#644 review, point 10:
        one page of 20 cannot hold six keywords' worth of posts). A WATCH query
        (`from:` accounts) gets `watch.x_pages`: one prolific account fills a page,
        so the window is paged rather than its first page read (probe 2026-11-20:
        swyx 16 of 20 posts on one page over five accounts). A TIMELINE query (one
        account, `from:<handle>`, #768) gets `watch.x_timeline_pages`."""
        if is_timeline_x(query):
            return int(self.watch["x_timeline_pages"])
        if is_watch_x(query):
            return int(self.watch["x_pages"])
        pages = self.run["pages_per_query"]
        clubbed = len(_QUOTED.findall(query)) >= int(self.run["x_clubbed_min_keywords"])
        return int(pages["x_clubbed"] if clubbed else pages["x"])

    def person_by_handle(self) -> dict[tuple[str, str], str]:
        """(platform, handle lower-cased) -> person, from `watch.people`."""
        return {(p, h.lower()): person
                for person, hs in self.watch.get("people", {}).items()
                for p, h in hs.items() if p in PEOPLE_PLATFORMS}

    def person_by_did(self) -> dict[str, str]:
        """Bluesky DID -> person, for the people whose `bluesky_did` is written."""
        return {hs["bluesky_did"]: person
                for person, hs in self.watch.get("people", {}).items() if "bluesky_did" in hs}

    def watch_queries(self) -> list[tuple[str, str]]:
        """Every (platform, query) the observer asks, in file order. No network.

        Reddit: `r/<sub>` (a listing, newest first). X: one `from:<handle>` per account
        when `watch.x_read` is `timeline` (#768: that account's timeline); under
        `search`, accounts clubbed with OR as `(from:a OR from:b ...)`, and harvest
        adds `since:` and the suffix. Bluesky:
        `from:<handle>`. Hacker News: `hn:list:<tag>` or `hn:author:<name>`.
        Instagram: `ig:<handle>` (one feed request; the id is in `instagram_ids`)."""
        w = self.watch
        out = [("reddit", f"r/{s}") for s in w["reddit"]]
        accts, n = list(w["x"]), int(w["x_club_max"])
        if w["x_read"] == "timeline":
            out += [("x", f"from:{a}") for a in accts]
        else:
            out += [("x", "(" + " OR ".join(f"from:{a}" for a in accts[i:i + n]) + ")")
                    for i in range(0, len(accts), n)]
        out += [("bluesky", f"from:{h}") for h in w["bluesky"]]
        out += [("hackernews", f"hn:list:{t}") for t in w["hackernews"]["lists"]]
        out += [("hackernews", f"hn:author:{a}") for a in w["hackernews"]["authors"]]
        out += [("instagram", f"ig:{h}") for h, _ in w["instagram"]]
        return out

    def instagram_ids(self) -> dict[str, str]:
        """Watched Instagram handle -> the account's numeric id, as the contract holds it."""
        return dict(self.watch["instagram"])


def is_watch_x(query: str) -> bool:
    """An X watch query names accounts with `from:`; a keyword query never does.
    Either form: a clubbed search `(from:a OR ...)` or one account's timeline."""
    return query.startswith("(from:") or is_timeline_x(query)


def is_timeline_x(query: str) -> bool:
    """One X account's timeline (`watch.x_read: timeline`, #768): `from:<handle>`,
    never clubbed, never with a space."""
    return query.startswith("from:") and " " not in query


def _need(block: dict, key: str, where: str) -> Any:
    if not isinstance(block, dict) or key not in block:
        raise IndustryAIConfigError(f"{where}: `{key}` is required")
    return block[key]


def _known(block: Any, allowed: set[str], where: str) -> None:
    """Refuse a key the code does not read (rule 12)."""
    if not isinstance(block, dict):
        raise IndustryAIConfigError(f"{where} must be a mapping")
    extra = sorted(set(block) - allowed)
    if extra:
        raise IndustryAIConfigError(
            f"{where}: unknown key(s) {extra} - not implemented, so refused rather than ignored; "
            f"allowed: {sorted(allowed)}"
        )


#: A version number in a registry name: "5.5" in "Claude Opus 5.5", "6.3" in
#: "GPT-6.3 Astra". Not a size: "30" in "Muse Glimmer 30B" runs into a letter.
_VERSION = re.compile(r"(?<![\w.])\d+(?:\.\d+)*(?![\w.])")


def brandless_names(names, families: tuple[str, ...]) -> list[str]:
    """Each registry name that holds exactly ONE of `families` (whole word, any case)
    and exactly ONE version number gives "<family> <version>", and, when the version
    has a dot, "<version> <family>" too; the family spelled as the contract spells it.

        Claude Opus 5.5   ->  Opus 5.5, 5.5 Opus
        GPT-6.3 Astra Pro ->  Astra 6.3, 6.3 Astra
        Claude Opus 5     ->  Opus 5          (not "5 Opus": a count before a word,
                                               as in "6 sol" on Mars, is ordinary text)

    WHY (iai-23, docs/measurements/ai-terms-2026-12-21.md): posts write "Opus 5.5"
    and "6.3 Astra", the registry adds "Claude Opus 5.5" and "GPT-6.3 Astra", and on
    2026-12-21 149 stored posts naming "Astra 6.x" named no AI term. Deriving the
    forms here covers each new release the day the registry lists it.
    A name with two families or two numbers gives nothing: which one is the model's
    version is a guess, and a wrong guess would be a plausible term (rule 12)."""
    out: list[str] = []
    for name in names:
        hits = [f for f in families
                if re.search(rf"(?<!\w){re.escape(f)}(?!\w)", name, re.IGNORECASE)]
        versions = _VERSION.findall(name)
        if len(hits) == 1 and len(versions) == 1:
            out.append(f"{hits[0]} {versions[0]}")
            if "." in versions[0]:
                out.append(f"{versions[0]} {hits[0]}")
    return out


def _registry_names(value: Any) -> tuple[str, ...]:
    """`registry_names:` - required, so a contract without it is refused rather than
    quietly deriving nothing."""
    if not isinstance(value, dict):
        raise IndustryAIConfigError("registry_names must be a mapping")
    _known(value, REGISTRY_NAMES_KEYS, "registry_names")
    fams = _strings(_need(value, "brandless_families", "registry_names"),
                    "registry_names.brandless_families")
    bad = [f for f in fams if not re.fullmatch(r"[A-Za-z]+", f)]
    if bad:
        raise IndustryAIConfigError(
            f"registry_names.brandless_families: {bad} are not single words of letters")
    lower = [f.lower() for f in fams]
    if len(set(lower)) != len(lower):
        raise IndustryAIConfigError("registry_names.brandless_families: a family is listed twice")
    return fams


def _whole(value: Any, where: str, *, positive: bool = True) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < (1 if positive else 0):
        raise IndustryAIConfigError(
            f"{where} must be a whole number {'> 0' if positive else '>= 0'}"
        )
    return value


def _strings(value: Any, where: str, *, allow_empty: bool = True) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise IndustryAIConfigError(f"{where} must be a list of non-empty strings")
    if not value and not allow_empty:
        raise IndustryAIConfigError(f"{where} must not be empty")
    return tuple(v.strip() for v in value)


def _patterns(value: Any, where: str) -> tuple[re.Pattern, ...]:
    out = []
    for i, p in enumerate(_strings(value, where)):
        try:
            out.append(re.compile(p, re.IGNORECASE))
        except re.error as e:
            raise IndustryAIConfigError(f"{where}[{i}] is not a valid pattern ({e}): {p!r}") from e
    return tuple(out)


def _queries(q: Any, where: str, suffix: dict[str, str]) -> dict[str, Any]:
    _known(q, set(PLATFORMS), where)
    if set(q) != set(PLATFORMS):
        raise IndustryAIConfigError(f"{where} must name exactly {sorted(PLATFORMS)}")
    for p in PLATFORMS:
        if p == "feeds":
            _strings(q[p], f"{where}.feeds")
            continue
        _known(q[p], QUERY_KEYS[p], f"{where}.{p}")
        for k in sorted(QUERY_KEYS[p]):
            _strings(_need(q[p], k, f"{where}.{p}"), f"{where}.{p}.{k}")
    # X CUTS OFF A LONG QUERY RATHER THAN REFUSING IT (#644 review, point 10), so
    # the keywords at the end would silently go unsearched. Refused here instead.
    for s in q["x"]["search"]:
        full = f"{s} {suffix.get('x', '')}".strip()
        if len(full) > MAX_QUERY_CHARS:
            raise IndustryAIConfigError(
                f"{where}.x.search: {len(full)} characters with the suffix, over X's "
                f"{MAX_QUERY_CHARS}: {s[:60]!r}..."
            )
    return q


def _terms(block: dict, where: str, suffix: dict[str, str]) -> Terms:
    amb = _need(block, "ambiguous_terms", where)
    if not isinstance(amb, dict):
        raise IndustryAIConfigError(f"{where}.ambiguous_terms must be a mapping")
    return Terms(
        domain_terms=_strings(_need(block, "domain_terms", where), f"{where}.domain_terms"),
        ambiguous_terms={
            t: _strings(c, f"{where}.ambiguous_terms.{t}", allow_empty=False)
            for t, c in amb.items()
        },
        exclude_phrases=_patterns(
            _need(block, "exclude_phrases", where), f"{where}.exclude_phrases"
        ),
        queries=_queries(_need(block, "queries", where), f"{where}.queries", suffix),
    )


def _handles(value: Any, pattern: re.Pattern, where: str) -> tuple[str, ...]:
    """A watch list: strings in the platform's own handle format, no repeats."""
    out = _strings(value, where)
    bad = [h for h in out if not pattern.match(h)]
    if bad:
        raise IndustryAIConfigError(f"{where}: not a valid name {bad}")
    dupes = sorted({h for h in out if out.count(h) > 1})
    if dupes:
        raise IndustryAIConfigError(f"{where}: listed twice {dupes}")
    return out


def _instagram(value: Any) -> tuple[tuple[str, str], ...]:
    """`watch.instagram`: `[handle, "id"]` pairs (2026-11-25). A list rather than a
    mapping because YAML lets a repeated mapping key silently replace the first
    (rule 12); here a repeat - of a handle or of an id - is refused."""
    where = "watch.instagram"
    if not isinstance(value, list):
        raise IndustryAIConfigError(f"{where} must be a list of [handle, id] pairs")
    out = []
    for i, pair in enumerate(value):
        if (not isinstance(pair, list) or len(pair) != 2
                or not all(isinstance(x, str) for x in pair)):
            raise IndustryAIConfigError(
                f"{where}[{i}]: {pair!r} is not a [handle, \"id\"] pair of two strings")
        handle, uid = pair
        if not _IG_HANDLE.match(handle):
            raise IndustryAIConfigError(f"{where}[{i}]: not a valid name {handle!r}")
        if not _IG_ID.match(uid):
            raise IndustryAIConfigError(f"{where}[{i}]: {uid!r} is not a numeric account id")
        out.append((handle, uid))
    for k, label in ((0, "handle"), (1, "id")):
        seen = [p[k].lower() for p in out]
        dupes = sorted({s for s in seen if seen.count(s) > 1})
        if dupes:
            raise IndustryAIConfigError(f"{where}: {label} listed twice {dupes}")
    return tuple(out)


def _flag_sources(raw: Any) -> tuple[str, ...]:
    """`watch.no_ai_term_flag_sources` (iai-21): watch-key prefixes, each one of the
    watched platforms' (`watch:<platform>:`). An empty list keeps the drop everywhere;
    a prefix naming no watched platform is refused, not ignored (rule 12)."""
    where = "watch.no_ai_term_flag_sources"
    out = _strings(raw, where)
    allowed = {f"watch:{p}:" for p in WATCH_PLATFORMS}
    if bad := [p for p in out if p not in allowed]:
        raise IndustryAIConfigError(f"{where}: {bad} not among {sorted(allowed)}")
    return tuple(out)


def _watch(raw: Any, suffix: dict[str, str]) -> dict[str, Any]:
    """The observer's `watch:` block, every key required (rule 12)."""
    where = "watch"
    _known(raw, WATCH_KEYS, where)
    for key in sorted(WATCH_KEYS):
        _need(raw, key, where)
    if not isinstance(raw["enabled"], bool):
        raise IndustryAIConfigError("watch.enabled must be true or false")
    for key in ("lookback_days", "max_age_days", "x_pages", "x_club_max", "cross_post_hours",
                "stop_after_failures", "x_timeline_pages", "x_lookup_max",
                "x_thread_max_chars"):
        _whole(raw[key], f"watch.{key}")
    if raw["x_read"] not in X_READS:
        raise IndustryAIConfigError(
            f"watch.x_read must be one of {list(X_READS)}, got {raw['x_read']!r}")
    # A run reading further back than a post may be kept would pay for posts the
    # labelling drops the same run (iai-17).
    if int(raw["lookback_days"]) > int(raw["max_age_days"]):
        raise IndustryAIConfigError(
            f"watch.lookback_days ({raw['lookback_days']}) must not exceed "
            f"watch.max_age_days ({raw['max_age_days']})")
    caps = raw["max_requests"]
    _known(caps, set(WATCH_PLATFORMS), "watch.max_requests")
    if set(caps) != set(WATCH_PLATFORMS):
        raise IndustryAIConfigError(
            f"watch.max_requests must name exactly {sorted(WATCH_PLATFORMS)}"
        )
    for p, n in caps.items():
        _whole(n, f"watch.max_requests.{p}", positive=False)
    if not isinstance(raw["x_suffix"], str):
        raise IndustryAIConfigError("watch.x_suffix must be a string (may be empty)")
    hn = raw["hackernews"]
    _known(hn, HN_WATCH_KEYS, "watch.hackernews")
    lists = _strings(_need(hn, "lists", "watch.hackernews"), "watch.hackernews.lists")
    unknown = [t for t in lists if t not in HN_LISTS]
    if unknown:
        raise IndustryAIConfigError(
            f"watch.hackernews.lists: unknown {unknown}; known {list(HN_LISTS)}"
        )
    out = {
        "enabled": raw["enabled"],
        "lookback_days": int(raw["lookback_days"]),
        "max_age_days": int(raw["max_age_days"]),
        "max_requests": {p: int(caps[p]) for p in WATCH_PLATFORMS},
        "x_pages": int(raw["x_pages"]),
        "x_club_max": int(raw["x_club_max"]),
        "x_suffix": raw["x_suffix"].strip(),
        "x_read": raw["x_read"],
        "x_timeline_pages": int(raw["x_timeline_pages"]),
        "x_lookup_max": int(raw["x_lookup_max"]),
        "x_thread_max_chars": int(raw["x_thread_max_chars"]),
        "cross_post_hours": int(raw["cross_post_hours"]),
        "stop_after_failures": int(raw["stop_after_failures"]),
        "no_ai_term_flag_sources": _flag_sources(raw["no_ai_term_flag_sources"]),
        "reddit": _handles(raw["reddit"], _REDDIT_SUB, "watch.reddit"),
        "x": _handles(raw["x"], _X_HANDLE, "watch.x"),
        "bluesky": _handles(raw["bluesky"], _BSKY_HANDLE, "watch.bluesky"),
        "hackernews": {
            "lists": lists,
            "authors": _handles(_need(hn, "authors", "watch.hackernews"), _HN_USER,
                                "watch.hackernews.authors"),
        },
        "instagram": _instagram(raw["instagram"]),
    }
    # X CUTS OFF A LONG QUERY RATHER THAN REFUSING IT, so a clubbed account list
    # plus `since:` and both suffixes must fit (the keyword queries' guard, #644).
    accts, n = list(out["x"]), out["x_club_max"]
    for i in range(0, len(accts), n):
        q = "(" + " OR ".join(f"from:{a}" for a in accts[i:i + n]) + ")"
        full = " ".join(s for s in (q, suffix.get("x", ""), out["x_suffix"]) if s)
        if len(full) + _SINCE_CHARS > MAX_QUERY_CHARS:
            raise IndustryAIConfigError(
                f"watch.x: {len(full) + _SINCE_CHARS} characters with since: and the suffixes, "
                f"over X's {MAX_QUERY_CHARS}; lower watch.x_club_max"
            )
    out["people"] = _people(raw["people"], out)
    return out


def _people(raw: Any, watch: dict[str, Any]) -> dict[str, dict[str, str]]:
    """`watch.people`: one person, their handles on several platforms (2026-11-20).

    Lets the pipeline count a person ONCE as an author, and fold their same post on two
    platforms into one item. Strict, so the map cannot drift from the lists: every
    handle must be one the watch list for that platform already holds, and no handle
    may belong to two people. We never GUESS that two handles are one person - only
    a person written here is linked.

    `bluesky_did` (optional, 2026-11-24, #653 review): the Bluesky account's DID,
    resolved once by hand from its handle. A Bluesky post's author field IS the DID,
    so a post found by a keyword query - not by the `from:` watch query - links too,
    and a handle that has passed to another account links no one (rules.person_of)."""
    if not isinstance(raw, dict):
        raise IndustryAIConfigError("watch.people must be a mapping of person -> handles")
    listed = {"x": set(watch["x"]), "bluesky": set(watch["bluesky"]),
              "hackernews": set(watch["hackernews"]["authors"])}
    out, owner, dids = {}, {}, {}
    for person, entry in raw.items():
        where = f"watch.people.{person}"
        if not isinstance(person, str) or not _PERSON_KEY.match(person):
            raise IndustryAIConfigError(f"{where}: a person key is lower-case letters, digits, _")
        _known(entry, {*PEOPLE_PLATFORMS, "bluesky_did"}, where)
        handles = {p: h for p, h in entry.items() if p in PEOPLE_PLATFORMS}
        if len(handles) < 2:
            raise IndustryAIConfigError(f"{where}: map a person on at least two platforms")
        did = entry.get("bluesky_did")
        if did is not None:
            if "bluesky" not in handles:
                raise IndustryAIConfigError(f"{where}.bluesky_did: needs a bluesky handle")
            if not isinstance(did, str) or not _BLUESKY_DID.match(did):
                raise IndustryAIConfigError(f"{where}.bluesky_did: {did!r} is not a Bluesky DID")
            if did in dids:
                raise IndustryAIConfigError(f"{where}.bluesky_did: already belongs to {dids[did]}")
            dids[did] = person
        for platform, h in handles.items():
            if not isinstance(h, str) or h not in listed[platform]:
                raise IndustryAIConfigError(
                    f"{where}.{platform}: {h!r} is not in the {platform} watch list")
            key = (platform, h.lower())
            if key in owner:
                raise IndustryAIConfigError(
                    f"{where}.{platform}: {h!r} already belongs to {owner[key]}")
            owner[key] = person
        out[person] = {p: str(h) for p, h in handles.items()}
        if did is not None:
            out[person]["bluesky_did"] = did
    return out


def parse(raw: dict) -> Config:
    if not isinstance(raw, dict):
        raise IndustryAIConfigError("contract/industry_ai.yaml is not a mapping")
    _known(raw, TOP_KEYS, "top level")
    run = _need(raw, "run", "top level")
    _known(run, RUN_KEYS, "run")
    for key in sorted(RUN_KEYS):
        _need(run, key, "run")
    if not isinstance(run["enabled"], bool):
        raise IndustryAIConfigError("run.enabled must be true or false")
    caps = run["max_requests"]
    _known(caps, set(PLATFORMS), "run.max_requests")
    if set(caps) != set(PLATFORMS):
        raise IndustryAIConfigError(f"run.max_requests must name exactly {sorted(PLATFORMS)}")
    for p, n in caps.items():
        _whole(n, f"run.max_requests.{p}", positive=False)
    pages = run["pages_per_query"]
    _known(pages, PAGE_KEYS, "run.pages_per_query")
    for k in sorted(PAGE_KEYS):
        _whole(_need(pages, k, "run.pages_per_query"), f"run.pages_per_query.{k}")
    for key in ("window_days", "min_text_chars", "context_window_words", "x_clubbed_min_keywords",
                "unread_media_max_chars", "ai_near_industry_words", "reply_min_own_words",
                "heavy_poster_min_posts", "long_post_words", "busy_account_day_max",
                "term_filing_min_terms", "live_run_hours", "log_max_chars"):
        _whole(run[key], f"run.{key}")
    # iai-18: each "made with" credit must compile, so a typo fails here, not mid-run.
    for pat in _strings(run["made_with_credit"], "run.made_with_credit", allow_empty=False):
        try:
            re.compile(pat)
        except re.error as e:
            raise IndustryAIConfigError(
                f"run.made_with_credit: {pat!r} is not a pattern: {e}") from None
    cluster = run["author_cluster"]
    _known(cluster, AUTHOR_CLUSTER_KEYS, "run.author_cluster")
    for key in sorted(AUTHOR_CLUSTER_KEYS):
        _need(cluster, key, "run.author_cluster")
    _whole(cluster["min_posts"], "run.author_cluster.min_posts")
    if int(cluster["min_posts"]) < 2:
        raise IndustryAIConfigError("run.author_cluster.min_posts must be at least 2")
    for key in ("path_hosts", "skip_hosts"):
        _strings(cluster[key], f"run.author_cluster.{key}")
    lo = run["link_only"]
    _known(lo, LINK_ONLY_KEYS, "run.link_only")
    for key in sorted(LINK_ONLY_KEYS):
        _need(lo, key, "run.link_only")
    _whole(lo["max_words"], "run.link_only.max_words", positive=False)
    plats = _strings(lo["platforms"], "run.link_only.platforms", allow_empty=False)
    if bad := sorted(set(plats) - set(PLATFORMS) - set(WATCH_PLATFORMS)):
        raise IndustryAIConfigError(f"run.link_only.platforms: {bad} are not platforms")
    weak = _strings(run["weak_ai_terms"], "run.weak_ai_terms", allow_empty=False)
    known = set(_strings(_need(raw, "ai_terms", "top level"), "ai_terms"))
    if bad := [t for t in weak if t not in known]:
        raise IndustryAIConfigError(f"run.weak_ai_terms: {bad} are not in ai_terms")
    # iai-14: a generic word that is not an AI term would never be found on a post,
    # so the flag would silently never fire for it - refused instead (rule 12).
    generic = _strings(_need(run, "generic_ai_terms", "run"), "run.generic_ai_terms",
                       allow_empty=False)
    if bad := [t for t in generic if t not in known]:
        raise IndustryAIConfigError(f"run.generic_ai_terms: {bad} are not in ai_terms")
    sort = _need(run, "reddit_search_sort", "run")
    if sort not in REDDIT_SEARCH_SORTS:
        raise IndustryAIConfigError(
            f"run.reddit_search_sort: {sort!r} not one of {list(REDDIT_SEARCH_SORTS)}")
    strip = _strings(run["match_strip"], "run.match_strip")
    if bad := [s for s in strip if s not in MATCH_STRIP]:
        raise IndustryAIConfigError(f"run.match_strip: {bad} not one of {list(MATCH_STRIP)}")
    _whole(run["low_engagement_max"], "run.low_engagement_max", positive=False)

    suffix = raw.get("query_suffix") or {}
    _known(suffix, set(PLATFORMS), "query_suffix")
    suffix = {str(k): str(v) for k, v in suffix.items()}

    type_order = _strings(_need(raw, "type_order", "top level"), "type_order", allow_empty=False)
    if set(type_order) != set(CONTENT_TYPES) or len(type_order) != len(CONTENT_TYPES):
        raise IndustryAIConfigError(f"type_order must list each of {sorted(CONTENT_TYPES)} once")
    tp = _need(raw, "type_patterns", "top level")
    _known(tp, set(CONTENT_TYPES), "type_patterns")
    if set(tp) != set(CONTENT_TYPES):
        raise IndustryAIConfigError(f"type_patterns must name exactly {sorted(CONTENT_TYPES)}")
    sp = _need(raw, "stage_patterns", "top level")
    _known(sp, set(STAGES), "stage_patterns")
    if set(sp) != set(STAGES):
        raise IndustryAIConfigError(f"stage_patterns must name exactly {sorted(STAGES)}")

    raw_domains = _need(raw, "domains", "top level")
    if not isinstance(raw_domains, dict) or not raw_domains:
        raise IndustryAIConfigError("domains must be a non-empty mapping")
    domains = {}
    for key, d in raw_domains.items():
        where = f"domains.{key}"
        _known(d, DOMAIN_KEYS, where)
        kind = _need(d, "kind", where)
        if kind not in KINDS:
            raise IndustryAIConfigError(f"{where}.kind must be one of {list(KINDS)}, not {kind!r}")
        active = _need(d, "active", where)
        if not isinstance(active, bool):
            raise IndustryAIConfigError(f"{where}.active must be true or false")
        groups = {}
        for gkey, g in (d.get("groups") or {}).items():
            gwhere = f"{where}.groups.{gkey}"
            _known(g, GROUP_KEYS, gwhere)
            groups[gkey] = Group(
                key=gkey,
                name=str(_need(g, "name", gwhere)),
                definition=g.get("definition"),
                terms=_terms(g, gwhere, suffix),
            )
            if not groups[gkey].terms.any_terms:
                raise IndustryAIConfigError(f"{gwhere} has no terms")
        terms = _terms(d, where, suffix)
        if not terms.any_terms and not groups:
            raise IndustryAIConfigError(f"{where} has no terms and no groups")
        domains[key] = Domain(
            key=key,
            name=str(_need(d, "name", where)),
            kind=kind,
            active=active,
            definition=str(_need(d, "definition", where)),
            terms=terms,
            groups=groups,
        )
    if not any(d.active for d in domains.values()):
        raise IndustryAIConfigError("no domain is `active: true`; nothing would be harvested")
    _rotation(run["rotation"], domains)

    return Config(
        pipeline_version=str(_need(raw, "pipeline_version", "top level")),
        run=run,
        query_suffix=suffix,
        ai_terms=_strings(_need(raw, "ai_terms", "top level"), "ai_terms", allow_empty=False),
        global_exclude=_patterns(
            _need(raw, "global_exclude_phrases", "top level"), "global_exclude_phrases"
        ),
        spam=_patterns(_need(raw, "spam_patterns", "top level"), "spam_patterns"),
        ads=_patterns(_need(raw, "ad_patterns", "top level"), "ad_patterns"),
        teach=_patterns(_need(raw, "teach_patterns", "top level"), "teach_patterns"),
        hiring=_patterns(_need(raw, "hiring_patterns", "top level"), "hiring_patterns"),
        promo=_patterns(_need(raw, "promo_patterns", "top level"), "promo_patterns"),
        flag_patterns=_flag_patterns(_need(raw, "flag_patterns", "top level")),
        type_order=type_order,
        type_patterns={t: _patterns(tp[t], f"type_patterns.{t}") for t in CONTENT_TYPES},
        # The contract's own order: the first stage whose pattern matches wins.
        stage_patterns={s: _patterns(sp[s], f"stage_patterns.{s}") for s in sp},
        domains=domains,
        watch=_watch(_need(raw, "watch", "top level"), suffix),
        retention=_retention(_need(raw, "retention", "top level"), domains),
        ocr=_ocr(_need(raw, "ocr", "top level")),
        score=_score(_need(raw, "score", "top level")),
        flair_labels=_flair_labels(_need(raw, "flair_labels", "top level")),
        brandless_families=_registry_names(_need(raw, "registry_names", "top level")),
    )


def flair_key(text: str | None) -> str:
    """A flair as compared (iai-17): HTML entities read ("&amp;" is "&": Reddit sends
    flair text escaped, iai-18), lower case, emoji codes (":snoo:") and anything but
    letters, digits and "&" out - so "/", "|" and "-" all separate words the same way -
    spaces collapsed. "Help/Question 🙋", "Help / Question" and "help | question" are
    one flair (iai-18, 2026-12-13: 14 "Help / Question" and 19 "Question &amp; Advice"
    flairs in one run matched nothing)."""
    t = re.sub(r":[\w-]+:", " ", html.unescape(text or "").lower())
    return " ".join(re.sub(r"[^\w&]+|_", " ", t).split())


def _flair_labels(raw: Any) -> dict[str, str]:
    """`flair_labels` (iai-17): EXACTLY the `FLAIR_FLAGS`, each a list of flair texts.
    A flair listed under two flags is refused: one flair, one meaning."""
    where = "flair_labels"
    if not isinstance(raw, dict) or set(raw) != set(FLAIR_FLAGS):
        raise IndustryAIConfigError(f"{where} must name exactly {list(FLAIR_FLAGS)}")
    out: dict[str, str] = {}
    for flag in FLAIR_FLAGS:
        for text in _strings(raw[flag], f"{where}.{flag}", allow_empty=False):
            key = flair_key(text)
            if not key:
                raise IndustryAIConfigError(f"{where}.{flag}: {text!r} has no letters")
            if out.get(key, flag) != flag:
                raise IndustryAIConfigError(
                    f"{where}: {text!r} is under both {out[key]} and {flag}")
            out[key] = flag
    return out


def _flag_patterns(
    raw: Any,
) -> dict[str, tuple[tuple[str, ...] | None, tuple[re.Pattern, ...], tuple[re.Pattern, ...]]]:
    """`flag_patterns` (iai-7): EXACTLY the `PATTERN_FLAGS`, each with `platforms` (a list
    of `PLATFORMS`, or `all`) and `patterns`. A missing flag is refused rather than read
    as "never flags" (rule 12), and an unknown one rather than ignored.

    `unless` (iai-8, optional): patterns that keep the flag OFF a post matching one of
    them - support_chatter's "the post also says what someone did with the tool". A
    flag without the key has no exception; an empty list is refused, since it says
    nothing and reads like an exception was meant."""
    where = "flag_patterns"
    if not isinstance(raw, dict) or set(raw) != set(PATTERN_FLAGS):
        raise IndustryAIConfigError(f"{where} must name exactly {list(PATTERN_FLAGS)}")
    out = {}
    for name in PATTERN_FLAGS:
        block = raw[name]
        fwhere = f"{where}.{name}"
        _known(block, {"platforms", "patterns", "unless"}, fwhere)
        plats = _need(block, "platforms", fwhere)
        if plats == "all":
            plats = None
        else:
            plats = _strings(plats, f"{fwhere}.platforms", allow_empty=False)
            if bad := [p for p in plats if p not in (*PLATFORMS, "instagram")]:
                raise IndustryAIConfigError(f"{fwhere}.platforms: unknown {bad}")
        pats = _patterns(_need(block, "patterns", fwhere), f"{fwhere}.patterns")
        if not pats:
            raise IndustryAIConfigError(f"{fwhere}.patterns must not be empty")
        unless: tuple[re.Pattern, ...] = ()
        if "unless" in block:
            unless = _patterns(block["unless"], f"{fwhere}.unless")
            if not unless:
                raise IndustryAIConfigError(f"{fwhere}.unless must not be empty; leave it out")
        out[name] = (plats, pats, unless)
    return out


def _rotation(raw: Any, domains: dict[str, Domain]) -> None:
    """`run.rotation` (2026-11-25): the domains in two groups a scheduled run
    alternates between. EVERY DOMAIN IN EXACTLY ONE GROUP: a domain in neither
    would never be harvested on a schedule, and one in both would be harvested
    twice as often - both silently, so both are refused (rule 12)."""
    where = "run.rotation"
    if not isinstance(raw, dict):
        raise IndustryAIConfigError(f"{where} must be a mapping")
    _known(raw, {"by", "groups"}, where)
    by = _need(raw, "by", where)
    if by not in ROTATION_BY:
        raise IndustryAIConfigError(f"{where}.by must be one of {sorted(ROTATION_BY)}, not {by!r}")
    groups = _need(raw, "groups", where)
    if not isinstance(groups, dict) or set(groups) != set(ROTATION_GROUPS):
        raise IndustryAIConfigError(f"{where}.groups must name exactly {list(ROTATION_GROUPS)}")
    seen: dict[str, str] = {}
    for g in ROTATION_GROUPS:
        members = _strings(groups[g], f"{where}.groups.{g}", allow_empty=False)
        for k in members:
            if k not in domains:
                raise IndustryAIConfigError(f"{where}.groups.{g}: no domain {k!r}")
            if k in seen:
                raise IndustryAIConfigError(
                    f"{where}: {k!r} is in group {seen[k]!r} and group {g!r}; one only")
            seen[k] = g
    missing = [k for k in domains if k not in seen]
    if missing:
        raise IndustryAIConfigError(
            f"{where}: {missing} in no group, so never harvested on a schedule")


def _retention(raw: Any, domains: dict[str, Domain]) -> dict[str, Any]:
    """`retention:`, every key required (rule 12). `kept_domains` must name domains
    the contract has: a misspelt key would silently keep that domain's text."""
    where = "retention"
    _known(raw, RETENTION_KEYS, where)
    for key in sorted(RETENTION_KEYS):
        _need(raw, key, where)
    _whole(raw["clear_text_after_days"], "retention.clear_text_after_days")
    for key in ("dropped", "unread", "delete_dropped"):
        if not isinstance(raw[key], bool):
            raise IndustryAIConfigError(f"retention.{key} must be true or false")
    kept = _strings(raw["kept_domains"], "retention.kept_domains")
    unknown = sorted(set(kept) - set(domains))
    if unknown:
        raise IndustryAIConfigError(f"retention.kept_domains: unknown domain(s) {unknown}")
    # A misspelt stage would delete the rows it meant to keep, so it is refused.
    # An empty list is allowed: it deletes every labelled dropped row.
    keep = raw["keep_dropped_stages"]
    if not isinstance(keep, list) or not all(isinstance(s, str) for s in keep):
        raise IndustryAIConfigError("retention.keep_dropped_stages must be a list of stages")
    bad = sorted(set(keep) - set(DROP_STAGES))
    if bad:
        raise IndustryAIConfigError(
            f"retention.keep_dropped_stages: unknown stage(s) {bad} - the stages are "
            f"{', '.join(DROP_STAGES)}")
    return {"clear_text_after_days": int(raw["clear_text_after_days"]),
            "dropped": raw["dropped"], "unread": raw["unread"], "kept_domains": tuple(kept),
            "delete_dropped": raw["delete_dropped"], "keep_dropped_stages": tuple(keep)}


def _ocr(raw: Any) -> dict[str, Any]:
    """`ocr:`, every key required (rule 12). `affects_labels` must be false: picture
    text deciding a label is a separate, reviewed change after the shadow week
    (#683), and this code has no path for it - true is refused, never half-obeyed."""
    where = "ocr"
    if not isinstance(raw, dict):
        raise IndustryAIConfigError(f"{where} must be a mapping")
    _known(raw, OCR_KEYS, where)
    for key in sorted(OCR_KEYS):
        _need(raw, key, where)
    for key in ("enabled", "affects_labels"):
        if not isinstance(raw[key], bool):
            raise IndustryAIConfigError(f"ocr.{key} must be true or false")
    if raw["affects_labels"]:
        raise IndustryAIConfigError(
            "ocr.affects_labels: true is not built - picture text decides no label until "
            "a reviewed change after the shadow week (#683)")
    for key in ("max_per_run", "max_bytes", "timeout_seconds"):
        _whole(raw[key], f"ocr.{key}")
    conf = _whole(raw["min_confidence"], "ocr.min_confidence", positive=False)
    if conf > 100:
        raise IndustryAIConfigError(
            "ocr.min_confidence must be 0-100 (Tesseract's word confidence)")
    return {"enabled": raw["enabled"], "affects_labels": False,
            "max_per_run": int(raw["max_per_run"]), "max_bytes": int(raw["max_bytes"]),
            "min_confidence": conf, "timeout_seconds": int(raw["timeout_seconds"])}


def _score(raw: Any) -> dict[str, Any]:
    """`score:` - `points` (signal -> whole number) and `bar` (a whole number), both
    required (rule 12). A signal the code does not compute is refused; a signal the
    contract leaves out scores nothing, which is how a signal is switched off."""
    from collect.industry_ai.score import ORDER_SIGNALS, SIGNALS

    where = "score"
    _known(raw, {"points", "bar", "words_under_60_skip", "order_points", "order_leaves_out"},
           where)
    points = _need(raw, "points", where)
    bar = _need(raw, "bar", where)
    # The "most useful first" order's own signals (anooj, 2026-12-07). Required, no
    # default (rule 12); the bar never reads them.
    order_points = _need(raw, "order_points", where)
    if not isinstance(order_points, dict) or not order_points:
        raise IndustryAIConfigError("score.order_points must be a non-empty mapping")
    unknown_order = sorted(set(order_points) - set(ORDER_SIGNALS))
    if unknown_order:
        raise IndustryAIConfigError(
            f"score.order_points: unknown signal(s) {', '.join(unknown_order)} - the order "
            f"reads {', '.join(ORDER_SIGNALS)} (collect/industry_ai/score.py)")
    # Platforms whose stored text is not the post's length (Dev.to: title and
    # description only). A name that is no platform would skip nothing, so it is
    # refused rather than ignored (rule 12).
    skip = _need(raw, "words_under_60_skip", where)
    if not isinstance(skip, list) or not all(isinstance(p, str) for p in skip):
        raise IndustryAIConfigError("score.words_under_60_skip must be a list of platforms")
    known = set(PLATFORMS) | set(WATCH_PLATFORMS)
    if set(skip) - known:
        raise IndustryAIConfigError(
            f"score.words_under_60_skip: unknown platform(s) "
            f"{', '.join(sorted(set(skip) - known))} - known: {', '.join(sorted(known))}")
    if not isinstance(points, dict) or not points:
        raise IndustryAIConfigError("score.points must be a non-empty mapping")
    unknown = sorted(set(points) - set(SIGNALS))
    if unknown:
        raise IndustryAIConfigError(
            f"score.points: unknown signal(s) {', '.join(unknown)} - the code computes "
            f"{', '.join(SIGNALS)} (collect/industry_ai/score.py)")
    for name, value in [*points.items(), *order_points.items(), ("bar", bar)]:
        if isinstance(value, bool) or not isinstance(value, int):
            raise IndustryAIConfigError(f"score: `{name}` must be a whole number")
    # The order adds the two mappings, so a name in both would let one silently
    # override the other (rule 12; Parvathi, #726 review). Refused, never merged.
    both = sorted(set(points) & set(order_points))
    if both:
        raise IndustryAIConfigError(
            f"score: {', '.join(both)} in both `points` and `order_points` - the order "
            "adds the two, so one would silently override the other")
    # Bar points the order's sum leaves out (#726 review: Bluesky's -1 until the
    # platform points are re-fitted). Required, may be empty; each must be a bar
    # point, since leaving out a name the bar does not score would change nothing.
    leaves_out = _need(raw, "order_leaves_out", where)
    if not isinstance(leaves_out, list) or not all(isinstance(s, str) for s in leaves_out):
        raise IndustryAIConfigError("score.order_leaves_out must be a list of signal names")
    not_points = sorted(set(leaves_out) - set(points))
    if not_points:
        raise IndustryAIConfigError(
            f"score.order_leaves_out: {', '.join(not_points)} not in `points` - only a bar "
            "point can be left out of the order")
    return {"points": dict(points), "bar": bar, "words_under_60_skip": frozenset(skip),
            "order_points": dict(order_points), "order_leaves_out": frozenset(leaves_out)}


def load(path: Path | None = None) -> Config:
    return parse(yaml.safe_load((path or CONTRACT).read_text(encoding="utf-8")))
