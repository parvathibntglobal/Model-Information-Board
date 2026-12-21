"""REDDIT COMMUNITY DISCOVERY (Parvathi, 2026-12-18; comm-3 2026-12-21 after Anooj's
review): which subreddits discuss AI IN ONE INDUSTRY - the community branch of the
account discovery run. This module is the logic and the requests; the run script
(scripts/community_branch.py) reads and writes the local tables. Discovery only: a
verified community is added to no list (Parvathi, 2026-12-21). No model: code checks,
then a person reads To review.

  R1  community search  Reddit's community search, once per keyword (`keywords`)
  R2  free checks       each community's own fields (`r2`, `junk.name_patterns`)
  R3  reading order     AI and the industry named together first (`reading_tier`)
  R4  listing check     its newest posts through AI Watch's post rules (`classify`)

Every bar is in `contract/community_discovery.yaml` (no default in code, rule 12), and
every one is unmeasured (rule 8): a community set aside stays stored with its reasons
and counts. Nothing here stores post text: a community's evidence is post ids, hashed
author ids and days, per industry.
"""

from __future__ import annotations

import hashlib
import re
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from collect.industry_ai.config import Config

CONTRACT = Path(__file__).resolve().parents[2] / "contract" / "community_discovery.yaml"
SUB_RE = re.compile(r"reddit\.com/r/([^/]+)/", re.I)
#: A search's key: comm:search:<keyword>; a listing's: comm:listing:r/<name>.
SEARCH_KEY = "comm:search:"
LISTING_KEY = "comm:listing:r/"
ARMS = ("reddit_search", "reddit_listing")
LISTS = ("industry", "general_ai")
SEARCH_PATH = "/getSearchSubreddits"
#: Labels a community can carry. A label sets nothing aside.
IN_KEYWORD_CONFIG = "already_in_keyword_config"
UNDER_FLOOR = "under_subscriber_floor"
VERY_LARGE = "very_large"
AI_IN_DESCRIPTION_ONLY = "ai_in_description_only"
INDUSTRY_FROM_DESCRIPTION = "industry_from_description"

_TOP = {
    "pipeline_version",
    "leave_out_watched",
    "skip_industries",
    "reddit_daily_requests",
    "community_search",
    "r2",
    "keywords",
    "listing",
    "industry",
    "general_ai",
    "junk",
    "labels",
    "evidence_max_per_industry",
}
_SEARCH = {
    "pages_per_keyword",
    "max_requests",
    "per_minute",
    "retries",
    "retry_wait_seconds",
    "stop_after_failed_in_a_row",
    "fit_report_min_found",
    "fit_report_weakest",
}
_R2 = {"subscriber_floor", "very_large_at", "set_aside_types", "english_only", "english_words"}
_KW = {"industry", "ai_pairs"}
_LISTING = {
    "max_per_run",
    "pages",
    "recheck_days",
    "min_posts",
    "min_posts_per_week",
    "min_ai_posts",
    "general_min_ai_share",
    "industry_from_description_min_ai_share",
}
_INDUSTRY = {"min_posts", "min_authors", "min_days", "min_top_share", "min_fit_share"}
_GENERAL = {"min_ai_posts", "min_authors"}
_JUNK = {
    "reasons",
    "max_junk_share",
    "min_flagged_posts",
    "max_removed_share",
    "max_one_voice_share",
    "one_voice_min_posts",
    "max_product_share",
    "name_patterns",
}
_LABELS = {"question_share_above", "name_labels"}


class CommunityConfigError(ValueError):
    pass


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


def load(path: Path = CONTRACT, cfg: Config | None = None) -> dict:
    """The contract, checked: exact keys, numbers in range, patterns that compile and,
    given `cfg`, keywords only under active industries that are not skipped."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    _exact(raw, _TOP, "community_discovery")
    if not isinstance(raw["pipeline_version"], str) or not raw["pipeline_version"].strip():
        raise CommunityConfigError("pipeline_version must be a non-empty string")
    _flag(raw["leave_out_watched"], "leave_out_watched")
    _words(raw["skip_industries"], "skip_industries")
    _num(raw["reddit_daily_requests"], "reddit_daily_requests")
    _num(raw["evidence_max_per_industry"], "evidence_max_per_industry")
    s = _exact(raw["community_search"], _SEARCH, "community_search")
    for k in sorted(_SEARCH):
        _num(s[k], f"community_search.{k}")
    if s["per_minute"] <= 0 or s["pages_per_keyword"] < 1:
        raise CommunityConfigError(
            "community_search.per_minute and pages_per_keyword must be 1 or more"
        )
    r2 = _exact(raw["r2"], _R2, "r2")
    _num(r2["subscriber_floor"], "r2.subscriber_floor")
    _num(r2["very_large_at"], "r2.very_large_at")
    if r2["very_large_at"] <= r2["subscriber_floor"]:
        raise CommunityConfigError("r2.very_large_at must be above r2.subscriber_floor")
    _words(r2["set_aside_types"], "r2.set_aside_types")
    _flag(r2["english_only"], "r2.english_only")
    _words(r2["english_words"], "r2.english_words", allow_empty=False)
    if not isinstance(raw["keywords"], dict) or not raw["keywords"]:
        raise CommunityConfigError("keywords must map each industry to its keywords")
    for ind, kw in raw["keywords"].items():
        _exact(kw, _KW, f"keywords.{ind}")
        _words(kw["industry"], f"keywords.{ind}.industry", allow_empty=False)
        _words(kw["ai_pairs"], f"keywords.{ind}.ai_pairs")
        # 2026-12-21: five keywords went out as "data   science" and the like.
        bad = [w for w in kw["industry"] + kw["ai_pairs"] if w != " ".join(w.split())]
        if bad:
            raise CommunityConfigError(f"keywords.{ind}: extra spaces in {bad}")
        if ind in raw["skip_industries"]:
            raise CommunityConfigError(f"keywords.{ind}: the industry is in skip_industries")
        if cfg is not None and (ind not in cfg.domains or not cfg.domains[ind].active):
            raise CommunityConfigError(
                f"keywords.{ind}: not an active industry of contract/industry_ai.yaml"
            )
    li = _exact(raw["listing"], _LISTING, "listing")
    shares = {"general_min_ai_share", "industry_from_description_min_ai_share"}
    for k in sorted(_LISTING - shares):
        _num(li[k], f"listing.{k}")
    for k in sorted(shares):
        _num(li[k], f"listing.{k}", share=True)
    ind = _exact(raw["industry"], _INDUSTRY, "industry")
    for k in ("min_posts", "min_authors", "min_days"):
        _num(ind[k], f"industry.{k}")
    for k in ("min_top_share", "min_fit_share"):
        _num(ind[k], f"industry.{k}", share=True)
    for k, v in _exact(raw["general_ai"], _GENERAL, "general_ai").items():
        _num(v, f"general_ai.{k}")
    j = _exact(raw["junk"], _JUNK, "junk")
    for k in ("max_junk_share", "max_removed_share", "max_one_voice_share", "max_product_share"):
        _num(j[k], f"junk.{k}", share=True)
    for k in ("min_flagged_posts", "one_voice_min_posts"):
        _num(j[k], f"junk.{k}")
    _words(j["reasons"], "junk.reasons")
    if not isinstance(j["name_patterns"], dict) or not j["name_patterns"]:
        raise CommunityConfigError("junk.name_patterns must map a reason to a pattern")
    for k, p in j["name_patterns"].items():
        try:
            re.compile(p)
        except (re.error, TypeError) as e:
            raise CommunityConfigError(
                f"junk.name_patterns.{k}: {p!r} does not compile: {e}"
            ) from e
    lab = _exact(raw["labels"], _LABELS, "labels")
    _num(lab["question_share_above"], "labels.question_share_above", share=True)
    if not isinstance(lab["name_labels"], dict) or not lab["name_labels"]:
        raise CommunityConfigError("labels.name_labels must map a label to a pattern")
    for k, p in lab["name_labels"].items():
        if k in (UNDER_FLOOR, VERY_LARGE, IN_KEYWORD_CONFIG):
            raise CommunityConfigError(f"labels.name_labels.{k}: a label the code sets")
        try:
            re.compile(p)
        except (re.error, TypeError) as e:
            raise CommunityConfigError(
                f"labels.name_labels.{k}: {p!r} does not compile: {e}"
            ) from e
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
    """Every keyword a run may ask, once: {"keyword", "industries": {industry: kind}},
    kind `industry` (an industry word) or `ai_pair`. A keyword listed under two
    industries is one search recorded for both. No network."""
    out: dict[str, dict] = {}
    for ind, kw in ccfg["keywords"].items():
        for kind, words in (("industry", kw["industry"]), ("ai_pair", kw["ai_pairs"])):
            for w in words:
                row = out.setdefault(w.strip().lower(), {"keyword": w.strip(), "industries": {}})
                row["industries"].setdefault(ind, kind)
    return list(out.values())


def _whole(term: str) -> re.Pattern:
    return re.compile(rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])", re.I)


def _name_words(name: str) -> str:
    """A name read as words: `ClinicianAI` -> `Clinician AI`, `legal_tech` -> `legal tech`."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|[_-]", " ", name or "")


class Matcher:
    """WHOLE-WORD matching of AI terms and each industry's words over a community's
    name, title and public description. Anooj (2026-12-21): a substring match let
    anti-AI and general communities into the first tier."""

    def __init__(self, cfg: Config, ccfg: dict):
        self.ai = [_whole(t) for t in cfg.ai_terms]
        self.industry: dict[str, list[re.Pattern]] = {}
        self.own: dict[str, list[re.Pattern]] = {}
        self.joined: dict[str, list[str]] = {}
        for ind, kw in ccfg["keywords"].items():
            d = cfg.domains[ind]
            words = set(kw["industry"]) | set(d.terms.domain_terms)
            for g in d.groups.values():
                words |= set(g.terms.domain_terms)
            self.industry[ind] = [_whole(w) for w in sorted(words)]
            self.own[ind] = [_whole(w) for w in sorted(set(kw["industry"]))]
            # Run together in a NAME ("TravelAgent" lower-cased to "travelagent"): an
            # own keyword of 5 letters or more, its spaces removed, inside the name.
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

    def names_industry(self, c: dict, industry: str, *, own_only: bool = False) -> bool:
        """Names a word of the industry: any of its words, or with `own_only` only its
        own community-search keywords (`keywords.<industry>.industry`). An own keyword
        run together in the name counts too (r/travelagent for "travel agent"; the
        first comm-3 run, 2026-12-21)."""
        t = self.text(c)
        pats = self.own if own_only else self.industry
        if any(p.search(t) for p in pats.get(industry, ())):
            return True
        name = str(c.get("name") or "").lower()
        return any(j in name for j in self.joined.get(industry, ()))


def community_fields(raw: dict) -> dict:
    """What R2 to R4 read from one `/getSearchSubreddits` result: public community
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


def name_reasons(name: str, ccfg: dict) -> list[str]:
    """`name_<reason>` for each `junk.name_patterns` its name matches."""
    return [
        f"name_{k}"
        for k, p in ccfg["junk"]["name_patterns"].items()
        if re.search(p, name or "", re.I)
    ]


def r2_check(c: dict, ccfg: dict, *, in_keyword_config: bool) -> tuple[list[str], list[str]]:
    """R2: (reasons to set aside, labels) from a community's own fields, no request.
    An unknown field sets nothing aside (rule 6). Under the subscriber floor is a
    label that orders it last, never a reason (Anooj, 2026-12-21)."""
    r2 = ccfg["r2"]
    why = []
    if c.get("subreddit_type") in r2["set_aside_types"]:
        why.append(f"type_{c['subreddit_type']}")
    if c.get("quarantine") is True:
        why.append("quarantined")
    if c.get("over18") is True:
        why.append("adult")
    if r2["english_only"] and not reads_english(c, r2["english_words"]):
        why.append("not_english")
    why += name_reasons(c.get("name"), ccfg)
    labels = []
    if in_keyword_config:
        labels.append(IN_KEYWORD_CONFIG)
    subs = c.get("subscribers")
    if isinstance(subs, int) and subs < r2["subscriber_floor"]:
        labels.append(UNDER_FLOOR)
    if isinstance(subs, int) and subs >= r2["very_large_at"]:
        labels.append(VERY_LARGE)
    name = c.get("name") or ""
    labels += [k for k, p in ccfg["labels"]["name_labels"].items() if re.search(p, name, re.I)]
    return why, labels


def r2_label_names(ccfg: dict) -> set[str]:
    """Every label R2 sets. A row's other labels come from its listing and are kept
    when R2 is read again."""
    return {IN_KEYWORD_CONFIG, UNDER_FLOOR, VERY_LARGE, *ccfg["labels"]["name_labels"]}


def with_r2_labels(old: list[str] | None, r2_labels: list[str], ccfg: dict) -> list[str]:
    """R2's labels now, then the row's listing labels as they were."""
    own = r2_label_names(ccfg)
    return [*r2_labels, *(x for x in (old or []) if x not in own and x not in r2_labels)]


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
    """R3: (tier, industry). `found_for`: industry -> the kind of keyword that found the
    community there (`industry` or `ai_pair`).
      1  an AI term AND a word of an industry that found it; an industry that found it
         only by an AI pair ("AI accounting") must be named by one of its OWN
         keywords, not a broad word of its terms ("automation", "compliance"): on
         2026-12-21 "automation" put 11 general AI communities under Operations
      2  found by an industry word AND naming a word of that industry, no AI term:
         its listing says whether it talks AI. Naming none (r/pcmasterrace found by
         "front desk") is tier 4: 774 of 1,853 tier-2 candidates on 2026-12-21
      3  an AI term, naming no industry that found it: the general AI list
      4  the rest
    The industry is one found by its own keyword first, then by name."""
    ai = m.has_ai(c)
    named = sorted(
        (found_for[i] != "industry", i)
        for i in found_for
        if m.names_industry(c, i, own_only=found_for[i] == "ai_pair")
    )
    if ai and named:
        return 1, named[0][1]
    by_word = sorted(i for i, kind in found_for.items() if kind == "industry")
    if by_word and not ai:
        named_word = [i for i in by_word if m.names_industry(c, i)]
        if named_word:
            return 2, named_word[0]
    if ai:
        return 3, None
    return 4, None


def order_key(row: dict) -> tuple:
    """R3's order inside the listing queue: tier; over the floor first; found by FEWER
    industries first (one found by many industries' searches is a general community:
    the first comm-3 run, 2026-12-21, read r/aisolobusinesses, found by 19 keywords
    of 9 industries, first); then more members. Within a tier, under the floor goes
    after the rest and `very_large` (r/worldnews, 48M) after that: too broad for one
    industry, read last, never dropped."""
    counts = row.get("counts") or {}
    subs = (counts.get("meta") or {}).get("subscribers")
    found_for = ((row.get("found") or {}).get("search") or {}).get("found_for") or {}
    labels = counts.get("labels") or []
    return (
        counts.get("tier") or 4,
        2 if VERY_LARGE in labels else 1 if UNDER_FLOOR in labels else 0,
        len(found_for) or 99,
        -(subs if isinstance(subs, int) else -1),
        row["name"],
    )


# ── evidence from a listing ──────────────────────────────────────────────────────────


def is_ai(r, junk_reasons: set[str]) -> bool:
    """An AI post: the AI sieve found an AI term, and no junk rule dropped it."""
    return bool(r.ai_terms) and not (r.verdict == "dropped" and r.reason in junk_reasons)


ALSO_MATCHES = "also_matches:"


def industries_named(r, text: str, cfg: Config, ccfg: dict) -> list[str]:
    """THE INDUSTRIES A KEPT POST NAMES WELL ENOUGH, as account discovery reads them
    (`discovery.named_industries`): the industries the rules matched (`domains`, and
    the `also_matches:` flags `label` sets when no finding query hinted one), each
    passing AI Watch's filing rule (`rules._filed_by_terms`: at least
    `run.term_filing_min_terms` different terms of it, one near an AI term).

    NOT `domains` ALONE (2026-12-18, the first live run, stopped after 13 searches):
    these posts carry no finding query's hint and no watch key, so `label` confirms no
    domain and every search showed "industry 0" beside 7-21 AI posts."""
    from collect.industry_ai.rules import _filed_by_terms

    skip = set(ccfg["skip_industries"])
    found = set(r.domains) | {f[len(ALSO_MATCHES) :] for f in r.flags if f.startswith(ALSO_MATCHES)}
    terms = getattr(r, "matched_terms", None) or {}
    return sorted(
        d
        for d in found
        if d in cfg.domains
        and cfg.domains[d].active
        and d not in skip
        and isinstance(terms.get(d), dict)
        and _filed_by_terms(text, terms[d], cfg)
    )


def evidence_of(items: list, results: dict, ccfg: dict, cfg: Config) -> dict:
    """One listing's evidence: {"ai": [[id, author hash, day]...], "industries":
    {industry: [[id, author hash, day]...]}}. An industry post is a kept post naming
    that industry well enough (`industries_named`)."""
    junk = set(ccfg["junk"]["reasons"])
    out: dict = {"ai": [], "industries": {}}
    for it in items:
        r = results.get(it.id)
        if r is None or not is_ai(r, junk):
            continue
        row = [
            it.id,
            author_hash(it.author_id),
            it.created_at.date().isoformat() if it.created_at else None,
        ]
        out["ai"].append(row)
        if r.verdict == "kept":
            for d in industries_named(r, it.text, cfg, ccfg):
                out["industries"].setdefault(d, []).append(row)
    return out


def merge_found(old: dict | None, new: dict, cap: int) -> dict:
    """Stored evidence with a listing's added: no post twice, the newest `cap` per list."""
    old = old or {}

    def merge(a, b):
        seen, rows = set(), []
        for row in [*(a or []), *(b or [])]:
            if row[0] not in seen:
                seen.add(row[0])
                rows.append(row)
        rows.sort(key=lambda r: r[2] or "", reverse=True)
        return rows[: int(cap)]

    inds = dict(old.get("industries") or {})
    for d, rows in (new.get("industries") or {}).items():
        inds[d] = merge(inds.get(d), rows)
    return {"ai": merge(old.get("ai"), new.get("ai")), "industries": inds}


def _share(n: int, d: int) -> float:
    return round(n / d, 3) if d else 0.0


def evidence_counts(found: dict | None) -> dict:
    found = found or {}
    ai = found.get("ai") or []
    inds = found.get("industries") or {}
    named = {row[0] for rows in inds.values() for row in rows}
    top, rows = max(inds.items(), key=lambda kv: (len(kv[1]), kv[0])) if inds else (None, [])
    return {
        "ai_posts": len(ai),
        "ai_authors": len({r[1] for r in ai if r[1]}),
        "industry_posts": len(named),
        "by_industry": {k: len(v) for k, v in sorted(inds.items(), key=lambda kv: -len(kv[1]))},
        "top_industry": top,
        "top_posts": len(rows),
        "top_authors": len({r[1] for r in rows if r[1]}),
        "top_days": len({r[2] for r in rows if r[2]}),
        "top_share": _share(len(rows), len(named)),
        "fit_share": _share(len(rows), len(ai)),
    }


def industry_short(ev: dict, ccfg: dict) -> list[str]:
    ind = ccfg["industry"]
    short = []
    if ev["top_posts"] < ind["min_posts"]:
        short.append("few_industry_posts")
    if ev["top_authors"] < ind["min_authors"]:
        short.append("few_industry_authors")
    if ev["top_days"] < ind["min_days"]:
        short.append("few_industry_days")
    if ev["industry_posts"] and ev["top_share"] < ind["min_top_share"]:
        short.append("no_one_industry")
    if ev["top_posts"] and ev["fit_share"] < ind["min_fit_share"]:
        short.append("weak_industry_fit")
    return short


def general_ok(ev: dict, ccfg: dict) -> bool:
    g = ccfg["general_ai"]
    return ev["ai_posts"] >= g["min_ai_posts"] and ev["ai_authors"] >= g["min_authors"]


def listing_counts(items: list, results: dict, ccfg: dict) -> dict:
    """A community's own newest posts, which no search chose: activity, AI share, junk,
    removed, one-voice, product and question shares."""
    j = ccfg["junk"]
    junk_reasons = set(j["reasons"])
    n = len(items)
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
    authors = Counter(it.author_id for it in items if it.author_id)
    top3 = sum(c for _, c in authors.most_common(3))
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
        "ai_posts": len(ai),
        "ai_share": _share(len(ai), n),
        "junk_posts": junk,
        "junk_share": _share(junk, n),
        "removed_posts": removed,
        "removed_share": _share(removed, n),
        "one_voice_share": _share(top3, n),
        "product_posts": products,
        "product_share": _share(products, len(kept)),
        "question_share": _share(questions, len(kept)),
    }


def classify(
    name: str,
    ev: dict,
    lc: dict,
    ccfg: dict,
    *,
    ai_in_description: bool = False,
    tier_industry: str | None = None,
) -> tuple[str, str | None, str | None, list[str], list[str]]:
    """R4: (status, list, industry, reasons, labels) after a listing read.

    After the junk and activity checks, in order:
      1. its listing passes the industry bars: the industry list, its top industry;
      2. tier 1 (`tier_industry`) with AI at least
         `listing.industry_from_description_min_ai_share` of its listing: that
         industry's list, labelled `industry_from_description`;
      3. it passes the general bars: the general AI list;
      4. its description names AI and its listing has an AI post: the general AI list,
         labelled `ai_in_description_only` (never the industry list since 2026-12-21:
         r/moroccopreneur reached it at 12% AI posts);
      5. else set aside, with the bars it fell short of."""
    j, li = ccfg["junk"], ccfg["listing"]
    why = name_reasons(name, ccfg)
    if lc["junk_posts"] >= j["min_flagged_posts"] and lc["junk_share"] > j["max_junk_share"]:
        why.append("junk_share")
    if (
        lc["removed_posts"] >= j["min_flagged_posts"]
        and lc["removed_share"] > j["max_removed_share"]
    ):
        why.append("removed_share")
    if lc["posts"] >= j["one_voice_min_posts"] and lc["one_voice_share"] > j["max_one_voice_share"]:
        why.append("one_voice")
    if (
        lc["product_posts"] >= j["min_flagged_posts"]
        and lc["product_share"] > j["max_product_share"]
    ):
        why.append("product_showcase")
    if lc["posts"] < li["min_posts"]:
        why.append("too_quiet")
    elif lc["posts_per_week"] < li["min_posts_per_week"]:
        why.append("inactive")
    labels = (
        ["mostly_questions"]
        if lc["question_share"] > ccfg["labels"]["question_share_above"]
        else []
    )
    if why:
        return "set_aside", None, None, why, labels
    short = industry_short(ev, ccfg)
    if not short and lc["ai_posts"] >= li["min_ai_posts"]:
        return "to_review", "industry", ev["top_industry"], [], labels
    if tier_industry and lc["ai_share"] >= li["industry_from_description_min_ai_share"]:
        return "to_review", "industry", tier_industry, [], [*labels, INDUSTRY_FROM_DESCRIPTION]
    if general_ok(ev, ccfg) and lc["ai_share"] >= li["general_min_ai_share"]:
        return "to_review", "general_ai", None, [], labels
    # The label needs AI in the listing too (`listing.min_ai_posts`): on 2026-12-21
    # r/marketinghelp went to To review on its description alone, 0 AI posts of 25.
    if ai_in_description and lc["ai_posts"] >= li["min_ai_posts"]:
        return "to_review", "general_ai", None, [], [*labels, AI_IN_DESCRIPTION_ONLY]
    return "set_aside", None, None, short or ["no_ai_in_listing"], labels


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
    cfg: Config, *, rows, contract, store, client_factory, since: datetime, listing_pages: int
):
    """AI Watch's Reddit runner: its constructor passes the terms gate for the Reddit
    source and builds the RapidAPI client, which the community search uses too.
    A listing's page count comes from THIS contract (`listing.pages`)."""
    from collect.adapters import reddit
    from collect.industry_ai import harvest as hv

    class CommunityReddit(hv._Reddit):
        def cost(self, query):
            return int(listing_pages)

        def run(self, query):
            if not query.startswith("r/"):
                raise ValueError("the community branch reads only listings through run()")
            run = self.h.list_subreddit(query[2:], pages=int(listing_pages))
            q = {k: getattr(run, k, None) for k in ("quota_limit", "quota_remaining")}
            if any(v is not None for v in q.values()):
                self.quota = q
            return (
                [hv._reddit_item(p) for p in run.posts],
                max(run.pages_fetched, 1),
                (f"truncated: {run.truncated_by}" if run.truncated_by else ""),
                hv.failure_of(run),
                hv.provider_failed(run),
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
    """AI Watch's post rules, as AI Watch runs them (no AI-term-alone filing)."""
    from collect.industry_ai.pipeline import evaluate as ev

    results, _ = ev(items, cfg, since=since, is_bot=is_bot, now=now)
    return results


def listing_since(now: datetime) -> datetime:
    """A listing is read whole: its posts are judged however old (its span is the
    activity measure), so the window is a year back."""
    return now - timedelta(days=365)


def now_utc() -> datetime:
    return datetime.now(UTC)
