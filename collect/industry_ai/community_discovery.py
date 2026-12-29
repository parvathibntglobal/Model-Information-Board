"""REDDIT COMMUNITY DISCOVERY (Parvathi, 2026-12-18; comm-3 2026-12-21 after Anooj's
review; comm-4 2026-12-22): which subreddits DISCUSS AI APPLICATIONS IN ONE INDUSTRY -
the community branch of the account discovery run. This module is the logic and the
requests; the run script (scripts/community_branch.py) reads and writes the local
tables. Discovery only: a verified community is added to no list. No model: code checks,
then a person reads To review.

  S1  search       AI + industry keywords, a few a run in turn (`plan`, `rotate`)
  S2  free check   each community's own fields (`s2_check`) and its read tier
                   (`reading_tier`), from the pipeline's own words only
  S3  read queue   tier 1, plus a sampled share of tier 2 (scripts/community_branch.py)
  S4  read posts   its newest posts through AI Watch's AI and junk rules, without its
                   industry filing (`evaluate`, `evidence_of`, `listing_counts`)
  S5  gates        junk, removed, one voice, products, quiet, inactive (`gate_reasons`)
  S6  grade        A industry AI, B likely, C plain industry, D the rest (`classify`)

Every bar is in `contract/community_discovery.yaml` (no default in code, rule 12), and
every one is unmeasured (rule 8): a community set aside stays stored with its reasons
and counts. Nothing here stores post text: a community's evidence is post ids, hashed
author ids and days.
"""

from __future__ import annotations

import functools
import hashlib
import re
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import median
from typing import Any
from urllib.parse import urlsplit

import yaml

from collect.industry_ai.config import Config
from collect.industry_ai.discovery import FIRST_PERSON_FLAG

CONTRACT = Path(__file__).resolve().parents[2] / "contract" / "community_discovery.yaml"
SUB_RE = re.compile(r"reddit\.com/r/([^/]+)/", re.I)
#: A search's key: comm:search:<keyword>; a listing's: comm:listing:r/<name>.
SEARCH_KEY = "comm:search:"
LISTING_KEY = "comm:listing:r/"
ARMS = ("reddit_search", "reddit_listing")
SEARCH_PATH = "/getSearchSubreddits"

#: The To review lists: A (industry AI) and B (likely, check by hand).
LISTS = ("industry", "likely")
#: Set-aside reasons that carry a grade: C, and D's general AI communities.
PLAIN_INDUSTRY = "plain_industry"
GENERAL_AI = "general_ai"
UNDER_FLOOR = "under_subscriber_floor"
#: Labels a community can carry. A label sets nothing aside.
IN_KEYWORD_CONFIG = "already_in_keyword_config"
VERY_LARGE = "very_large"
LOW_ENGAGEMENT = "low_engagement"
LINK_DUMP = "link_dump"
#: Reddit's own hosts and every host under them: a post linking there stays on Reddit.
REDDIT_HOSTS = ("reddit.com", "redd.it", "redditmedia.com")
POSTS_NOT_ENGLISH = "posts_not_english"
NEW_COMMUNITY = "new_community"
MOSTLY_QUESTIONS = "mostly_questions"
#: S2's labels; a new S2 answer replaces them.
S2_LABELS = (IN_KEYWORD_CONFIG, VERY_LARGE)
#: The labels a listing read sets: a re-read replaces them, it does not pile them up.
LISTING_LABELS = (MOSTLY_QUESTIONS, LOW_ENGAGEMENT, LINK_DUMP, POSTS_NOT_ENGLISH, NEW_COMMUNITY)
#: Labels comm-3 set that comm-4 does not: dropped from a row when it is written again.
RETIRED_LABELS = (UNDER_FLOOR, "industry_from_description", "money_making", "tool_roundup")

_TOP = {
    "pipeline_version",
    "leave_out_watched",
    "skip_industries",
    "file_only_industries",
    "reddit_daily_requests",
    "community_search",
    "s2",
    "keywords",
    "reads",
    "gates",
    "grades",
    "labels",
    "audit",
}
_SEARCH_FLAGS = {"search_industry_words"}
_SEARCH = _SEARCH_FLAGS | {
    "keywords_per_run",
    "pages_per_keyword",
    "max_requests",
    "per_minute",
    "retries",
    "retry_wait_seconds",
    "stop_after_failed_in_a_row",
    "fit_report_min_found",
    "fit_report_weakest",
}
_S2 = {
    "subscriber_floor",
    "tier1_subscriber_floor",
    "very_large_at",
    "set_aside_types",
    "english_only",
    "english_words",
}
_KW = {"ai_pairs", "industry", "post_words"}
_READS = {
    "max_per_run",
    "pages",
    "more_pages_while_span_under_days",
    "recheck_days",
    "read_tiers",
    "sample_tiers",
    "sample_share",
    "read_backlog",
}
_GATE_SHARES = {"max_junk_share", "max_removed_share", "max_one_voice_share", "max_product_share"}
_GATES = _GATE_SHARES | {
    "min_posts",
    "min_posts_per_week",
    "max_newest_post_days",
    "junk_reasons",
    "min_flagged_posts",
    "one_voice_min_posts",
    "name_patterns",
}
_GRADE_SHARES = {"a_min_top_share", "a_min_fit_share", "min_ai_share", "busy_min_ai_share"}
_GRADES = _GRADE_SHARES | {
    "a_min_posts",
    "a_min_authors",
    "a_min_days",
    "b_min_ai_posts",
    "b_min_authors",
    "b_min_industry_posts",
    "c_min_posts",
    "c_min_authors",
    "general_min_ai_posts",
    "general_min_authors",
}
_LABEL_SHARES = {"question_share_above", "link_dump_share", "listing_english_below"}
_LABELS = _LABEL_SHARES | {
    "min_median_comments",
    "min_median_score",
    "min_age_hours",
    "new_community_days",
    "english_min_words",
    "english_more_words",
}


class CommunityConfigError(ValueError):
    pass


# ── the contract ─────────────────────────────────────────────────────────────────────


def _exact(d: Any, keys: set, where: str) -> dict:
    if not isinstance(d, dict) or set(d) != keys:
        got = sorted(d) if isinstance(d, dict) else type(d).__name__
        raise CommunityConfigError(f"{where} must have exactly {sorted(keys)}; got {got}")
    return d


def _num(v: Any, where: str, *, share: bool = False) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 or (share and v > 1):
        raise CommunityConfigError(
            f"{where} must be a number of 0 or more" + (", at most 1" if share else "")
        )
    return v


def _flag(v: Any, where: str) -> bool:
    if not isinstance(v, bool):
        raise CommunityConfigError(f"{where} must be true or false")
    return v


def _words(v: Any, where: str, *, allow_empty: bool = True) -> list[str]:
    if (
        not isinstance(v, list)
        or not all(isinstance(x, str) and x.strip() for x in v)
        or (not v and not allow_empty)
    ):
        raise CommunityConfigError(f"{where} must be a list of non-empty strings")
    return v


def _tiers(v: Any, where: str) -> list[int]:
    if not isinstance(v, list) or not all(t in (1, 2, 3, 4) for t in v):
        raise CommunityConfigError(f"{where} must be a list of tiers 1 to 4")
    return v


def _block(raw: dict, key: str, keys: set, *, shares=(), flags=(), lists=()) -> dict:
    """A block with exactly `keys`: shares 0 to 1, flags true or false, `lists` left to
    the caller, every other key a number of 0 or more."""
    b = _exact(raw[key], keys, key)
    for k in sorted(keys - set(lists)):
        if k in flags:
            _flag(b[k], f"{key}.{k}")
        else:
            _num(b[k], f"{key}.{k}", share=k in shares)
    return b


def _patterns(v: Any, where: str) -> dict:
    if not isinstance(v, dict) or not v:
        raise CommunityConfigError(f"{where} must map a reason to a pattern")
    for k, p in v.items():
        try:
            re.compile(p)
        except (re.error, TypeError) as e:
            raise CommunityConfigError(f"{where}.{k}: {p!r} does not compile: {e}") from e
    return v


def _one_industry_each(keywords: dict) -> None:
    """EACH WORD NAMES ONE INDUSTRY: a word (or its plural) under two industries, or
    twice under one, is refused. 2026-12-22: "compliance" and "video editing" were
    each listed under two industries, so one post counted for both."""
    for lists in (("industry", "post_words"), ("ai_pairs",)):
        owner: dict[str, str] = {}
        for ind, kw in keywords.items():
            for w in (w for k in lists for w in kw[k]):
                if w.lower() in owner:
                    raise CommunityConfigError(
                        f"keywords: {w!r} is listed under {owner[w.lower()]} and {ind}"
                    )
                owner[w.lower()] = ind
        for w, ind in owner.items():
            for plural in (w + "s", w + "es"):
                if plural in owner:
                    raise CommunityConfigError(
                        f"keywords: {w!r} ({ind}) and {plural!r} ({owner[plural]}) are one "
                        "word, singular and plural: list it once"
                    )


def load(path: Path = CONTRACT, cfg: Config | None = None) -> dict:
    """The contract, checked: exact keys, numbers in range, patterns that compile, each
    word under one industry and, given `cfg`, keywords only under active industries
    that are not skipped."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    _exact(raw, _TOP, "community_discovery")
    if not isinstance(raw["pipeline_version"], str) or not raw["pipeline_version"].strip():
        raise CommunityConfigError("pipeline_version must be a non-empty string")
    _flag(raw["leave_out_watched"], "leave_out_watched")
    _words(raw["skip_industries"], "skip_industries")
    _words(raw["file_only_industries"], "file_only_industries")
    # Filed by a person only: an industry no keyword searches (Parvathi, 2026-12-25).
    stray = [d for d in raw["file_only_industries"] if d not in raw["skip_industries"]]
    if stray:
        raise CommunityConfigError(
            f"file_only_industries {stray}: each must be in skip_industries, as no keyword "
            "searches it"
        )
    if cfg is not None:
        unknown = [d for d in raw["file_only_industries"] if d not in cfg.domains]
        if unknown:
            raise CommunityConfigError(
                f"file_only_industries {unknown}: not an industry of contract/industry_ai.yaml"
            )
    _num(raw["reddit_daily_requests"], "reddit_daily_requests")

    s = _block(raw, "community_search", _SEARCH, flags=_SEARCH_FLAGS)
    if s["per_minute"] <= 0 or s["pages_per_keyword"] < 1 or s["keywords_per_run"] < 1:
        raise CommunityConfigError(
            "community_search.per_minute, pages_per_keyword and keywords_per_run must be 1 or more"
        )

    s2 = _block(raw, "s2", _S2, flags={"english_only"}, lists={"set_aside_types", "english_words"})
    if s2["very_large_at"] <= s2["subscriber_floor"]:
        raise CommunityConfigError("s2.very_large_at must be above s2.subscriber_floor")
    if s2["tier1_subscriber_floor"] > s2["subscriber_floor"]:
        raise CommunityConfigError(
            "s2.tier1_subscriber_floor must be at most s2.subscriber_floor: it is the lower "
            "floor for tier 1"
        )
    _words(s2["set_aside_types"], "s2.set_aside_types")
    _words(s2["english_words"], "s2.english_words", allow_empty=False)

    if not isinstance(raw["keywords"], dict) or not raw["keywords"]:
        raise CommunityConfigError("keywords must map each industry to its keywords")
    for ind, kw in raw["keywords"].items():
        _exact(kw, _KW, f"keywords.{ind}")
        _words(kw["industry"], f"keywords.{ind}.industry", allow_empty=False)
        _words(kw["ai_pairs"], f"keywords.{ind}.ai_pairs")
        _words(kw["post_words"], f"keywords.{ind}.post_words")
        # 2026-12-21: five keywords went out as "data   science" and the like.
        bad = [w for k in _KW for w in kw[k] if w != " ".join(w.split())]
        if bad:
            raise CommunityConfigError(f"keywords.{ind}: extra spaces in {bad}")
        if ind in raw["skip_industries"]:
            raise CommunityConfigError(f"keywords.{ind}: the industry is in skip_industries")
        if cfg is not None and (ind not in cfg.domains or not cfg.domains[ind].active):
            raise CommunityConfigError(
                f"keywords.{ind}: not an active industry of contract/industry_ai.yaml"
            )
    _one_industry_each(raw["keywords"])

    r = _block(
        raw,
        "reads",
        _READS,
        shares={"sample_share"},
        flags={"read_backlog"},
        lists={"read_tiers", "sample_tiers"},
    )
    _tiers(r["read_tiers"], "reads.read_tiers")
    _tiers(r["sample_tiers"], "reads.sample_tiers")
    if set(r["read_tiers"]) & set(r["sample_tiers"]):
        raise CommunityConfigError("reads: a tier is in both read_tiers and sample_tiers")
    if int(r["pages"]) != r["pages"] or r["pages"] < 1:
        raise CommunityConfigError("reads.pages must be a whole number, 1 or more")

    g = _block(raw, "gates", _GATES, shares=_GATE_SHARES, lists={"junk_reasons", "name_patterns"})
    _words(g["junk_reasons"], "gates.junk_reasons")
    _patterns(g["name_patterns"], "gates.name_patterns")

    gr = _block(raw, "grades", _GRADES, shares=_GRADE_SHARES)
    if gr["busy_min_ai_share"] > gr["min_ai_share"]:
        raise CommunityConfigError("grades.busy_min_ai_share must not be above min_ai_share")

    lab = _block(raw, "labels", _LABELS, shares=_LABEL_SHARES, lists={"english_more_words"})
    _words(lab["english_more_words"], "labels.english_more_words")
    a = _block(raw, "audit", {"per_step"})
    if int(a["per_step"]) != a["per_step"]:
        raise CommunityConfigError("audit.per_step must be a whole number")
    return raw


# ── names and keywords ───────────────────────────────────────────────────────────────


def subreddit_of(url: str | None) -> str | None:
    m = SUB_RE.search(url or "")
    return m.group(1).lower() if m else None


def author_hash(author_id: str | None) -> str | None:
    """An author is counted, never named: a short hash of the platform's id."""
    if not author_id:
        return None
    return hashlib.sha256(str(author_id).encode()).hexdigest()[:16]


def watched(cfg: Config) -> set[str]:
    return {s.lower() for s in cfg.watch["reddit"]}


def keyword_config_subreddits(cfg: Config) -> set[str]:
    """The old keyword search's subreddits (`queries.reddit.subreddits`, every domain
    and group). That search is off, so a community here is labelled, never left out
    (Anooj, 2026-12-21)."""
    out: set[str] = set()
    for d in cfg.domains.values():
        for t in (d.terms, *(g.terms for g in d.groups.values())):
            out |= {s.lower() for s in t.queries.get("reddit", {}).get("subreddits", [])}
    return out


def plan(ccfg: dict) -> list[dict]:
    """Every keyword S1 may ask, once, in contract order: {"keyword", "industries":
    {industry: kind}}, kind `ai_pair`, or `industry` for an industry word when
    `community_search.search_industry_words` is on. No network."""
    kinds = [("ai_pair", "ai_pairs")]
    if ccfg["community_search"]["search_industry_words"]:
        kinds.append(("industry", "industry"))
    out: dict[str, dict] = {}
    for ind, kw in ccfg["keywords"].items():
        for kind, key in kinds:
            for w in kw[key]:
                row = out.setdefault(w.lower(), {"keyword": w, "industries": {}})
                row["industries"].setdefault(ind, kind)
    return list(out.values())


def rotate(planned: list[dict], last_asked: dict[str, Any], n: int) -> list[dict]:
    """The `n` keywords asked longest ago: never asked first, in plan order, then the
    oldest. `last_asked`: lower-cased keyword -> when a run last asked it."""
    order = {id(p): i for i, p in enumerate(planned)}

    def key(p):
        when = last_asked.get(p["keyword"].lower())
        return (when is not None, when or 0, order[id(p)])

    return sorted(planned, key=key)[: int(n)]


def listing_outcome(run) -> tuple[str, str | None, bool | None]:
    """(detail, failure, provider_failed) of one listing read.

    A LATER PAGE THAT FAILS IS A NOTE, NOT A FAILED LISTING (#864 review, 1): the
    adapter keeps the posts of the pages read before it, and those are a listing to
    grade. Read as an error, a busy community lost its first page's posts to a 429, a
    5xx or an empty answer on its second (not read), or to a 404 (set aside as
    `not_readable` for `reads.recheck_days`). A failing FIRST page holds no posts and
    stays a failure, as before."""
    from collect.industry_ai import harvest as hv

    failure = hv.failure_of(run)
    detail = f"truncated: {run.truncated_by}" if run.truncated_by else ""
    if failure and run.posts:
        detail = "; ".join(x for x in (detail, f"a later page was not read: {failure}") if x)
        return detail, None, False
    return detail, failure, hv.provider_failed(run)


#: A word for the English check's length: two letters or more, or ONE Chinese, Japanese
#: or Korean character (#864 review, 3): those scripts put no spaces between words, so a
#: whole sentence read as one word and was never judged. Same ranges as the evidence
#: feed's copy check (judge/feed/checks.py), copied because collect/ never imports judge/.
_CJK = "\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af"
_WORD = re.compile(rf"[{_CJK}]|[^\W\d_{_CJK}]{{2,}}")


def _whole(term: str) -> re.Pattern:
    return re.compile(rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])", re.I)


@functools.lru_cache(maxsize=128)
def words_pattern(words: tuple[str, ...]) -> re.Pattern:
    """Any of `words`, whole, singular or plural ("lawyer" finds "lawyers"), case
    ignored. The contract lists words singular."""
    alts = "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
    return re.compile(rf"(?<![A-Za-z0-9])(?:{alts})(?:s|es)?(?![A-Za-z0-9])", re.I)


def _name_words(name: str) -> str:
    """A name read as words: `ClinicianAI` -> `Clinician AI`, `legal_tech` -> `legal tech`."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|[_-]", " ", name or "")


class Matcher:
    """S2's reading of a community's name, title and public description: AI terms and
    each industry's OWN words (`keywords.<industry>.industry`), whole words. Nothing of
    AI Watch's industry terms is used (Parvathi, 2026-12-22)."""

    def __init__(self, cfg: Config, ccfg: dict):
        self.ai = [_whole(t) for t in cfg.ai_terms]
        self.industry: dict[str, re.Pattern] = {}
        self.joined: dict[str, list[str]] = {}
        for ind, kw in ccfg["keywords"].items():
            self.industry[ind] = words_pattern(tuple(kw["industry"]))
            # Run together in a NAME ("TravelAgent" lower-cased to "travelagent"): a word
            # of 5 letters or more, its spaces removed, inside the name.
            joined = {w.lower().replace(" ", "") for w in kw["industry"]}
            self.joined[ind] = sorted(j for j in joined if len(j) >= 5 and j.isalnum())

    @staticmethod
    def text(c: dict) -> str:
        return " ".join(
            [
                _name_words(c.get("name") or ""),
                str(c.get("title") or ""),
                str(c.get("public_description") or ""),
            ]
        )

    def has_ai(self, c: dict) -> bool:
        t = self.text(c)
        return any(p.search(t) for p in self.ai)

    def ai_in_description(self, c: dict) -> bool:
        t = str(c.get("public_description") or "")
        return any(p.search(t) for p in self.ai)

    def names_industry_in_title(self, c: dict, industry: str | None) -> bool | None:
        """Whether the community's NAME or TITLE names `industry`, not only its
        description: S3 reads those first inside a tier. None for no industry."""
        if not industry:
            return None
        return self.names_industry({"name": c.get("name"), "title": c.get("title")}, industry)

    def names_industry(self, c: dict, industry: str) -> bool:
        if industry not in self.industry:
            return False
        if self.industry[industry].search(self.text(c)):
            return True
        name = str(c.get("name") or "").lower()
        return any(j in name for j in self.joined[industry])

    def industries_named(self, c: dict) -> list[str]:
        return [i for i in self.industry if self.names_industry(c, i)]


def community_fields(raw: dict) -> dict:
    """What S2 to S6 read from one `/getSearchSubreddits` result: public community
    metadata, the title and description cut for the review page. Reddit wraps each
    community as {"kind": "t5", "data": {...}}; the fields are inside `data`. Read at
    the top level, every name came out empty and the first live run (2026-12-21,
    stopped after 6 searches) showed 0 communities for every keyword."""
    if isinstance(raw.get("data"), dict):
        raw = raw["data"]
    name = str(raw.get("display_name") or "").removeprefix("r/")
    subs = raw.get("subscribers")
    return {
        "name": name,
        "title": str(raw.get("title") or "")[:200],
        "public_description": str(raw.get("public_description") or "")[:300],
        "subscribers": subs if isinstance(subs, int) and not isinstance(subs, bool) else None,
        "over18": raw.get("over18"),
        "quarantine": raw.get("quarantine"),
        "subreddit_type": raw.get("subreddit_type"),
        "lang": raw.get("lang"),
        "created_utc": raw.get("created_utc"),
    }


# ── S2: the free check ───────────────────────────────────────────────────────────────


def name_reasons(name: str, ccfg: dict) -> list[str]:
    """`name_<reason>` for each `gates.name_patterns` its name matches."""
    return [
        f"name_{k}"
        for k, p in ccfg["gates"]["name_patterns"].items()
        if re.search(p, name or "", re.I)
    ]


def subscriber_floor(ccfg: dict, tier: int | None) -> int:
    """The member floor for a read tier: tier 1 (AI and an industry named) has its own,
    lower one (`s2.tier1_subscriber_floor`, 2026-12-23)."""
    s2 = ccfg["s2"]
    return s2["tier1_subscriber_floor"] if tier == 1 else s2["subscriber_floor"]


def s2_check(
    c: dict, ccfg: dict, *, in_keyword_config: bool, tier: int | None = None
) -> tuple[list[str], list[str]]:
    """S2: (reasons to set aside, labels) from a community's own fields, no request.
    `tier` is its read tier (`reading_tier`), which picks the member floor. An unknown
    field sets nothing aside (rule 6)."""
    s2 = ccfg["s2"]
    why = []
    if c.get("subreddit_type") in s2["set_aside_types"]:
        why.append(f"type_{c['subreddit_type']}")
    if c.get("quarantine") is True:
        why.append("quarantined")
    if c.get("over18") is True:
        why.append("adult")
    if s2["english_only"] and not reads_english(c, s2["english_words"]):
        why.append("not_english")
    why += name_reasons(c.get("name"), ccfg)
    subs = c.get("subscribers")
    if isinstance(subs, int) and subs < subscriber_floor(ccfg, tier):
        why.append(UNDER_FLOOR)
    labels = [IN_KEYWORD_CONFIG] if in_keyword_config else []
    if isinstance(subs, int) and subs >= s2["very_large_at"]:
        labels.append(VERY_LARGE)
    return why, labels


def with_s2_labels(old: list[str] | None, s2_labels: list[str]) -> list[str]:
    """S2's labels now, then the row's listing labels as they were; retired labels go."""
    gone = {*S2_LABELS, *RETIRED_LABELS, *s2_labels}
    return [*s2_labels, *(x for x in (old or []) if x not in gone)]


def reads_english(c: dict, english_words: list[str]) -> bool:
    """Not English only when BOTH say so: `lang` is set and is neither `en` nor `en-…`,
    and the title and description hold none of `english_words`. Reddit's `lang` alone
    set aside r/healthit (`en-us`), r/projectmanagers (`ar`) and r/videoeditors (`sv`)
    on 2026-12-21. An unknown `lang` sets nothing aside (rule 6)."""
    lang = str(c.get("lang") or "").lower()
    if not lang or lang == "en" or lang.startswith("en-") or lang.startswith("en_"):
        return True
    t = f"{c.get('title') or ''} {c.get('public_description') or ''}"
    return any(_whole(w).search(t) for w in english_words)


def reading_tier(c: dict, found_for: dict[str, str], m: Matcher) -> tuple[int, str | None]:
    """S2's read tier and industry, from the name, title and description:
      1  an AI term and an industry's own word
      2  an industry's word, no AI term
      3  an AI term, no industry
      4  neither
    The industry is one whose keywords found the community first, then the first named
    in contract order."""
    named = m.industries_named(c)
    industry = next((i for i in named if i in found_for), named[0] if named else None)
    ai = m.has_ai(c)
    if industry:
        return (1 if ai else 2), industry
    return (3 if ai else 4), None


def order_key(row: dict) -> tuple:
    """S3's order inside a tier: `very_large` (r/worldnews, 48M) last, too broad for one
    industry; its industry named in its NAME OR TITLE before named only in its
    description (2026-12-24: 6 of 27 reads went to general AI communities whose
    description held one industry word, "sales" in r/autogpt's, "startup" in
    r/indiaai's; unknown, a row not recorded since, between the two); found by FEWER
    industries first (one found by many industries' searches is a general community:
    r/aisolobusinesses, found by 19 keywords of 9 industries, was read first on
    2026-12-21); then more members. An order, never a filter."""
    counts = row.get("counts") or {}
    subs = (counts.get("meta") or {}).get("subscribers")
    found_for = ((row.get("found") or {}).get("search") or {}).get("found_for") or {}
    return (
        counts.get("tier") or 4,
        VERY_LARGE in (counts.get("labels") or []),
        {True: 0, None: 1, False: 2}[counts.get("tier_in_title")],
        len(found_for) or 99,
        -(subs if isinstance(subs, int) else -1),
        row["name"],
    )


AUDIT_STEPS = ("s2", "listing")


def audit_draw(rows: dict[str, list[str]], per_step: int, rng) -> dict[str, list[str]]:
    """THE AUDIT LIST: up to `per_step` names of each step's set-asides, drawn at equal
    chance within the step, so a person's reading measures every check of that step
    (rule 8). `rows`: step -> the run's set-aside names at that step."""
    return {
        step: sorted(rng.sample(sorted(names), min(per_step, len(names))))
        for step, names in rows.items()
        if names
    }


# ── S4: the evidence of a listing ────────────────────────────────────────────────────


def is_ai(r, junk_reasons: set[str]) -> bool:
    """An AI post: the AI sieve found an AI term, and no junk rule dropped it."""
    return bool(r.ai_terms) and not (r.verdict == "dropped" and r.reason in junk_reasons)


def industries_in(text: str, ccfg: dict) -> list[str]:
    """THE INDUSTRIES A POST NAMES, by the pipeline's own words: an industry word or a
    post word of that industry, whole, singular or plural. Nothing of AI Watch's
    industry filing is used (Parvathi, 2026-12-22)."""
    skip = set(ccfg["skip_industries"])
    return [
        ind
        for ind, kw in ccfg["keywords"].items()
        if ind not in skip
        and words_pattern(tuple([*kw["industry"], *kw["post_words"]])).search(text or "")
    ]


def evidence_of(items: list, results: dict, ccfg: dict) -> dict:
    """One listing's evidence, each post as [id, author hash, day]:
      ai          its AI posts (an AI term, not junk)
      industries  {industry: its AI posts naming that industry}   (grades A and B)
      named       {industry: any of its posts naming that industry} (grade C)
    A read REPLACES the stored evidence: the grade is of the listing read now."""
    junk = set(ccfg["gates"]["junk_reasons"])
    out: dict = {"ai": [], "industries": {}, "named": {}}
    for it in items:
        r = results.get(it.id)
        if r is None:
            continue
        row = [
            it.id,
            author_hash(it.author_id),
            it.created_at.date().isoformat() if it.created_at else None,
        ]
        ai = is_ai(r, junk)
        if ai:
            out["ai"].append(row)
        for d in industries_in(it.text, ccfg):
            out["named"].setdefault(d, []).append(row)
            if ai:
                out["industries"].setdefault(d, []).append(row)
    return out


def _share(n: int, d: int) -> float:
    return round(n / d, 3) if d else 0.0


def _top(by: dict) -> tuple[str | None, list]:
    return max(by.items(), key=lambda kv: (len(kv[1]), kv[0])) if by else (None, [])


def _authors(rows) -> int:
    return len({r[1] for r in rows if r[1]})


def evidence_counts(found: dict | None) -> dict:
    found = found or {}
    ai = found.get("ai") or []
    inds = found.get("industries") or {}
    named = found.get("named") or {}
    in_any = {row[0] for rows in inds.values() for row in rows}
    top, rows = _top(inds)
    named_top, named_rows = _top(named)
    return {
        "ai_posts": len(ai),
        "ai_authors": _authors(ai),
        "industry_posts": len(in_any),
        "by_industry": {k: len(v) for k, v in sorted(inds.items(), key=lambda kv: -len(kv[1]))},
        "top_industry": top,
        "top_posts": len(rows),
        "top_authors": _authors(rows),
        "top_days": len({r[2] for r in rows if r[2]}),
        "top_share": _share(len(rows), len(in_any)),
        "fit_share": _share(len(rows), len(ai)),
        "named_industry": named_top,
        "named_posts": len(named_rows),
        "named_authors": _authors(named_rows),
    }


def link_domain(link: str | None) -> str | None:
    """The site a link post points to, outside Reddit; None for no link or Reddit's own,
    its picture and video hosts included (i.redd.it, v.redd.it). Until 2026-12-24 only
    "redd.it" itself was Reddit's, so a community posting its own pictures and videos
    read as a link dump: 19 of the 36 `link_dump` labels on 197 read communities."""
    if not link:
        return None
    host = (urlsplit(link).hostname or "").lower().removeprefix("www.")
    if not host or any(host == d or host.endswith("." + d) for d in REDDIT_HOSTS):
        return None
    return host


def listing_counts(items: list, results: dict, ccfg: dict, now: datetime | None = None) -> dict:
    """A community's own newest posts, which no search chose: activity, AI share, junk,
    removed, one-voice, product and question shares."""
    junk_reasons = set(ccfg["gates"]["junk_reasons"])
    n = len(items)
    now = now or datetime.now(UTC)
    dates = sorted(it.created_at for it in items if it.created_at)
    span = (dates[-1] - dates[0]).total_seconds() / 86400 if len(dates) > 1 else 0.0
    ai = [it for it in items if is_ai(results[it.id], junk_reasons)]
    kept = [it for it in items if results[it.id].verdict == "kept"]
    junk = sum(
        1
        for it in items
        if results[it.id].verdict == "dropped" and results[it.id].reason in junk_reasons
    )
    removed = sum(1 for it in items if getattr(it, "removed_by", None))
    first = sum(1 for it in kept if FIRST_PERSON_FLAG in results[it.id].flags)
    authors = Counter(it.author_id for it in items if it.author_id)
    domains = Counter(d for it in items if (d := link_domain(getattr(it, "link", None))))
    link_n = sum(domains.values())
    lab = ccfg["labels"]
    words = [*ccfg["s2"]["english_words"], *lab["english_more_words"]]
    texts = [f"{getattr(it, 'title', '') or ''} {getattr(it, 'body', '') or ''}" for it in items]
    # JUDGED only with `english_min_words` words or more (#861, 2026-12-25): a listing is
    # mostly titles, and a short English title often holds two of no list's words, so a
    # shorter post is unknown and left out of the share (rule 6).
    texted = [t for t in texts if len(_WORD.findall(t)) >= lab["english_min_words"]]
    # A post reads English when it holds two or more of the common English words.
    english = sum(1 for t in texted if sum(bool(_whole(w).search(t)) for w in words) >= 2)
    top3 = sum(c for _, c in authors.most_common(3))
    # Votes and replies are read from posts at least `labels.min_age_hours` old only:
    # a post a few hours old has had no time to collect either (2026-12-22: a busy
    # community's newest 25 read as quiet), so a listing of fresh posts is unknown.
    cutoff = now - timedelta(hours=float(ccfg["labels"]["min_age_hours"]))
    aged = [it for it in items if it.created_at and it.created_at <= cutoff]
    engs = [getattr(it, "engagement", None) for it in aged]
    engs = [e for e in engs if isinstance(e, dict)]
    scores = [e["score"] for e in engs if isinstance(e.get("score"), (int, float))]
    replies = [e["comments"] for e in engs if isinstance(e.get("comments"), (int, float))]
    products = sum(1 for it in kept if results[it.id].content_type == "tool_or_product")
    questions = sum(
        1
        for it in kept
        if "question_post" in results[it.id].flags
        or "question" in (getattr(it, "flair", None) or "").lower()
    )
    return {
        "posts": n,
        "span_days": round(span, 1),
        # Over the span its posts cover; a listing all on one day reads as that day's.
        "posts_per_week": round(n / max(span, 1.0) * 7, 1),
        # Days since its newest post; None when no post carried a date (unknown).
        "newest_post_days": round((now - dates[-1]).total_seconds() / 86400, 1) if dates else None,
        "ai_posts": len(ai),
        "ai_share": _share(len(ai), n),
        "junk_posts": junk,
        "junk_share": _share(junk, n),
        "removed_posts": removed,
        "removed_share": _share(removed, n),
        "one_voice_share": _share(top3, n),
        # Engagement of its own newest posts, for LABELS only (rule 8: unmeasured). None
        # when the listing carried no count: unknown, never low (rule 6).
        "median_score": median(scores) if scores else None,
        "median_comments": median(replies) if replies else None,
        "aged_posts": len(aged),
        # A LINK DUMP: posts whose link goes outside Reddit, and the biggest domain's
        # share of those. English: the share of posts with words that read English.
        "link_posts": link_n,
        "link_share": _share(link_n, n),
        "top_link_domain": domains.most_common(1)[0][0] if domains else None,
        "top_link_share": _share(domains.most_common(1)[0][1], link_n) if domains else None,
        # Unknown below `gates.min_posts` judged posts (#864 review, 2): one long post
        # among short titles decided the share alone.
        "english_share": (
            _share(english, len(texted)) if len(texted) >= int(ccfg["gates"]["min_posts"]) else None
        ),
        "distinct_authors": len(authors) if authors else None,
        # OWN USE (a label with no threshold yet): kept posts AI Watch's rules flag as
        # first-hand ("voice_first_hand"). A count and a share, shown to the reviewer.
        "first_person_posts": first,
        "first_person_share": _share(first, len(kept)),
        "product_posts": products,
        "product_share": _share(products, len(kept)),
        "question_share": _share(questions, len(kept)),
    }


# ── S5 and S6: gates, labels and the grade ───────────────────────────────────────────


def gate_reasons(name: str, lc: dict, ccfg: dict) -> list[str]:
    """S5: the reasons a read community is set aside before it is graded."""
    g = ccfg["gates"]
    flagged = g["min_flagged_posts"]
    why = name_reasons(name, ccfg)
    if lc["junk_posts"] >= flagged and lc["junk_share"] > g["max_junk_share"]:
        why.append("junk_share")
    if lc["removed_posts"] >= flagged and lc["removed_share"] > g["max_removed_share"]:
        why.append("removed_share")
    if lc["posts"] >= g["one_voice_min_posts"] and lc["one_voice_share"] > g["max_one_voice_share"]:
        why.append("one_voice")
    if lc["product_posts"] >= flagged and lc["product_share"] > g["max_product_share"]:
        why.append("product_showcase")
    if lc["posts"] < g["min_posts"]:
        why.append("too_quiet")
    elif lc["posts_per_week"] < g["min_posts_per_week"]:
        why.append("inactive")
    # Its newest post is old (#861, r/healthcareai at 187 days): the pace above does not
    # see that. A listing read before comm-6 carries no date: unknown, nothing set aside.
    newest = lc.get("newest_post_days")
    if newest is not None and newest > g["max_newest_post_days"]:
        why.append("no_recent_post")
    return why


def engagement_known_and_not_low(lc: dict, ccfg: dict) -> bool:
    lab = ccfg["labels"]
    ms, mc = lc.get("median_score"), lc.get("median_comments")
    return (
        ms is not None
        and mc is not None
        and (mc >= lab["min_median_comments"] or ms >= lab["min_median_score"])
    )


def listing_labels(
    lc: dict, ccfg: dict, *, created_utc: float | None, now: datetime | None
) -> list[str]:
    """Labels from a listing read, never reasons (rule 8: unmeasured). A missing count
    is unknown, never low (rule 6)."""
    lab, enough = ccfg["labels"], lc["posts"] >= ccfg["gates"]["min_posts"]
    out = [MOSTLY_QUESTIONS] if lc["question_share"] > lab["question_share_above"] else []
    ms, mc = lc.get("median_score"), lc.get("median_comments")
    if ms is not None and mc is not None and not engagement_known_and_not_low(lc, ccfg):
        out.append(LOW_ENGAGEMENT)
    if enough and lc.get("link_share") is not None and lc["link_share"] > lab["link_dump_share"]:
        out.append(LINK_DUMP)
    eng = lc.get("english_share")
    if enough and eng is not None and eng < lab["listing_english_below"]:
        out.append(POSTS_NOT_ENGLISH)
    if created_utc is not None:
        born = datetime.fromtimestamp(created_utc, tz=UTC)
        if (now or datetime.now(UTC)) - born < timedelta(days=float(lab["new_community_days"])):
            out.append(NEW_COMMUNITY)
    return out


def a_short(ev: dict, ccfg: dict, span_days: float | None = None) -> list[str]:
    """The A bars its AI posts naming an industry fall short of. The days bar counts only
    when the listing spans that many days: a busy community's newest posts can all be
    from one day (r/claudegamedev's 25 covered 12 hours on 2026-12-22)."""
    g = ccfg["grades"]
    short = []
    if ev["top_posts"] < g["a_min_posts"]:
        short.append("few_industry_posts")
    if ev["top_authors"] < g["a_min_authors"]:
        short.append("few_industry_authors")
    if ev["top_days"] < g["a_min_days"] and (span_days is None or span_days >= g["a_min_days"]):
        short.append("few_industry_days")
    if ev["industry_posts"] and ev["top_share"] < g["a_min_top_share"]:
        short.append("no_one_industry")
    if ev["top_posts"] and ev["fit_share"] < g["a_min_fit_share"]:
        short.append("weak_industry_fit")
    return short


def classify(
    name: str,
    ev: dict,
    lc: dict,
    ccfg: dict,
    *,
    tier_industry: str | None = None,
    created_utc: float | None = None,
    now: datetime | None = None,
    subscribers: int | None = None,
) -> tuple[str, str | None, str | None, list[str], list[str]]:
    """S5 and S6: (status, list, industry, reasons, labels) after a listing read.

      set aside   a gate failed (S5)
      A industry  its AI posts name one industry (`grades.a_*`), AI at least
                  `min_ai_share` of the listing (`busy_min_ai_share` when engagement is
                  known and not low and members are at least `s2.subscriber_floor`)
      B likely    its name, title or description names AI and an industry
                  (`tier_industry`, tier 1), AI posts from many people, AI at least
                  `min_ai_share`, some of them naming that industry, but too few for A
      C           set aside `plain_industry`: posts naming one industry from several
                  people, at least one AI post, AI under the bar (a mostly-AI community
                  naming no one industry is D `general_ai`: r/creatorsai, 2026-12-22)
      D           set aside: `general_ai` (many AI posts from many people) or the
                  bars it fell short of
    The description admits nobody: B also needs the AI posts (Parvathi, 2026-12-22)."""
    labels = listing_labels(lc, ccfg, created_utc=created_utc, now=now)
    why = gate_reasons(name, lc, ccfg)
    if why:
        return "set_aside", None, None, why, labels
    g = ccfg["grades"]
    busy = (
        engagement_known_and_not_low(lc, ccfg)
        and subscribers is not None
        and subscribers >= ccfg["s2"]["subscriber_floor"]
    )
    ai_bar = g["busy_min_ai_share"] if busy else g["min_ai_share"]
    short = a_short(ev, ccfg, lc.get("span_days"))
    if not short and lc["ai_share"] >= ai_bar:
        return "to_review", "industry", ev["top_industry"], [], labels
    many_ai = ev["ai_posts"] >= g["b_min_ai_posts"] and ev["ai_authors"] >= g["b_min_authors"]
    names_it = ev["by_industry"].get(tier_industry, 0) >= g["b_min_industry_posts"]
    if tier_industry and many_ai and names_it and lc["ai_share"] >= g["min_ai_share"]:
        return "to_review", "likely", tier_industry, [], labels
    if (
        ev["named_posts"] >= g["c_min_posts"]
        and ev["named_authors"] >= g["c_min_authors"]
        and ev["ai_posts"] >= 1
        and lc["ai_share"] < ai_bar
    ):
        return "set_aside", None, ev["named_industry"], [PLAIN_INDUSTRY], labels
    if ev["ai_posts"] >= g["general_min_ai_posts"] and ev["ai_authors"] >= g["general_min_authors"]:
        return "set_aside", None, None, [GENERAL_AI], labels
    if not ev["ai_posts"]:
        return "set_aside", None, None, ["no_ai_in_listing"], labels
    below = ["ai_share_below_bar"] if lc["ai_share"] < ai_bar else []
    return "set_aside", None, None, short + below, labels


def grade_of(status: str | None, on_list: str | None, reasons, read: bool) -> str | None:
    """A community's grade, derived and never stored: A and B are the To review lists
    (and stay A and B once a person verifies or rejects them), C a `plain_industry`
    set-aside, D any other community whose listing was read; None when unread."""
    if on_list == "industry":
        return "A"
    if on_list == "likely":
        return "B"
    if not read:
        return None
    if status == "set_aside" and PLAIN_INDUSTRY in (reasons or []):
        return "C"
    return "D"


# ── requests (AI Watch's Reddit runner: its terms gate and its client) ──────────────


class Pacer:
    """At most `per_minute` requests a minute, searches and listings together."""

    def __init__(self, per_minute: float, *, sleep=time.sleep, clock=time.monotonic):
        self.gap = 60.0 / float(per_minute)
        self.sleep, self.clock = sleep, clock
        self.last: float | None = None
        self.waited = 0.0

    def wait(self) -> None:
        if self.last is not None:
            left = self.gap - (self.clock() - self.last)
            if left > 0:
                self.sleep(left)
                self.waited += left
        self.last = self.clock()


def open_runner(
    cfg: Config,
    *,
    rows,
    contract,
    store,
    client_factory,
    since: datetime,
    listing_pages: int,
    more_pages_while_span_under_days: float | None = None,
):
    """AI Watch's Reddit runner: its constructor passes the terms gate for the Reddit
    source and builds the RapidAPI client, which the community search uses too.
    A listing's page count comes from THIS contract (`reads.pages`, at most), and a
    page past the first is asked only while the posts span under
    `reads.more_pages_while_span_under_days`."""
    from collect.adapters import reddit
    from collect.industry_ai import harvest as hv

    class CommunityReddit(hv._Reddit):
        def cost(self, query):
            return int(listing_pages)

        def run(self, query):
            if not query.startswith("r/"):
                raise ValueError("the community branch reads only listings through run()")
            run = self.h.list_subreddit(
                query[2:],
                pages=int(listing_pages),
                more_while_span_under_days=more_pages_while_span_under_days,
            )
            q = {k: getattr(run, k, None) for k in ("quota_limit", "quota_remaining")}
            if any(v is not None for v in q.values()):
                self.quota = q
            detail, failure, provider = listing_outcome(run)
            return (
                [hv._reddit_item(p) for p in run.posts],
                # EVERY REQUEST, the empty-data retries included (#854 review, 7):
                # pages_fetched counted the pages, and a retried page cost up to three.
                max(run.search_calls, run.pages_fetched, 1),
                detail,
                failure,
                provider,
            )

        def search_communities(self, keyword: str, cursor: str | None):
            """ONE `/getSearchSubreddits` page: (communities, next cursor, failure).
            An HTTP 200 with `success` not true is a FAILURE, as are a 429, any other
            non-200 and no answer (rule 6; Anooj's pass, 2026-12-21: "legal tech"
            answered `success: false` and 25 communities when asked again 20-30
            minutes later)."""
            params = {"query": keyword}
            if cursor:
                params["cursor"] = cursor
            try:
                r = self.client.get(f"https://{reddit.host_for()}{SEARCH_PATH}", params=params)
            except Exception as e:  # noqa: BLE001 - recorded as a failed search
                return None, None, f"no answer ({type(e).__name__})"
            left = r.headers.get("x-ratelimit-requests-remaining")
            if left is not None and str(left).isdigit():
                self.quota = {**(getattr(self, "quota", None) or {}), "quota_remaining": int(left)}
            if r.status_code != 200:
                return None, None, f"HTTP {r.status_code}"
            try:
                body = r.json()
            except ValueError:
                return None, None, "HTTP 200, not JSON"
            if not isinstance(body, dict) or body.get("success") is not True:
                return None, None, "success false"
            data = body.get("data") if isinstance(body.get("data"), dict) else {}
            subs = data.get("subreddits")
            if not isinstance(subs, list):
                return None, None, "HTTP 200, no subreddits list"
            got = [community_fields(s) for s in subs if isinstance(s, dict)]
            named = [c for c in got if c["name"]]
            # AN ANSWER WE CANNOT READ IS A FAILURE, NOT "NO COMMUNITIES" (rule 12):
            # communities listed but none with a name means the shape changed.
            if subs and not named:
                return None, None, f"HTTP 200, {len(subs)} communities but no name read"
            return named, (data.get("cursor") or None), None

    return CommunityReddit(cfg, rows, contract, store, client_factory, since)


def search_with_retries(runner, keyword, cursor, ccfg, pacer: Pacer, *, sleep=time.sleep, say=None):
    """A community search, asked again after `retry_wait_seconds`, at most `retries`
    times. Returns (communities or None, next cursor, requests made, failure)."""
    s = ccfg["community_search"]
    failure = None
    for attempt in range(int(s["retries"]) + 1):
        if attempt:
            if say:
                say(
                    f"      {failure}: asking again in {s['retry_wait_seconds']} s"
                    f" (retry {attempt} of {s['retries']})"
                )
            sleep(float(s["retry_wait_seconds"]))
        pacer.wait()
        got, nxt, failure = runner.search_communities(keyword, cursor)
        if failure is None:
            return got, nxt, attempt + 1, None
    return None, None, int(s["retries"]) + 1, failure


def evaluate(items: list, cfg: Config, *, since: datetime, is_bot, now: datetime) -> dict:
    """AI Watch's AI sieve and junk rules over a listing's posts, WITHOUT its industry
    filing (Parvathi, 2026-12-22: AI Watch's industry collection is off and is not this
    pipeline). A post with an AI term and no industry term is kept, not dropped as
    `no_domain_term`: 21 of 23 AI posts in r/claudegamedev and 19 of 24 in r/seo_llm were
    dropped that way, which also shrank the posts every share below is counted over. The
    industry a post names is read from the pipeline's own keywords (`evidence_of`)."""
    from collect.industry_ai.pipeline import evaluate as ev

    every = {d for d, dom in cfg.domains.items() if dom.active}
    for it in items:
        it.domain_hints.update(every)
    results, _ = ev(items, cfg, since=since, is_bot=is_bot, now=now, ai_term_suffices=True)
    return results


def listing_since(now: datetime) -> datetime:
    """A listing is read whole: its posts are judged however old (its span is the
    activity measure), so the window is a year back."""
    return now - timedelta(days=365)


def now_utc() -> datetime:
    return datetime.now(UTC)
