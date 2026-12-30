"""ACCOUNT DISCOVERY (PROPOSED, feat/iai-account-discovery, Parvathi; rebuilt 2026-12-16).

Keyword searches on X and Bluesky find POSTS; their AUTHORS are candidate accounts
that post their own use of AI in an industry. Pure code: no database and no model
here. scripts/run_account_discovery.py runs it and stores what it returns; the account
model is judge/industry_ai/discovery_judge.py.

THE STEPS (contract/account_discovery.yaml; plan ai-watch-account-discovery-plan.md §4):
  1  the board's own post rules (`pipeline.evaluate`) over what a search returned
  2  junk an account shows in the search results (`search_junk`), and the found posts'
     own engagement (`post_engagement`, disc-6): an author whose posts all fall short
     is held back
  3  the lookup queue's order (`queue_order`)
  4  each queued account's own recent posts and profile (`lookup`)
  5  account-level junk over its own posts (`account_counts`)
  6  enough to read: counts only (`enough`), with one main industry (`industry_ok`)
  7  which posts the model reads, numbered (`judge_posts`)

WHAT CODE DOES NOT DO: judge whether a post is "real work". On the hand-labelled pool
of 2026-12-04 code's test found at most 4 of the 13 real application posts, so no step
here uses one. NEVER: a stored post, a read of the stored backlog, a score.
A value that could not be read is unknown (None), never a pass and never a fail
(rule 6); every threshold comes from the contract, with no default here (rule 12).
"""

from __future__ import annotations

import dataclasses
import json
import random
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

from collect.industry_ai.config import MAX_QUERY_CHARS, Config
from collect.industry_ai.rules import review_flags

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "contract" / "account_discovery.yaml"

PLATFORMS = ("x", "bluesky")
#: Search arms, in the order a platform runs them: the first-person arms first.
ARMS = ("x_voice", "x", "bluesky_voice", "bluesky")
FIRST_PERSON_ARMS = ("x_voice", "bluesky_voice")
#: Query keys this module gives the posts it fetches (never `iai:` or `watch:`, so the
#: board's rules treat them as keyword-found).
SEARCH_KEY = "disc:"
LOOKUP_KEY = "disc:lookup:"

#: Drop reasons of the board's rules that mean selling, hiring, the bot list, a repeat.
SELL_REASONS = frozenset({"signup_ad", "promo", "spam"})
HIRING_REASON = "hiring"
BOT_REASON = "bot"
COPY_REASONS = frozenset({"repeat_post", "copied_post", "near_duplicate"})
#: The board's author cluster: one account's kept posts leading to one product.
CLUSTER_FLAGS = ("cluster_lead", "cluster_of:")
#: The flag `pipeline.evaluate` sets on a post kept on its AI term alone, filed under
#: the industries its search guessed. Such a post NAMES NO INDUSTRY.
BY_HINT_FLAG = "on_topic_by_account"
FIRST_PERSON_FLAG = "voice_first_hand"

#: Every reason a step can give, by step (`iai_set_aside.step`). `junk` reasons drop
#: an account for good; the others are looked at again (`lookup.recheck_days`).
JUNK_REASONS = ("bot_listed", "selling", "hiring", "copying", "link_only", "filler",
                "listicle", "non_english", "automation", "posts_flood", "brand_account",
                "one_product")
ENOUGH_REASONS = ("too_few_own_posts", "too_few_ai_posts", "few_industry_posts",
                  "few_followers", "few_posts", "low_engagement")
#: Step `search`: an author whose kept posts were judged and none was engaged
#: (`search.post_engagement`). Set aside with no wait, never for good.
POST_ENGAGEMENT_REASON = "low_post_engagement"
LOOKUP_REASONS = ("lookup_failed",)
#: Labels: shown to the person and told to the model. Never a drop.
LABELS = ("news_account", "follow_farm", "selling_bio", "faceless", "emerging", "cut_off",
          "mostly_replies", "same_pattern", "ai_business")

#: Bluesky's getProfiles takes at most this many accounts a request.
PROFILES_PER_REQUEST = 25
#: The lookup prints its progress every this many accounts (a log setting, not a
#: threshold: it decides nothing).
LOOKUP_PROGRESS_EVERY = 25

_TOP = {"pipeline_version", "search", "junk", "labels", "lookup", "enough", "judge",
        "audit", "retention"}
_SEARCH = {"window_days", "window_overlap_hours", "x_pages", "x_ai_words", "max_requests",
           "x_daily_requests", "x_min_seconds", "x_cooldown_after_429_seconds",
           "stop_after_failures", "stop_probes", "stop_probe_wait_seconds",
           "voice_templates", "post_engagement",
           "bluesky_voice_phrases", "bluesky_exclude", "bluesky_only", "domains"}
_JUNK = {"min_posts", "min_flagged_posts", "selling_above", "hiring_above",
         "copying_above", "link_only_above",
         "filler_above", "bait_above", "non_english_above", "max_posts_one_day",
         "max_posts_per_day", "rate_min_posts", "bait_patterns", "brand"}
_BRAND = {"bio_patterns", "we_pattern", "i_pattern", "we_share_above", "min_voiced"}
_LABELS = {"news_above", "follow_farm_min_following", "follow_farm_max_ratio",
           "faceless_min_digits", "emerging_account_days", "min_own_share",
           "pattern_min_posts", "pattern_share", "selling_bio_patterns"}
_LOOKUP = {"max_accounts", "random_share", "signal_only", "x_pages", "bluesky_pages",
           "lookback_days",
           "max_failures", "recheck_days", "low_rating_recheck_days", "repeat_days"}
_ENOUGH = {"min_own_posts", "min_ai_posts", "min_industry_posts", "role_industry_posts",
           "audience", "role_words", "ai_business", "ai_experts"}
_AI_EXPERTS = {"followers_at_least", "engagement_at_least", "ai_posts_at_least",
               "ai_share_at_least", "selling_share_at_most"}
_AI_BUSINESS = {"cashtags", "min_terms", "account_share", "terms"}
_AUDIENCE = {"followers_under", "posts_under", "engagement_at_most",
             "industry_engagement_at_most"}
#: What the model may name instead of an industry (disc-6).
GENERAL_AI = "general_ai"
_JUDGE = {"enabled", "model", "model_suffixes", "endpoint", "daily_budget_usd", "max_calls",
          "ai_posts", "sample_posts", "max_chars", "evidence_posts", "evidence_chars",
          "keep_min_rating", "max_asks", "timeout_seconds", "stop_after_failures",
          "max_minutes", "self_promo_share", "general_max_rating", "instructions",
          "definition", "rating_scale", "standards", "kinds", "categories",
          "reasoning_effort", "capped_categories", "capped_max_rating", "provider",
          "unmet_rating", "nothing_listed_rating", "rated_list_min"}
_RETENTION = {"candidate_days", "set_aside_days"}


class DiscoveryConfigError(ValueError):
    """contract/account_discovery.yaml is missing a key, names an unknown one, or
    holds a wrong value. Nothing has a default (rule 12)."""


def _exact(block: Any, keys: set[str], where: str) -> dict:
    if not isinstance(block, dict):
        raise DiscoveryConfigError(f"{where} must be a mapping")
    if set(block) != keys:
        raise DiscoveryConfigError(f"{where}: missing {sorted(keys - set(block))}, "
                                   f"unknown {sorted(set(block) - keys)}")
    return block


def _num(v: Any, where: str, *, whole: bool = False, share: bool = False,
         zero: bool = False) -> float:
    ok = not isinstance(v, bool) and isinstance(v, int if whole else (int, float))
    if not ok or v < 0 or (v == 0 and not zero):
        raise DiscoveryConfigError(
            f"{where} must be a {'whole ' if whole else ''}number "
            f"{'of 0 or more' if zero else 'over 0'}")
    if share and v > 1:
        raise DiscoveryConfigError(f"{where} must be a share, at most 1")
    return v


def _patterns(v: Any, where: str) -> None:
    if not isinstance(v, list) or not v:
        raise DiscoveryConfigError(f"{where} must be a non-empty list of patterns")
    for x in v:
        try:
            re.compile(x)
        except (re.error, TypeError) as e:
            raise DiscoveryConfigError(f"{where}: not a pattern: {x!r} ({e})") from e


def _texts(v: Any, where: str, *, empty_ok: bool = False) -> None:
    if not isinstance(v, list) or (not v and not empty_ok) or not all(
            isinstance(x, str) and x.strip() for x in v):
        raise DiscoveryConfigError(f"{where} must be a list of texts")


def load(cfg: Config, path: Path | None = None) -> dict[str, Any]:
    """The discovery contract, checked against the board's own (`cfg`)."""
    raw = yaml.safe_load((path or CONTRACT).read_text(encoding="utf-8"))
    _exact(raw, _TOP, "account_discovery.yaml")
    if not isinstance(raw["pipeline_version"], str) or not raw["pipeline_version"].strip():
        raise DiscoveryConfigError("pipeline_version must be a non-empty string")

    s = _exact(raw["search"], _SEARCH, "search")
    for k in ("window_days", "x_pages", "x_daily_requests", "stop_after_failures"):
        _num(s[k], f"search.{k}", whole=True)
    _num(s["window_overlap_hours"], "search.window_overlap_hours", zero=True)
    for k in ("x_min_seconds", "x_cooldown_after_429_seconds", "stop_probe_wait_seconds"):
        _num(s[k], f"search.{k}", zero=True)
    _num(s["stop_probes"], "search.stop_probes", whole=True, zero=True)
    if not isinstance(s["x_ai_words"], str) or not s["x_ai_words"].strip():
        raise DiscoveryConfigError("search.x_ai_words must be a non-empty string")
    _exact(s["max_requests"], set(ARMS), "search.max_requests")
    for arm in ARMS:
        # 0 switches an arm off (`plan` makes none of its searches).
        _num(s["max_requests"][arm], f"search.max_requests.{arm}", whole=True, zero=True)
    _texts(s["voice_templates"], "search.voice_templates")
    if not all("{ai}" in t and "{terms}" in t for t in s["voice_templates"]):
        raise DiscoveryConfigError("search.voice_templates must hold {ai} and {terms}")
    _texts(s["bluesky_voice_phrases"], "search.bluesky_voice_phrases")
    _texts(s["bluesky_exclude"], "search.bluesky_exclude", empty_ok=True)
    if not isinstance(s["bluesky_only"], dict):
        raise DiscoveryConfigError("search.bluesky_only must be a mapping")
    if not isinstance(s["domains"], dict) or not s["domains"]:
        raise DiscoveryConfigError("search.domains must name at least one industry")
    active = set(cfg.active_domains)
    suffix = cfg.query_suffix.get("x", "")
    for d, q in s["domains"].items():
        if d not in active:
            raise DiscoveryConfigError(f"search.domains.{d} is not an active domain of "
                                       "contract/industry_ai.yaml")
        _exact(q, {"x", "x_explore"}, f"search.domains.{d}")
        for part in ("x", "x_explore"):
            _texts(q[part], f"search.domains.{d}.{part}", empty_ok=True)
        if not q["x"] and not q["x_explore"]:
            raise DiscoveryConfigError(f"search.domains.{d} has no X query")
        for x in (*q["x"], *q["x_explore"]):
            full = " ".join(p for p in (x, s["x_ai_words"], suffix) if p)
            if len(full) + X_DATES_CHARS > MAX_QUERY_CHARS:
                raise DiscoveryConfigError(
                    f"search.domains.{d}: {len(full) + X_DATES_CHARS} characters with the "
                    f"AI words, the X suffix and the dates, over X's {MAX_QUERY_CHARS}: "
                    f"{x[:60]!r}")
        for t in s["voice_templates"]:
            full = f"{voice_query(t, s, q)} {suffix}".strip()
            if len(full) + X_DATES_CHARS > MAX_QUERY_CHARS:
                raise DiscoveryConfigError(
                    f"search.voice_templates: {len(full) + X_DATES_CHARS} characters for "
                    f"{d} with the dates, over X's {MAX_QUERY_CHARS}: {t[:50]!r}")
    for d, qs in s["bluesky_only"].items():
        if d not in s["domains"]:
            raise DiscoveryConfigError(f"search.bluesky_only.{d} is not a discovery industry")
        _texts(qs, f"search.bluesky_only.{d}")
    pe = _exact(s["post_engagement"], {"min_age_hours", "at_least"}, "search.post_engagement")
    _num(pe["min_age_hours"], "search.post_engagement.min_age_hours", zero=True)
    _exact(pe["at_least"], set(PLATFORMS), "search.post_engagement.at_least")
    for p in PLATFORMS:
        _num(pe["at_least"][p], f"search.post_engagement.at_least.{p}", zero=True)

    j = _exact(raw["junk"], _JUNK, "junk")
    for k in ("min_posts", "min_flagged_posts", "max_posts_one_day", "max_posts_per_day",
              "rate_min_posts"):
        _num(j[k], f"junk.{k}", whole=True)
    for k in ("selling_above", "hiring_above", "copying_above", "link_only_above",
              "filler_above", "bait_above", "non_english_above"):
        _num(j[k], f"junk.{k}", share=True)
    _patterns(j["bait_patterns"], "junk.bait_patterns")
    br = _exact(j["brand"], _BRAND, "junk.brand")
    _patterns(br["bio_patterns"], "junk.brand.bio_patterns")
    _patterns([br["we_pattern"]], "junk.brand.we_pattern")
    _patterns([br["i_pattern"]], "junk.brand.i_pattern")
    _num(br["we_share_above"], "junk.brand.we_share_above", share=True)
    _num(br["min_voiced"], "junk.brand.min_voiced", whole=True)

    lb = _exact(raw["labels"], _LABELS, "labels")
    for k in ("follow_farm_min_following", "faceless_min_digits", "emerging_account_days",
              "pattern_min_posts"):
        _num(lb[k], f"labels.{k}", whole=True)
    for k in ("news_above", "follow_farm_max_ratio", "min_own_share", "pattern_share"):
        _num(lb[k], f"labels.{k}", share=True)
    _patterns(lb["selling_bio_patterns"], "labels.selling_bio_patterns")

    lk = _exact(raw["lookup"], _LOOKUP, "lookup")
    _exact(lk["max_accounts"], set(PLATFORMS), "lookup.max_accounts")
    _exact(lk["signal_only"], set(PLATFORMS), "lookup.signal_only")
    for p in PLATFORMS:
        if not isinstance(lk["signal_only"][p], bool):
            raise DiscoveryConfigError(f"lookup.signal_only.{p} must be true or false")
    for p in PLATFORMS:
        _num(lk["max_accounts"][p], f"lookup.max_accounts.{p}", whole=True)
    for k in ("x_pages", "bluesky_pages", "lookback_days", "max_failures", "recheck_days",
              "low_rating_recheck_days", "repeat_days"):
        _num(lk[k], f"lookup.{k}", whole=True)
    _num(lk["random_share"], "lookup.random_share", share=True, zero=True)

    en = _exact(raw["enough"], _ENOUGH, "enough")
    _exact(en["min_own_posts"], set(PLATFORMS), "enough.min_own_posts")
    for p in PLATFORMS:
        _num(en["min_own_posts"][p], f"enough.min_own_posts.{p}", whole=True)
    _num(en["min_ai_posts"], "enough.min_ai_posts", whole=True)
    _num(en["min_industry_posts"], "enough.min_industry_posts", whole=True)
    _num(en["role_industry_posts"], "enough.role_industry_posts", whole=True)
    if int(en["role_industry_posts"]) > int(en["min_industry_posts"]):
        raise DiscoveryConfigError("enough.role_industry_posts cannot be over "
                                   "enough.min_industry_posts")
    _exact(en["audience"], set(PLATFORMS), "enough.audience")
    for p in PLATFORMS:
        au = _exact(en["audience"][p], _AUDIENCE, f"enough.audience.{p}")
        _num(au["followers_under"], f"enough.audience.{p}.followers_under", whole=True)
        _num(au["posts_under"], f"enough.audience.{p}.posts_under", whole=True)
        for k in ("engagement_at_most", "industry_engagement_at_most"):
            _num(au[k], f"enough.audience.{p}.{k}", zero=True)
    if not isinstance(en["role_words"], dict) or set(en["role_words"]) != set(s["domains"]):
        raise DiscoveryConfigError("enough.role_words must list every discovery industry "
                                   "and no other")
    for d, words in en["role_words"].items():
        _texts(words, f"enough.role_words.{d}")
    ab = _exact(en["ai_business"], _AI_BUSINESS, "enough.ai_business")
    if not isinstance(ab["cashtags"], bool):
        raise DiscoveryConfigError("enough.ai_business.cashtags must be true or false")
    _num(ab["min_terms"], "enough.ai_business.min_terms", whole=True)
    _num(ab["account_share"], "enough.ai_business.account_share", share=True)
    _texts(ab["terms"], "enough.ai_business.terms")
    ae = _exact(en["ai_experts"], {"enabled", *PLATFORMS}, "enough.ai_experts")
    if not isinstance(ae["enabled"], bool):
        raise DiscoveryConfigError("enough.ai_experts.enabled must be true or false")
    for p in PLATFORMS:
        v = _exact(ae[p], _AI_EXPERTS, f"enough.ai_experts.{p}")
        _num(v["followers_at_least"], f"enough.ai_experts.{p}.followers_at_least",
             whole=True)
        _num(v["engagement_at_least"], f"enough.ai_experts.{p}.engagement_at_least")
        _num(v["ai_posts_at_least"], f"enough.ai_experts.{p}.ai_posts_at_least",
             whole=True)
        _num(v["ai_share_at_least"], f"enough.ai_experts.{p}.ai_share_at_least",
             share=True)
        _num(v["selling_share_at_most"], f"enough.ai_experts.{p}.selling_share_at_most",
             share=True, zero=True)

    jd = _exact(raw["judge"], _JUDGE, "judge")
    if not isinstance(jd["enabled"], bool):
        raise DiscoveryConfigError("judge.enabled must be true or false")
    for k in ("model", "endpoint", "instructions", "definition"):
        if not isinstance(jd[k], str) or not jd[k].strip():
            raise DiscoveryConfigError(f"judge.{k} must be text")
    _texts(jd["model_suffixes"], "judge.model_suffixes", empty_ok=True)
    _num(jd["daily_budget_usd"], "judge.daily_budget_usd")
    if jd["reasoning_effort"] not in ("xhigh", "high", "none"):
        raise DiscoveryConfigError("judge.reasoning_effort must be xhigh, high or none "
                                   f"(the model's own list), got {jd['reasoning_effort']!r}")
    pv = jd["provider"]
    if (not isinstance(pv, dict) or set(pv) != {"order", "ignore", "allow_fallbacks"}
            or not isinstance(pv["allow_fallbacks"], bool)):
        raise DiscoveryConfigError("judge.provider must have exactly `order` (a list of "
                                   "providers), `ignore` (a list, may be empty) and "
                                   "`allow_fallbacks` (true or false)")
    _texts(pv["order"], "judge.provider.order")
    _texts(pv["ignore"], "judge.provider.ignore", empty_ok=True)
    if set(pv["order"]) & set(pv["ignore"]):
        raise DiscoveryConfigError("judge.provider names a provider in both `order` and "
                                   "`ignore`")
    _num(jd["self_promo_share"], "judge.self_promo_share", share=True)
    for k in ("max_calls", "ai_posts", "max_chars", "evidence_posts", "evidence_chars",
              "keep_min_rating", "max_asks", "timeout_seconds", "stop_after_failures",
              "max_minutes"):
        _num(jd[k], f"judge.{k}", whole=True)
    _num(jd["sample_posts"], "judge.sample_posts", whole=True, zero=True)
    if int(jd["ai_posts"]) < int(en["min_ai_posts"]):
        raise DiscoveryConfigError("judge.ai_posts cannot be under enough.min_ai_posts")
    if sorted(jd["rating_scale"]) != [1, 2, 3, 4, 5] or not all(
            isinstance(v, str) and v.strip() for v in jd["rating_scale"].values()):
        raise DiscoveryConfigError("judge.rating_scale must describe each rating 1 to 5")
    if not 2 <= int(jd["keep_min_rating"]) <= 5:
        raise DiscoveryConfigError("judge.keep_min_rating must be a rating 2 to 5")
    for k in ("general_max_rating", "capped_max_rating", "unmet_rating",
              "nothing_listed_rating", "rated_list_min"):
        if not isinstance(jd[k], int) or isinstance(jd[k], bool) or not 1 <= jd[k] <= 5:
            raise DiscoveryConfigError(f"judge.{k} must be a rating 1 to 5")
    # A typo here would send accounts that met no standard to To review (#854 review).
    for k in ("unmet_rating", "nothing_listed_rating"):
        if jd[k] >= int(jd["keep_min_rating"]):
            raise DiscoveryConfigError(f"judge.{k} must be under judge.keep_min_rating")
    _texts(jd["kinds"], "judge.kinds")
    if not all(re.fullmatch(r"[a-z_]+", k) for k in jd["kinds"]):
        raise DiscoveryConfigError("judge.kinds must be lower-case names")
    if GENERAL_AI in s["domains"]:
        raise DiscoveryConfigError(f"{GENERAL_AI} is the model's answer for no industry, "
                                   "never an industry's key")
    st = jd["standards"]
    if not isinstance(st, dict) or sorted(st) != [3, 4, 5]:
        raise DiscoveryConfigError("judge.standards must hold the ratings 3, 4 and 5")
    for r, v in st.items():
        _exact(v, {"min_posts", "min_share"}, f"judge.standards.{r}")
        _num(v["min_posts"], f"judge.standards.{r}.min_posts", whole=True)
        _num(v["min_share"], f"judge.standards.{r}.min_share", share=True, zero=True)
    if not (st[5]["min_posts"] >= st[4]["min_posts"] >= st[3]["min_posts"]
            and st[5]["min_share"] >= st[4]["min_share"] >= st[3]["min_share"]):
        raise DiscoveryConfigError("judge.standards must not ask less of a higher rating")
    if not isinstance(jd["categories"], dict) or len(jd["categories"]) < 2 or not all(
            isinstance(k, str) and re.fullmatch(r"[a-z_]+", k) and isinstance(v, str)
            and v.strip() for k, v in jd["categories"].items()):
        raise DiscoveryConfigError("judge.categories must name at least two categories")
    if not isinstance(jd["capped_categories"], list) or not set(
            jd["capped_categories"]) <= set(jd["categories"]):
        raise DiscoveryConfigError("judge.capped_categories must be categories on "
                                   "judge.categories")

    _exact(raw["audit"], {"per_step"}, "audit")
    _num(raw["audit"]["per_step"], "audit.per_step", whole=True)
    r = _exact(raw["retention"], _RETENTION, "retention")
    for k in _RETENTION:
        _num(r[k], f"retention.{k}", whole=True)
    return raw


# ── the plan: which searches a run makes ─────────────────────────────────────────────


@dataclass(frozen=True)
class Planned:
    domain: str
    arm: str        # one of ARMS
    platform: str   # x | bluesky
    query: str      # as sent, before the board's X suffix

    @property
    def key(self) -> str:
        return f"{SEARCH_KEY}{self.domain}:{self.arm}:{self.query}"

    @property
    def first_person(self) -> bool:
        return self.arm in FIRST_PERSON_ARMS


def voice_query(template: str, s: dict, q: dict) -> str:
    """One first-person X query: the template with the AI words and the industry's
    SHORTEST X query (the one that leaves the most room under X's limit)."""
    terms = min([*q["x"], *q["x_explore"]], key=len)
    return template.replace("{ai}", s["x_ai_words"]).replace("{terms}", terms)


def plan(dcfg: dict, cfg: Config, *, platforms: tuple[str, ...] = PLATFORMS) -> list[Planned]:
    """Every search a run would make, industry by industry. No network."""
    s = dcfg["search"]
    out: list[Planned] = []
    excluded = {q.lower() for q in s["bluesky_exclude"]}
    on = {arm for arm in ARMS if int(s["max_requests"][arm]) > 0}   # 0 = switched off
    for d, q in s["domains"].items():
        if "x" in platforms:
            out += [Planned(d, "x_voice", "x", voice_query(t, s, q))
                    for t in s["voice_templates"] if "x_voice" in on]
            out += [Planned(d, "x", "x", f"{x} {s['x_ai_words']}")
                    for x in (*q["x"], *q["x_explore"]) if "x" in on]
        if "bluesky" in platforms:
            if d in s["bluesky_only"]:
                bq = list(s["bluesky_only"][d])
            else:
                dom = cfg.domains[d]
                bq = list(dom.terms.queries["bluesky"]["search"])
                for g in dom.groups.values():
                    bq += list(g.terms.queries["bluesky"]["search"])
            kept, seen = [], set()
            for x in bq:
                if x.lower() not in excluded and x.lower() not in seen:
                    seen.add(x.lower())
                    kept.append(x)
            # Bluesky search has no OR: each first-person phrase is its own search,
            # with the industry's first Bluesky term.
            if kept and "bluesky_voice" in on:
                out += [Planned(d, "bluesky_voice", "bluesky", f"{ph} {kept[0]}")
                        for ph in s["bluesky_voice_phrases"]]
            if "bluesky" in on:
                out += [Planned(d, "bluesky", "bluesky", x) for x in kept]
    return out


def in_turn(planned: list[Planned], last_ok: dict[str, datetime]) -> list[Planned]:
    """One arm's searches in the order a run asks them: within an industry, the query
    that last ANSWERED longest ago first (never answered: first of all), then an
    industry at a time in turn. So a cap that leaves queries out leaves out the ones
    asked most recently, and the next run starts with what this one could not ask."""
    never = datetime.min.replace(tzinfo=UTC)
    by: dict[str, list[Planned]] = {}
    for p in planned:
        by.setdefault(p.domain, []).append(p)
    lists = [sorted(x, key=lambda p: last_ok.get(p.key, never)) for x in by.values()]
    return [x[i] for i in range(max((len(x) for x in lists), default=0))
            for x in lists if i < len(x)]


def since_for(key: str, last_ok: dict[str, datetime], dcfg: dict, now: datetime) -> datetime:
    """Where a query's window starts: where it last answered less the overlap, never
    further back than `search.window_days`. A query that failed or was not asked keeps
    its older start, so the posts it missed are asked for next time."""
    s = dcfg["search"]
    floor = now - timedelta(days=int(s["window_days"]))
    at = last_ok.get(key)
    if at is None:
        return floor
    return max(floor, at - timedelta(hours=float(s["window_overlap_hours"])))


# ── nothing kept: the store the adapters are given ───────────────────────────────────


class DiscardStore:
    """THE RAW STORE THE ADAPTERS ARE GIVEN: IT KEEPS NOTHING. The X and Bluesky
    adapters save every page they read; discovery stores no post, the local disk
    included. Answers `put` as the raw store does, and writes nothing."""

    def put(self, data, *, namespace=None):
        import hashlib

        from collect.rawstore import StoredPayload

        raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
        digest = hashlib.sha256(raw).hexdigest()
        return StoredPayload(ref=f"discarded:{digest}", content_hash=digest, size=len(raw),
                             already_present=False)


# ── reading an author out of a provider's answer ─────────────────────────────────────


def _int(v: Any) -> int | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, str) and v.isdigit():
        return int(v)
    return None


def _first(*vals):
    """The first value that is present; None when none is (never a made-up 0)."""
    return next((v for v in vals if v is not None), None)


def _x_user(payload: Any) -> dict:
    try:
        res = json.loads(payload) if isinstance(payload, str) else (payload or {})
        # A post X shows with a visibility note comes wrapped: {"tweet": {...}}.
        if "core" not in res and isinstance(res.get("tweet"), dict):
            res = res["tweet"]
        user = ((res.get("core") or {}).get("user_results") or {}).get("result") or {}
    except (TypeError, ValueError, AttributeError):
        return {}
    return user if isinstance(user, dict) else {}


def x_account_created(payload: Any) -> datetime | None:
    """When an X account was made, from a post's own payload. None when the payload
    does not carry it: never guessed (rule 6)."""
    user = _x_user(payload)
    core = user.get("core") or {}
    try:
        ms = core.get("created_at_ms")
        if _int(ms) is not None:
            return datetime.fromtimestamp(int(ms) / 1000, tz=UTC)
        raw = core.get("created_at") or (user.get("legacy") or {}).get("created_at")
        return datetime.strptime(raw, "%a %b %d %H:%M:%S %z %Y") if raw else None
    except (TypeError, ValueError, AttributeError, OSError):
        return None


def x_profile(payload: Any) -> dict | None:
    """AN X AUTHOR'S PUBLIC PROFILE from a post's own payload (no extra request). X
    moved these out of `legacy`: the current paths are read first, `legacy` second,
    and a field on neither is None (unknown), never 0. `found_on` says which path
    answered. None when the payload carries no user object (X's flat search page)."""
    user = _x_user(payload)
    if not user:
        return None
    legacy = user.get("legacy") or {}
    rel = user.get("relationship_counts") if isinstance(user.get("relationship_counts"),
                                                         dict) else {}
    bio = user.get("profile_bio") if isinstance(user.get("profile_bio"), dict) else {}
    new_bio = bio.get("description")
    new_followers = _int(rel.get("followers"))
    out = {
        "bio": storable(_first(new_bio, legacy.get("description"))),
        "followers": _first(new_followers, _int(legacy.get("followers_count"))),
        "following": _first(_int(rel.get("following")), _int(legacy.get("friends_count"))),
        "posts_count": _first(_int(rel.get("tweets")), _int(legacy.get("statuses_count"))),
    }
    out["found_on"] = ("current" if new_bio is not None or new_followers is not None
                       else "legacy" if any(v is not None for v in out.values()) else "none")
    return out


def bluesky_profile(p: dict) -> dict:
    """A Bluesky getProfiles answer for one account. A missing count is None."""
    return {"bio": storable(p.get("description")) if "description" in p else "",
            "followers": _int(p.get("followersCount")),
            "following": _int(p.get("followsCount")),
            "posts_count": _int(p.get("postsCount")),
            "created_at": p.get("createdAt"),
            "handle": p.get("handle"),
            "found_on": "getProfiles"}


def when_of(raw: Any) -> datetime | None:
    """An ISO time (Bluesky's `createdAt`) as a datetime; None when it is not one."""
    if not isinstance(raw, str) or not raw:
        return None
    try:
        at = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def storable(s: Any) -> Any:
    """TEXT POSTGRES CAN STORE: a NUL character is taken out and half of a broken emoji
    (a lone surrogate) becomes "?". Postgres refuses both, in text and in jsonb, and one
    bio holding one failed the whole run. Anything but a string is returned as it is."""
    if not isinstance(s, str):
        return s
    return s.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")


def own_words_only(item):
    """THE ACCOUNT'S OWN WORDS: a QUOTED post's text is someone else's, so it is taken
    off the item before the board's rules read it - else a quote of another person's
    use case reads as the quoter's. The board joins its media text into one string, so
    an item with a quote loses its alt text too. Every post discovery reads passes here,
    so its text is made `storable` here."""
    title, body = storable(item.title), storable(item.body)
    if (title, body) != (item.title, item.body):
        item = dataclasses.replace(item, title=title, body=body)
    if not item.media_text or "quoted_post" not in set(item.media_text_from):
        return item
    return dataclasses.replace(item, media_text=None, media_text_from=())


def _reaches(items: list, since: datetime) -> bool:
    """Whether the oldest dated post read is still at or after `since`: the window
    has more in it than was read. No dated post: unknown, said as cut off."""
    dated = [it.created_at for it in items if it.created_at]
    return min(dated) >= since if dated else bool(items)


def author_of(item) -> tuple[str, str] | None:
    return (item.platform, str(item.author_id)) if item.author_id else None


# ── the runners: the board's own, keeping who posted ─────────────────────────────────

#: X's date operators, appended to every discovery search (`x_dates`): their
#: longest form, counted against X's limit when the contract loads.
X_DATES_CHARS = len(" since:2026-01-01 until:2026-01-01")


def x_dates(since: datetime, until: datetime) -> str:
    """X's own date operators for one search (2026-12-17): `since:` the window's start
    day, `until:` the day `until` falls on, which X reads as "before that day" (UTC), so
    every post returned is at least as old as `until` asks. X's search has no other
    window: before this, discovery's X searches read only the newest page."""
    return f"since:{since.astimezone(UTC):%Y-%m-%d} until:{until.astimezone(UTC):%Y-%m-%d}"


TIMELINE = "uid:"   # a DiscX query that reads one account's timeline by user id

#: X PACING, shared by every DiscX of the process (search and lookup readers are
#: separate instances). Set from `search.x_min_seconds` and
#: `search.x_cooldown_after_429_seconds` by the run (`set_x_pace`); 0 until then, so a
#: test's fake reader never waits.
_X_PACE = {"min_seconds": 0.0, "cooldown": 0.0, "last": 0.0, "until": 0.0, "waited": 0.0,
           "rate_limited": 0}


def set_x_pace(dcfg: dict) -> None:
    s = dcfg["search"]
    _X_PACE.update(min_seconds=float(s["x_min_seconds"]),
                   cooldown=float(s["x_cooldown_after_429_seconds"]))


def x_pace_wait(sleep=time.sleep) -> None:
    """Before an X request: wait out a 429 cooldown, then the least gap since the last
    request."""
    now = time.monotonic()
    due = max(_X_PACE["until"], _X_PACE["last"] + _X_PACE["min_seconds"])
    if due > now:
        _X_PACE["waited"] += due - now
        sleep(due - now)
    _X_PACE["last"] = time.monotonic()


def x_pace_after(run) -> None:
    """After an X request: a 429 among its attempts starts the cooldown."""
    if any("429" in str(f) for f in (getattr(run, "failures", None) or [])
           + (getattr(run, "recovered_failures", None) or [])):
        _X_PACE["rate_limited"] += 1
        _X_PACE["until"] = time.monotonic() + _X_PACE["cooldown"]
    _X_PACE["last"] = time.monotonic()
FEED = "did:"       # a DiscBluesky query that reads one account's own feed by DID prefix


def _runner_classes():
    """The X and Bluesky runners of AI Watch, with discovery's own page counts, each
    author kept from the provider's answer, and an account's own posts read by its
    permanent id. Built lazily so importing this module touches no adapter."""
    from collect.industry_ai import harvest as hv

    class DiscX(hv._X):
        def __init__(self, cfg, rows, contract, store, client_factory, since, *, pages):
            super().__init__(cfg, rows, contract, store, client_factory, since)
            self.pages = int(pages)
            self.authors: dict[str, dict] = {}
            #: What the last timeline read said beside its posts (`lookup` reads it).
            self.last: dict[str, Any] = {}
            #: The newest a found post may be (`search_posts` sets it): None reads to now.
            self.until: datetime | None = None

        def cost(self, query):
            return self.pages

        def _keep_author(self, p) -> None:
            if not p.author_external_id:
                return
            a = self.authors.setdefault(str(p.author_external_id), {})
            a["handle"] = a.get("handle") or p.author_handle
            a["created_at"] = a.get("created_at") or x_account_created(p.payload)
            if a.get("profile") is None:
                a["profile"] = x_profile(p.payload)

        def _harvester(self):
            if self.pages not in self._by_pages:
                self._by_pages[self.pages] = self._build(self.pages)
            return self._by_pages[self.pages]

        def _note_run(self, run) -> list[str]:
            from collect.adapters.x import shape_counts, shape_warnings

            if run.quota_limit is not None:
                self.quota = {"quota_limit": run.quota_limit,
                              "quota_remaining": run.quota_remaining}
            for k, n in shape_counts(run).items():
                self.shape[k] += n
            return ((["quota exhausted"] if run.quota_exhausted else [])
                    + shape_warnings(run))

        def run(self, query):
            if query.startswith(TIMELINE):
                return self._own_posts(query[len(TIMELINE):])
            from collect.adapters.x import is_repost

            # TOP, inside the window and old enough (2026-12-17): newest-first filled a
            # page with posts too young for `search.post_engagement` to read.
            dates = x_dates(self.since, self.until) if self.until is not None else ""
            x_pace_wait()
            run = self._harvester().search(" ".join(p for p in (query, self.suffix, dates)
                                                    if p), search_type="Top")
            x_pace_after(run)
            shared = [p for p in run.posts if is_repost(p)]
            items = [own_words_only(hv._x_item(p)) for p in run.posts if not is_repost(p)]
            for p in run.posts:
                self._keep_author(p)
            detail = "; ".join([f"{self.pages} page(s)"]
                               + ([f"{run.retries} retried"] if run.retries else [])
                               + ([f"{len(shared)} repost(s) left out"] if shared else [])
                               + self._note_run(run))
            # A retry is a request: it spends a quota unit like any other.
            return (items, max(run.search_calls + run.retries, 1), detail,
                    hv.failure_of(run), hv.provider_failed(run))

        def _own_posts(self, user_id: str):
            """ONE ACCOUNT'S TIMELINE BY USER ID (the account endpoints AI Watch reads,
            #768): only its own posts and its own threads, each thread one post.
            Reposts, posts by anyone else and replies to others are counted in
            `self.last`, never kept."""
            from collect.adapters.x import XRun, is_repost, post_time, replied_user_id

            run = XRun(query=f"{TIMELINE}{user_id}", search_type="timeline",
                       started_at=datetime.now(UTC))
            x_pace_wait()
            self._harvester().user_tweets(user_id, since=self.since, run=run)
            x_pace_after(run)
            kept, seen = [], set()
            tally = {"reposts": 0, "by_others": 0, "replies_to_others": 0, "older": 0}
            for p in run.posts:
                if p.post_id in seen:
                    continue  # the pinned post comes back on every page
                seen.add(p.post_id)
                at = post_time(p)
                if is_repost(p):
                    tally["reposts"] += 1
                elif p.author_external_id and str(p.author_external_id) != user_id:
                    tally["by_others"] += 1
                elif p.replied_to_id and replied_user_id(p) != user_id:
                    tally["replies_to_others"] += 1
                elif at is not None and at < self.since:
                    tally["older"] += 1
                else:
                    kept.append(p)
                    self._keep_author(p)
            folded, threads = hv.fold_threads(kept, user_id,
                                              int(self.cfg.watch["x_thread_max_chars"]))
            self.last = {**tally, "truncated": bool(run.cut_at_cap),
                         "orphan_parts": threads["orphan_parts"]}
            detail = "; ".join([f"{run.pages_fetched} timeline page(s)"]
                               + (["cut at the page cap with posts still inside the "
                                   "lookback"] if run.cut_at_cap else [])
                               + self._note_run(run))
            items = [own_words_only(hv._x_item(p, parts)) for p, parts in folded]
            return (items, max(run.search_calls + run.retries, 1), detail,
                    hv.failure_of(run), hv.provider_failed(run))

    class DiscBluesky(hv._Bluesky):
        def __init__(self, cfg, rows, contract, store, client_factory, since, *, pages=1):
            super().__init__(cfg, rows, contract, store, client_factory, since)
            self.since = since
            self.pages = int(pages)
            self.authors: dict[str, dict] = {}
            self.last: dict[str, Any] = {}
            self.until: datetime | None = None

        def cost(self, query):
            return self.pages if query.startswith(FEED) else 1

        def run(self, query):
            actor = query if query.startswith(FEED) else None
            run = self.mod.BlueskyRun(query=query, started_at=datetime.now(UTC))
            hits, cursor, full, answered, failed_page = [], None, False, 0, False
            for _ in range(self.pages if actor else 1):
                payload = (self.h.author_feed(run, actor, cursor=cursor) if actor
                           # TOP, inside the window and old enough (2026-12-17): on
                           # two busy queries newest-first returned 28 and 38 posts
                           # under a day old of 100; top with `until` none, and more
                           # posts others engaged with (56 against 42, 37 against 14).
                           else self.h.search(run, cursor=cursor, since=self.since,
                                              until=self.until, sort="top"))
                if payload is None:
                    failed_page = True
                    break
                answered += 1
                raw = payload.get("posts") or []
                got = [h for h in (self.mod._hit_of(p) for p in raw) if h]
                hits += got
                cursor = payload.get("cursor")
                # A full page is counted on what Bluesky SENT, not on what parsed.
                full = int(payload.get("count", len(raw))) >= int(self.mod.PER_PAGE)
                if not (cursor and full and _reaches([hv._bluesky_item(h) for h in got],
                                                     self.since)):
                    break
            items = []
            for h in hits:
                it = own_words_only(hv._bluesky_item(h))
                # Reposts and quotes, which the board's item leaves out.
                it.engagement = {**it.engagement, "reposts": _int(h.raw.get("repostCount")),
                                 "quotes": _int(h.raw.get("quoteCount"))}
                items.append(it)
                if h.did:
                    a = self.authors.setdefault(h.did, {})
                    a["handle"] = a.get("handle") or h.handle
                    a.setdefault("created_at", None)   # not in a search answer
            self.last = {"truncated": bool(not failed_page and cursor and full
                                           and _reaches(items, self.since))}
            # ANY PAGE THAT FAILED FAILS THE QUERY (plan step 4): a lookup read one
            # page deep must never be judged as if the account had posted only that.
            failure = hv.failure_of(run) or ("no answer" if failed_page else None)
            detail = (f"{answered} page(s) read; page {answered + 1} failed"
                      if failed_page and answered else "")
            return (items, max(run.search_calls, 1), detail, failure,
                    hv.provider_failed(run))

        def profiles(self, dids: list[str]) -> tuple[dict[str, dict], int, int]:
            """THE ACCOUNTS' PUBLIC PROFILES: app.bsky.actor.getProfiles, free, at most
            `PROFILES_PER_REQUEST` accounts a request, paced by the search's limiter.
            Returns (did -> profile, requests, failed requests). A failed request
            leaves its accounts with no profile: unknown, never 0."""
            url = f"{self.mod.BASE_URL}/app.bsky.actor.getProfiles"
            out, asked, failed = {}, 0, 0
            for i in range(0, len(dids), PROFILES_PER_REQUEST):
                batch = dids[i:i + PROFILES_PER_REQUEST]
                self.h._limiter.wait(url)
                asked += 1
                try:
                    r = self.client.get(url, params=[("actors", d) for d in batch])
                    if r.status_code != 200:
                        failed += 1
                        continue
                    for p in (r.json().get("profiles") or []):
                        if p.get("did"):
                            out[p["did"]] = bluesky_profile(p)
                except Exception:  # noqa: BLE001 - a profile is extra; the lookup stands
                    failed += 1
            return out, asked, failed

        def posts_engagement(self, uris: list[str]) -> tuple[dict[str, dict], int, int]:
            """THE POSTS' ENGAGEMENT NOW: app.bsky.feed.getPosts, free, at most
            `PROFILES_PER_REQUEST` posts a request, paced by the search's limiter.
            Returns (uri -> {likes, comments, reposts, quotes, reply_to}, requests,
            failed requests); `reply_to` is the parent post's uri when the post is a
            reply, else None. A post that did not come back (deleted, or a failed
            request) is not in the answer: its engagement stays unknown, never 0."""
            url = f"{self.mod.BASE_URL}/app.bsky.feed.getPosts"
            out, asked, failed = {}, 0, 0
            for i in range(0, len(uris), PROFILES_PER_REQUEST):
                batch = uris[i:i + PROFILES_PER_REQUEST]
                self.h._limiter.wait(url)
                asked += 1
                try:
                    r = self.client.get(url, params=[("uris", u) for u in batch])
                    if r.status_code != 200:
                        failed += 1
                        continue
                    for p in (r.json().get("posts") or []):
                        if p.get("uri"):
                            parent = ((((p.get("record") or {}).get("reply") or {})
                                       .get("parent") or {}).get("uri"))
                            out[p["uri"]] = {"likes": _int(p.get("likeCount")),
                                             "comments": _int(p.get("replyCount")),
                                             "reposts": _int(p.get("repostCount")),
                                             "quotes": _int(p.get("quoteCount")),
                                             "reply_to": parent}
                except Exception:  # noqa: BLE001 - an unread post stays unknown
                    failed += 1
            return out, asked, failed

    return DiscX, DiscBluesky


def _open(platform, cfg, rows, contract, store, client_factory, since, *, pages):
    DiscX, DiscBluesky = _runner_classes()
    cls = {"x": DiscX, "bluesky": DiscBluesky}[platform]
    return cls(cfg, rows, contract, store, client_factory, since, pages=pages)


# ── step 1: the searches ─────────────────────────────────────────────────────────────


@dataclass
class Found:
    """What one run's searches returned. Nothing here is stored as a post."""

    harvest: Any                                   # collect.industry_ai.harvest.Harvest
    authors: dict[tuple[str, str], dict] = field(default_factory=dict)
    stopped: dict[str, str] = field(default_factory=dict)   # platform -> why it stopped
    #: The earliest window start any asked query of a platform used: the board's
    #: rules read that platform's posts against it.
    since: dict[str, datetime] = field(default_factory=dict)


def new_harvest():
    """The run's tally of requests and queries, made BEFORE the first request so a run
    that fails part-way still knows what it asked (the day's X cap counts it)."""
    from collect.industry_ai import harvest as hv

    return hv.Harvest(requests=dict.fromkeys((*ARMS, *(f"{p}_lookup" for p in PLATFORMS),
                                              "bluesky_profiles"), 0))


def stop_step(failures: int, limit: int, probes_left: int) -> str:
    """After a provider failure: `go` on, `probe` (wait, then ask one more query) or
    `stop` (`limit` failures in a row and no probe left)."""
    if failures < limit:
        return "go"
    return "probe" if probes_left > 0 else "stop"


def search(dcfg: dict, cfg: Config, *, platforms: tuple[str, ...], rows, contract, store,
           client_factory, now: datetime, last_ok: dict[str, datetime],
           caps: dict[str, int], out=None, log=print, sleep=time.sleep) -> Found:
    """Every planned search, each arm under its own request cap (`caps`, the
    contract's caps less what the day's X cap leaves) and in turn by industry. A
    query's posts get its industry as a hint and `Planned.key`. A platform stops after
    `search.stop_after_failures` provider failures in a row. Each query's status is
    in `harvest.queries`: `ok`, `error`, `capped` (the cap left it out) or `skipped`
    (the platform had stopped) - and only `ok` moves that query's window."""
    from collect.industry_ai import harvest as hv

    s = dcfg["search"]
    out = out if out is not None else new_harvest()
    found = Found(harvest=out)
    budget = hv.Budget({arm: int(caps[arm]) for arm in ARMS})
    planned = plan(dcfg, cfg, platforms=platforms)
    floor = now - timedelta(days=int(s["window_days"]))
    for platform in platforms:
        found.since[platform] = now
        mine = [p for p in planned if p.platform == platform]
        try:
            runner = _open(platform, cfg, rows, contract, store, client_factory, floor,
                           pages=int(s["x_pages"]) if platform == "x" else 1)
        except Exception as e:  # noqa: BLE001 - a refused platform must not stop the other
            reason = " ".join(str(e).split())[:400] or type(e).__name__
            out.notes.append(f"{platform}: skipped - {reason}")
            found.stopped[platform] = reason
            for p in mine:
                out.queries.append(hv.QueryStat(key=p.key, domain=p.domain, platform=p.arm,
                                                query=p.query, status="skipped",
                                                detail=reason))
            log(f"  {platform}: skipped - {reason}")
            continue
        try:
            failures = 0
            probes_left = int(s["stop_probes"])
            for arm in [a for a in ARMS if a.split("_")[0] == platform]:
                asked: dict[str, tuple[str, list]] = {}   # query -> (industry, items)
                for p in in_turn([x for x in mine if x.arm == arm], last_ok):
                    stat = hv.QueryStat(key=p.key, domain=p.domain, platform=arm,
                                        query=p.query)
                    out.queries.append(stat)
                    same = asked.get(p.query.lower())
                    if same is not None:
                        # The same search under a second industry: its answer is
                        # reused, with this industry as a guess too, not asked again.
                        stat.items, stat.detail = len(same[1]), f"same query as {same[0]}"
                        for it in same[1]:
                            out.add(it, domain=p.domain, key=p.key)
                        continue
                    if platform in found.stopped:
                        stat.status = "skipped"
                        stat.detail = f"not run: {found.stopped[platform]}"
                        continue
                    since = since_for(p.key, last_ok, dcfg, now)
                    runner.since = since
                    runner.until = now - timedelta(
                        hours=float(s["post_engagement"]["min_age_hours"]))
                    t_q, req_q = time.monotonic(), out.requests.get(arm, 0)
                    items, provider = hv._run_query(
                        runner, p.query, stat, budget, out, arm,
                        cap_note=f"the request cap of {arm} was reached")
                    # One line per query, as the model fetch log has (Parvathi,
                    # 2026-12-22): status, posts, requests, seconds.
                    log(f"  search {arm} [{p.domain}] {p.query[:60]!r}: {stat.status} | "
                        f"posts {len(items or [])} | requests "
                        f"{out.requests.get(arm, 0) - req_q} (total {out.requests.get(arm, 0)})"
                        f" | {time.monotonic() - t_q:.1f} s"
                        + (f" | {stat.detail[:80]}" if stat.status != "ok" and stat.detail
                           else ""))
                    if stat.status != "capped":
                        found.since[platform] = min(found.since[platform], since)
                    for it in items or []:
                        out.add(it, domain=p.domain, key=p.key)
                    if items is not None and stat.status == "ok":
                        asked[p.query.lower()] = (p.domain, items)
                    failures = failures + 1 if provider else 0
                    step = stop_step(failures, int(s["stop_after_failures"]), probes_left)
                    if step == "probe":
                        probes_left -= 1
                        wait = float(s["stop_probe_wait_seconds"])
                        log(f"  {platform}: {failures} provider failures in a row ({arm}); "
                            f"waiting {wait:.0f} s, then one more query as a probe")
                        sleep(wait)
                        failures = int(s["stop_after_failures"]) - 1   # one more fails it
                    elif step == "stop":
                        found.stopped[platform] = (f"{failures} provider failures in a row "
                                                   f"({arm})")
                        log(f"  {platform}: stopped, {found.stopped[platform]}")
                    if stat.status == "error":
                        log(f"  {arm} {p.domain}: failed {stat.detail[:120]}")
                st = Counter(q.status for q in out.queries if q.platform == arm)
                log(f"  {arm}: {st['ok']} answered, {st['error']} failed, "
                    f"{st['capped']} left out by the cap, {st['skipped']} not run")
            hv._shape_note(runner, platform, out)
            out.quota[platform] = runner.quota
            for aid, a in runner.authors.items():
                found.authors[(platform, aid)] = a
        finally:
            runner.close()
    return found


#: How often the slow per-author passes say how far they are (2026-12-18, Parvathi:
#: the kept posts' post rules ran 18 minutes with no line in the log).
PROGRESS_EVERY_AUTHORS = 1000


def evaluate_per_account(items: list, cfg: Config, *, since: datetime, is_bot,
                         now: datetime, progress=None) -> tuple[dict, dict]:
    """THE BOARD'S POST RULES (`pipeline.evaluate`) over ONE ACCOUNT'S POSTS AT A
    TIME. Over every account at once, the duplicate passes fold one account's post into
    another's; per account, only an account repeating ITSELF is folded, which is what
    `copying` means here.

    One difference from AI Watch: a post with an AI term and no industry term is NOT
    dropped (`ai_term_suffices`). On the pool of 2026-12-04 that drop removed 15
    keyword posts and 6 of them were wanted. Such a post is kept with `BY_HINT_FLAG`
    and names no industry: the search's industry is a guess, never evidence.
    Returns (results, counts) with the counts summed over the accounts. `progress`,
    when given, is called with one line every `PROGRESS_EVERY_AUTHORS` authors."""
    from collect.industry_ai.pipeline import evaluate

    groups: dict = {}
    for it in items:
        groups.setdefault(author_of(it), []).append(it)
    results: dict = {}
    total = {"items": 0, "kept": 0, "dropped": Counter()}
    start = time.monotonic()
    for done, members in enumerate(groups.values(), 1):
        r, c = evaluate(members, cfg, since=since, is_bot=is_bot, now=now,
                        ai_term_suffices=True)
        results.update(r)
        total["items"] += c["items"]
        total["kept"] += c["kept"]
        total["dropped"].update(c["dropped"])
        if progress and (done % PROGRESS_EVERY_AUTHORS == 0 or done == len(groups)):
            progress(f"    post rules: {done} of {len(groups)} authors, {total['items']} "
                     f"posts read, {total['kept']} kept, "
                     f"{sum(total['dropped'].values())} dropped "
                     f"({time.monotonic() - start:.0f} s)")
    total["dropped"] = dict(sorted(total["dropped"].items()))
    total["accounts"] = len([k for k in groups if k is not None])
    return results, total


# ── the junk checks, shared by steps 2 and 5 ─────────────────────────────────────────


def _signals(r) -> set[str]:
    return set(getattr(r, "score_signals", None) or [])


def _promo(flags) -> bool:
    """A kept post's flags say promotion: any `promo_*` flag, or `for_sale`. Read by
    prefix, so a promo flag the board adds later counts here too."""
    return any(f.startswith("promo_") or f == "for_sale" for f in flags)


def is_selling(r) -> bool:
    """A post read as SELLING: dropped as a signup ad, promotion or spam, or kept with
    a promotion flag or the board's `selling_pitch` signal."""
    return (r.verdict == "dropped" and r.reason in SELL_REASONS) or (
        r.verdict == "kept" and (_promo(r.flags) or "selling_pitch" in _signals(r)))


def is_bait(item, r, dcfg: dict) -> bool:
    """A kept post that is a bait list: the board's `list_post` flag, or one of
    `junk.bait_patterns` (case ignored)."""
    if r.verdict != "kept":
        return False
    if "list_post" in r.flags:
        return True
    return any(re.search(p, text_of(item), re.I | re.M) for p in dcfg["junk"]["bait_patterns"])


def text_of(item) -> str:
    """A post's own words: its title and body."""
    return f"{item.title}\n{item.body}".strip()


def _share(n: int, d: int) -> float | None:
    return round(n / d, 4) if d else None   # nothing to count over: unknown, never 0


def _junk_shares(posts: list, results: dict, dcfg: dict, cfg: Config | None) -> tuple[dict,
                                                                                    list[str]]:
    """The share checks over `posts` (one account's posts read at a step): (counts,
    reasons). Asked only over at least `junk.min_posts` posts; fewer is unknown."""
    j = dcfg["junk"]
    kept = [it for it in posts if results[it.id].verdict == "kept"]
    n = {
        "posts": len(posts), "kept": len(kept),
        "selling": sum(is_selling(results[it.id]) for it in posts),
        "hiring": sum(results[it.id].reason == HIRING_REASON for it in posts),
        "copying": sum(results[it.id].reason in COPY_REASONS for it in posts),
        "non_english": sum(results[it.id].reason == "non_english" for it in posts),
        "link_only": sum("link_only" in results[it.id].flags for it in kept),
        "listicle": sum(is_bait(it, results[it.id], dcfg) for it in kept),
        # The board flags generated-looking text on kept posts only, so its own check
        # is run on every post read. None without the board's config.
        "filler": (sum("generated_looking" in review_flags(it, cfg) for it in posts)
                   if cfg is not None else None),
        "bot_listed": sum(results[it.id].reason == BOT_REASON for it in posts),
    }
    why = []
    if n["bot_listed"]:
        why.append("bot_listed")   # the list names the account: one post is enough
    enough = len(posts) >= int(j["min_posts"])
    for name, over, above in (("selling", posts, "selling_above"),
                              ("hiring", posts, "hiring_above"),
                              ("copying", posts, "copying_above"),
                              ("non_english", posts, "non_english_above"),
                              ("filler", posts, "filler_above"),
                              ("link_only", kept, "link_only_above"),
                              ("listicle", kept, "bait_above")):
        # At least `min_flagged_posts` of the kind as well as the share: one post
        # among three is over a 0.2 share, and one post drops nobody for good.
        if (enough and n[name] is not None and len(over) >= int(j["min_posts"])
                and n[name] >= int(j["min_flagged_posts"])
                and n[name] / len(over) > float(j[above])):
            why.append(name)
    by_day = Counter(it.created_at.date() for it in posts if it.created_at)
    n["max_one_day"] = max(by_day.values(), default=0)
    if n["max_one_day"] > int(j["max_posts_one_day"]):
        why.append("automation")
    return n, why


# ── step 2: what the searches say about each author ──────────────────────────────────


ALSO_MATCHES = "also_matches:"


def _names_well(text: str, m: dict, cfg: Config) -> bool:
    """AI Watch's own filing rule (iai-18, `rules._filed_by_terms`): at least
    `run.term_filing_min_terms` different terms of the industry, one near an AI term."""
    from collect.industry_ai.rules import _filed_by_terms

    return _filed_by_terms(text, m, cfg)


_CASHTAG = re.compile(r"(?<![A-Za-z0-9$])\$[A-Za-z]{1,6}(?![A-Za-z0-9])")


def ai_business(text: str, dcfg: dict) -> bool:
    """A POST ABOUT THE AI BUSINESS (`enough.ai_business`, 2026-12-17): a cashtag
    ($ABC), or at least `min_terms` different `terms` (stocks, chips, data centres,
    funding), whole words, case ignored. It names no industry (`named_industries`)."""
    ab = dcfg["enough"]["ai_business"]
    if ab["cashtags"] and _CASHTAG.search(text or ""):
        return True
    hits = {t.lower() for t in ab["terms"]
            if re.search(rf"(?<![A-Za-z0-9]){re.escape(t)}(?![A-Za-z0-9])", text or "",
                         re.I)}
    return len(hits) >= int(ab["min_terms"])


def named_industries(r, text: str, dcfg: dict, cfg: Config) -> list[str]:
    """THE INDUSTRIES A KEPT POST NAMES IN ITS OWN WORDS, of the discovery industries:
    those the board's rules confirmed (`domains`: a search's guess its terms agree
    with) and those flagged `also_matches:<industry>` (its terms, with no search
    guessing it - every post read at a lookup, which carries no guess), EACH NAMED
    WELL ENOUGH by AI Watch's filing rule (`_names_well`, 2026-12-17). One term was
    enough before, and the first disc-6 Bluesky run's three answered accounts were all
    filed by code under an industry the model called general AI: one counted 22
    finance posts on "invoice" alone, 3 by the filing rule; a news site and a poll
    account went to 0; the one account the model named healthcare kept 20 of 32.
    A post filed only by the search's guess (`BY_HINT_FLAG`), or about the AI business
    (`ai_business`: stocks, chips, funding), names none."""
    if BY_HINT_FLAG in r.flags or ai_business(text, dcfg):
        return []
    found = set(r.domains) | {f[len(ALSO_MATCHES):] for f in r.flags
                              if f.startswith(ALSO_MATCHES)}
    terms = getattr(r, "matched_terms", None) or {}
    return sorted(d for d in found if d in dcfg["search"]["domains"]
                  and isinstance(terms.get(d), dict) and _names_well(text, terms[d], cfg))


def post_engagement(item, dcfg: dict, now: datetime) -> str:
    """ONE FOUND POST'S ENGAGEMENT, judged (`search.post_engagement`): `engaged` (old
    enough and at least `at_least`), `low` (old enough and under it), `young` (under
    `min_age_hours`, or undated: found again next run), `unknown` (the platform sent
    no count: rule 6, neither a pass nor a fail). Read from the search's own answer;
    nothing is saved."""
    pe = dcfg["search"]["post_engagement"]
    if item.created_at is None or (now - item.created_at) < timedelta(
            hours=float(pe["min_age_hours"])):
        return "young"
    e = engagement_of(item)
    if e is None:
        return "unknown"
    return "engaged" if e >= float(pe["at_least"][item.platform]) else "low"


def authors_found(items: dict, results: dict, authors: dict, dcfg: dict,
                  cfg: Config | None = None, *, now: datetime,
                  progress=None) -> dict[tuple[str, str], dict]:
    """Per author over the posts the searches returned: its handle, the junk its posts
    show (`junk_reasons`: non-empty means it is dropped at step 2), and its kept posts'
    ENGAGEMENT (`post_engagement` above). An author none of whose posts was kept is not
    a candidate (`kept` 0). One with kept posts and none ENGAGED is not queued
    (`engaged` 0): set aside when some were judged low, else left to the next run.

    HOW IT WAS FOUND is read from its ENGAGED posts only, so the page traces the
    keyword that brought it in: the queries (`found.queries`), the industries those
    queries were about (`guessed`), and the industries the posts named in their own
    words (`found.named`). No post is kept in what this returns. `progress`, when
    given, is called with one line every `PROGRESS_EVERY_AUTHORS` authors."""
    by: dict[tuple[str, str], list] = {}
    for it in items.values():
        who = author_of(it)
        if who:
            by.setdefault(who, []).append(it)
    out = {}
    start, tally_so_far = time.monotonic(), Counter()
    for done, (who, posts) in enumerate(by.items(), 1):
        if progress and done > 1 and ((done - 1) % PROGRESS_EVERY_AUTHORS == 0):
            progress(f"    authors read: {done - 1} of {len(by)}; junk "
                     f"{tally_so_far['junk']}, no post kept {tally_so_far['no_post_kept']}, "
                     f"with an engaged post {tally_so_far['engaged']} "
                     f"({time.monotonic() - start:.0f} s)")
        counts, why = _junk_shares(posts, results, dcfg, cfg)
        kept = [it for it in posts if results[it.id].verdict == "kept"]
        judged = {it.id: post_engagement(it, dcfg, now) for it in kept}
        engaged = [it for it in kept if judged[it.id] == "engaged"]
        keys = sorted({k for it in engaged for k in it.query_keys if k.startswith(SEARCH_KEY)})
        arms = {k.split(":", 3)[2] for k in keys}
        # A REPLY NAMES NO INDUSTRY FOR THE QUEUE (2026-12-17): the lookup counts only
        # the account's own posts, so an author whose industry talk is in replies
        # shows none of it there - 83 of 130 such found posts were replies on the
        # first kept-posts run. Its replies still bring it in (`engaged`).
        names = {it.id: named_industries(results[it.id], it.text, dcfg, cfg)
                 for it in engaged if not it.reply_to}
        named = sorted({d for ns in names.values() for d in ns})
        by_id = {it.id: it for it in engaged}
        named_days = sorted({by_id[i].created_at.date().isoformat()
                             for i, ns in names.items() if ns and by_id[i].created_at})
        prof = (authors.get(who) or {}).get("profile") or {}
        tally = Counter(judged.values())
        scores = [e for it in kept if judged[it.id] in ("engaged", "low")
                  and (e := engagement_of(it)) is not None]
        out[who] = {
            "handle": (authors.get(who) or {}).get("handle"),
            "junk_reasons": why,
            "counts": counts,
            "kept": len(kept),
            "engaged": len(engaged),
            "post_engagement": {**{k: tally.get(k, 0)
                                   for k in ("engaged", "low", "young", "unknown")},
                                "best": max(scores) if scores else None},
            "found": {"first_person": bool(arms & set(FIRST_PERSON_ARMS)),
                      "queries": keys, "posts": len(engaged), "named": named,
                      # The queue order (step 3): engaged posts naming an industry
                      # well, and the industries whose job words the bio names (None:
                      # no bio read yet, which `bios_found` fills on Bluesky).
                      "named_posts": sum(1 for ns in names.values() if ns),
                      # The days those posts were written: two or more days is an
                      # author who comes back to its industry (queue group 1-2).
                      "named_days": named_days,
                      "replies": sum(1 for it in engaged if it.reply_to),
                      "roles": bio_roles(prof.get("bio"), dcfg)},
            "guessed": sorted({k.split(":", 3)[1] for k in keys}),
            # Followers and posts in all where the search already says (X; Bluesky's
            # come from `bios_found`), for the audience check BEFORE the lookup.
            "audience": {"followers": prof.get("followers"),
                         "posts_total": prof.get("posts_count")},
        }
        tally_so_far["junk" if why else "no_post_kept" if not kept
                     else "engaged" if engaged else "other"] += 1
    if progress and by:
        # BEFORE the watch lists and known accounts (#861, 2026-12-25: this said 788 with
        # no post kept and the step's summary 787, one of them on a watch list).
        progress(f"    authors read: {len(by)} of {len(by)}; junk {tally_so_far['junk']}, "
                 f"no post kept {tally_so_far['no_post_kept']}, with an engaged post "
                 f"{tally_so_far['engaged']} ({time.monotonic() - start:.0f} s); "
                 "before the watch lists and known accounts")
    return out


# ── step 3: the lookup queue ─────────────────────────────────────────────────────────


def has_signal(r: dict, repeat_days: int) -> bool:
    """A queued account with an industry signal: an engaged found post naming an
    industry (on one day or more), or a bio naming the job words of the industry its
    search was about - queue groups 1 to 4 below."""
    f = r.get("found") or {}
    roles = set(f.get("roles") or [])
    return bool(int(f.get("named_posts") or 0)
                or len(f.get("named_days") or []) >= int(repeat_days)
                or roles & set(r.get("guessed") or []))


def queue_order(rows: list[dict], cap: int, random_share: float,
                rng: random.Random, *, repeat_days: int,
                signal_only: bool = False) -> list[dict]:
    """WHO IS LOOKED UP THIS RUN, of one platform's queued accounts (`rows`: each
    with `found` and `last_seen_at`). An order, never a filter - an account not
    reached stays queued:

      1. AN AUTHOR WHO CAME BACK TO ITS INDUSTRY: engaged found posts naming an
         industry on `repeat_days` (`lookup.repeat_days`) or more different days
         (over runs: the days add up), with a bio naming that industry's job
         words; then such authors without the job words (2026-12-17: the credible
         accounts a reader picked from the kept posts each had industry posts
         found on several days; on the first kept-posts run, 272 authors with ONE
         such post gave 3 to the model);
      2. then a bio naming the job words OF THE INDUSTRY an engaged found post names
         (the first-person searches did no better than random picks, 3 of 35 rated
         3 or more against 1 of 40);
      3. then by engaged found posts naming an industry, most first. A REPLY names
         none (see `authors_found`);
      4. then a bio naming the job words of an industry its search was about.
         A job word OF ANOTHER INDUSTRY moves nobody up (2026-12-17, first disc-7
         run: "media" words such as "author" matched 99 queued bios and 7 had an
         industry post; a journalist's bio beside a legal post is not a lawyer);
      5. then found by a first-person search, then newest find first.

    A one-post author is not held back: it waits behind these, and the random share
    still draws it.

    `random_share` of the picks is drawn FIRST, at equal chance from the whole queue
    (`pick: random`), so the order can be checked against the draws: if random picks
    are kept as often as group 1's, the order is doing nothing. Returns the picked
    rows, each a copy with `pick` set to `random` or `order`.

    `signal_only` (`lookup.signal_only`, Bluesky since 2026-12-18, Parvathi): the
    ordered picks are only accounts with an industry signal (`has_signal`), and the
    random draw is `random_share` of all picks, so group 5 is reached only at random.
    On 18 Dec Bluesky's 500 lookups held 6 found by an industry post and 9 by a job
    role; 385 were group 5, and of the 444 set aside for too few industry posts 429
    had none. Nobody is dropped: an account not picked stays queued."""
    cap = max(int(cap), 0)
    rows = sorted(rows, key=lambda r: (r["platform"], r["account_id"]))   # a stable base
    share = float(random_share)
    if signal_only:
        n_signal = min(sum(has_signal(r, repeat_days) for r in rows), cap)
        # The random share of the picks: n / (n_signal + n) = share.
        n_random = min(int(n_signal * share / (1 - share)) if share < 1 else cap,
                       cap - n_signal, len(rows) - n_signal)
        if n_signal and not n_random and share and len(rows) > n_signal:
            n_random = 1                       # keep a draw to check the order against
        cap = n_signal + max(n_random, 0)
    # The share is of what is PICKED, not of the cap: a queue shorter than the cap
    # would otherwise be labelled random almost whole, and the comparison lost.
    n_random = int(min(cap, len(rows)) * share) if not signal_only else max(n_random, 0)
    drawn = rng.sample(rows, n_random) if n_random else []
    taken = {(r["platform"], r["account_id"]) for r in drawn}

    def rank(r):
        f = r.get("found") or {}
        n = int(f.get("named_posts") or 0)
        days = len(f.get("named_days") or [])
        roles = set(f.get("roles") or [])
        named = bool(roles & set(f.get("named") or []))
        guessed = bool(roles & set(r.get("guessed") or []))
        again = days >= int(repeat_days)
        return (not (named and again), not again, not (named and n), -n, not guessed,
                not f.get("first_person"), -r["last_seen_at"].timestamp())

    rest = sorted((r for r in rows if (r["platform"], r["account_id"]) not in taken
                   and (not signal_only or has_signal(r, repeat_days))), key=rank)
    return ([{**r, "pick": "random"} for r in drawn]
            + [{**r, "pick": "order"} for r in rest[: max(cap - len(drawn), 0)]])


def bios_found(new: dict, dcfg: dict, cfg: Config, *, rows, contract, store,
               client_factory, now: datetime, out) -> list[str]:
    """THE BIOS OF NEW BLUESKY AUTHORS, for the queue order: getProfiles, free, 25
    accounts a request (`DiscBluesky.profiles`), counted as `bluesky_profiles`. Sets
    each author's `found.roles` (`bio_roles`); an author whose profile did not come
    back keeps None (unknown). X authors already carry their bio from the search.
    Returns notes for the log."""
    dids = [who[1] for who, a in new.items()
            if who[0] == "bluesky" and a["found"].get("roles") is None]
    if not dids:
        return []
    runner = _open("bluesky", cfg, rows, contract, store, client_factory, now, pages=1)
    try:
        profs, asked, failed = runner.profiles(dids)
    finally:
        runner.close()
    out.requests["bluesky_profiles"] += asked
    for who, a in new.items():
        p = profs.get(who[1]) if who[0] == "bluesky" else None
        if p is not None:
            a["found"]["roles"] = bio_roles(p.get("bio"), dcfg)
            # The kept posts carry no handle (their links name the DID).
            a["handle"] = a["handle"] or p.get("handle")
            a["audience"] = {"followers": p.get("followers"),
                             "posts_total": p.get("posts_count")}
    with_roles = sum(1 for a in new.values() if a["found"].get("roles"))
    return ([f"bios: {len(profs)} of {len(dids)} new Bluesky author(s) read in {asked} "
             f"request(s), {failed} failed; {with_roles} name an industry's job words"])


# ── the kept keyword posts, in place of step 1 (archive mode) ────────────────────────

#: WHERE AN ARCHIVE RUN WRITES (2026-12-17, Parvathi): its own schema on this machine's
#: database, with the same five tables, so the authors the kept posts lead to never mix
#: with those the live searches found. Only this schema's rows are meant for the
#: shared database; the local search runs' rows stay here.
ARCHIVE_SCHEMA = "disc_archive"
#: Bluesky's engagement is read again (free); X's would cost a quota unit for every
#: request, so X keeps the stored figure as a LOWER BOUND (`archive_x_posts`).
ARCHIVE_PLATFORMS = ("bluesky", "x")


def archive_key(key: str) -> str:
    """A kept post's keyword query key as discovery's search key, so step 2 reads the
    industry it guessed the same way: "iai:film/vfx:bluesky:q" -> "disc:film:bluesky:q".
    A key of another shape is kept as it is (and guesses nothing)."""
    try:
        _, dom, arm, q = key.split(":", 3)
    except ValueError:
        return key
    return f"{SEARCH_KEY}{dom.split('/')[0]}:{arm}:{q}"


def archive_item(row: dict):
    """One kept keyword post (a row of the industry AI lane's `iai_item`) as the item
    a search would have returned: its own words only, its keys as discovery's."""
    from collect.industry_ai.rules import Item

    return own_words_only(Item(
        id=row["id"], platform=row["platform"], external_id=row["external_id"],
        url=row["url"], title=row["title"] or "", body=row["body"] or "",
        created_at=row["created_at"], author_id=row["author_id"], lang=row["lang"],
        engagement=dict(row["engagement"] or {}), link=row["link"],
        reply_to=row["reply_to"], domain_hints=set(),
        query_keys={archive_key(k) for k in row["query_keys"] or []},
        first_seen_at=row["first_seen_at"], media_kind=row["media_kind"],
        media_text=row["media_text"], media_text_from=tuple(row["media_text_from"] or ())))


def archive_engagement(items: dict, cfg: Config, *, rows, contract, store, client_factory,
                       now: datetime, out) -> list[str]:
    """THE KEPT POSTS' ENGAGEMENT AS IT IS NOW, read again (Bluesky getPosts, free,
    counted as `bluesky_posts`): the stored figure was read when the post was stored,
    often under a day old, so it is a lower bound. A post that does not come back
    (deleted, a failed request) keeps no figure: unknown, never low (rule 6).
    Returns notes for the log."""
    uris = [it.external_id for it in items.values()
            if it.platform == "bluesky" and it.external_id.startswith("at://")]
    if not uris:
        return []
    runner = _open("bluesky", cfg, rows, contract, store, client_factory, now, pages=1)
    try:
        got, asked, failed = runner.posts_engagement(uris)
    finally:
        runner.close()
    out.requests["bluesky_posts"] = out.requests.get("bluesky_posts", 0) + asked
    gone = replies = 0
    for it in items.values():
        if it.platform != "bluesky":
            continue
        e = got.get(it.external_id)
        if e is None:
            it.engagement = {}
            gone += 1
        else:
            # THE KEPT POSTS CARRY NO REPLY MARK (0 of 10,116 on 2026-12-17), and 83 of
            # 130 found posts behind 100 authors set aside with no industry post of
            # their own were replies: the same answer says which posts are.
            parent = e.pop("reply_to", None)
            if parent:
                it.reply_to = f"bluesky:{parent}"
                replies += 1
            it.engagement = e
    return [f"engagement read again: {len(got)} of {len(uris)} post(s) in {asked} "
            f"request(s), {failed} failed; {gone} not returned (unknown); "
            f"{replies} are replies"]


def archive_x_posts(items: dict, dcfg: dict) -> list[str]:
    """THE X KEPT POSTS, WITH NO REQUEST (2026-12-17): reading them again would spend
    the RapidAPI quota, so the stored figures stand.

    - ENGAGEMENT is a LOWER BOUND where the post was stored under `min_age_hours`
      old (21,767 of 36,058): at or over the bar it is engaged; under it, it is
      UNKNOWN, never low (rule 6), and an author with only such posts is not queued.
    - A REPLY: the kept posts carry no reply mark (0 of 36,058), and X gives a
      reply's text with the @names it answers first (4,435 begin with "@"). Such a
      post is read as a reply, which only moves its author down the queue; a post
      that merely opens with a mention is read the same way.
    Returns notes for the log."""
    pe = dcfg["search"]["post_engagement"]
    age = timedelta(hours=float(pe["min_age_hours"]))
    bar = int(pe["at_least"]["x"])
    unknown = replies = 0
    for it in items.values():
        if it.platform != "x":
            continue
        if not it.reply_to and (it.body or "").lstrip().startswith("@"):
            it.reply_to = "x:unknown-parent"
            replies += 1
        if it.created_at and it.first_seen_at and it.first_seen_at - it.created_at < age:
            e = engagement_of(it)
            if e is None or e < bar:
                it.engagement = {}
                unknown += 1
    return [f"x kept posts: no request made; {unknown} stored under "
            f"{pe['min_age_hours']} h old and under the bar of {bar} (unknown, not low); "
            f"{replies} begin with @ (read as replies)"]


# ── step 4: the lookup ───────────────────────────────────────────────────────────────


def lookup(picked: dict[str, list[dict]], dcfg: dict, cfg: Config, *, rows, contract, store,
           client_factory, now: datetime, out, caps: dict[str, int],
           log=print, log_item=None) -> dict[tuple[str, str], dict]:
    """Each picked account's OWN recent posts (`lookup.lookback_days`) by its permanent
    id: X `x_pages` timeline pages by user id; Bluesky `bluesky_pages` of the author
    feed by DID. Returns
    (platform, id) -> {status, items, detail, truncated, profile, created_at,
    replies_to_others}.

    status: `ok`; `failed` (a request was made and ANY page failed: a timeout, a 5xx,
    a 429 - never read as "no posts"); `not_run` (no request was made: the cap, a
    failing provider, a refused platform). A `not_run` account stays queued as it
    was. `caps`: requests each platform's lookups may spend this run."""
    from collect.industry_ai import harvest as hv

    lk = dcfg["lookup"]
    since = now - timedelta(days=int(lk["lookback_days"]))
    res: dict[tuple[str, str], dict] = {}
    for platform in PLATFORMS:
        if not picked.get(platform):
            continue
        arm = f"{platform}_lookup"
        prefix = TIMELINE if platform == "x" else ""
        budget = hv.Budget({arm: int(caps[platform])})
        try:
            runner = _open(platform, cfg, rows, contract, store, client_factory, since,
                           pages=int(lk[f"{platform}_pages"]))
        except Exception as e:  # noqa: BLE001 - a refused platform must not stop the other
            reason = " ".join(str(e).split())[:400] or type(e).__name__
            out.notes.append(f"{arm}: skipped - {reason}")
            for r in picked[platform]:
                res[(platform, r["account_id"])] = {"status": "not_run", "items": [],
                                                    "detail": reason}
            continue
        failures = 0
        try:
            for r in picked[platform]:
                who = (platform, r["account_id"])
                key = f"{LOOKUP_KEY}{platform}:{r['account_id']}"
                stat = hv.QueryStat(key=key, domain=",".join(r.get("guessed") or []),
                                    platform=arm, query=f"{prefix}{r['account_id']}")
                out.queries.append(stat)
                if failures >= int(dcfg["search"]["stop_after_failures"]):
                    stat.status, stat.detail = "skipped", "not run: the provider is failing"
                    res[who] = {"status": "not_run", "items": [], "detail": stat.detail}
                    continue
                t_l, req_l = time.monotonic(), out.requests.get(arm, 0)
                items, provider = hv._run_query(runner, stat.query, stat, budget, out, arm,
                                                cap_note="the lookup request cap was reached")
                failures = failures + 1 if provider else 0
                if stat.status == "capped":
                    res[who] = {"status": "not_run", "items": [], "detail": stat.detail}
                    continue
                ok = items is not None and stat.status == "ok"
                own = [it for it in items or [] if author_of(it) == who]
                for it in own:
                    it.domain_hints.update(r.get("guessed") or [])
                    it.query_keys.add(key)
                a = runner.authors.get(r["account_id"]) or {}
                res[who] = {
                    "status": "ok" if ok else "failed",
                    "items": own if ok else [],
                    "detail": stat.detail,
                    "truncated": bool(runner.last.get("truncated")) if ok else None,
                    # X only: replies to others are counted, never kept. None on
                    # Bluesky, where a reply is an item with `reply_to`.
                    "replies_to_others": runner.last.get("replies_to_others") if ok else None,
                    "profile": a.get("profile"),
                    "created_at": a.get("created_at"),
                    "handle": a.get("handle"),
                }
                (log_item or log)(f"  lookup {platform} {r.get('handle') or r['account_id']}: "
                    f"{'ok' if ok else stat.status} | posts read {len(own)} | requests "
                    f"{out.requests.get(arm, 0) - req_l} | {time.monotonic() - t_l:.1f} s"
                    + ("" if ok else f" | {stat.detail[:100]}"))
                # PROGRESS, so a long lookup never reads as stuck (Parvathi,
                # 2026-12-17: "like the model fetch log").
                done = [v for (p, _), v in res.items() if p == platform]
                if len(done) % LOOKUP_PROGRESS_EVERY == 0 or len(done) == len(picked[platform]):
                    log(f"  lookup {platform}: {len(done)} of {len(picked[platform])} | ok "
                        f"{sum(v['status'] == 'ok' for v in done)}, failed "
                        f"{sum(v['status'] == 'failed' for v in done)}, not run "
                        f"{sum(v['status'] == 'not_run' for v in done)} | posts read "
                        f"{sum(len(v['items']) for v in done)} | requests "
                        f"{out.requests.get(arm, 0)}")
            out.quota[arm] = runner.quota
            if platform == "bluesky":
                dids = [aid for (p, aid), v in res.items()
                        if p == "bluesky" and v["status"] == "ok"]
                profs, asked, failed = runner.profiles(dids) if dids else ({}, 0, 0)
                out.requests["bluesky_profiles"] += asked
                # SAID, so the run's request total adds up (#861: 64 bios before the
                # lookup were printed, the 6 requests here were not, the total said 70).
                log(f"  bluesky profiles of the accounts looked up: {len(profs)} of "
                    f"{len(dids)} read in {asked} request(s), {failed} failed")
                for did, prof in profs.items():
                    res[("bluesky", did)]["profile"] = prof
                    res[("bluesky", did)]["created_at"] = when_of(prof.get("created_at"))
                    res[("bluesky", did)]["handle"] = (prof.get("handle")
                                                       or res[("bluesky", did)].get("handle"))
                if failed:
                    out.notes.append(f"bluesky_profiles: {failed} of {asked} request(s) "
                                     "failed; those accounts' profiles are unknown")
        finally:
            runner.close()
    return res


# ── steps 5 and 6: counts over the account's own posts ───────────────────────────────

#: What counts as engagement on a post: likes, replies, reposts, quotes. X's `score`
#: is its likes. Views and bookmarks are left out: X alone reports them.
ENGAGEMENT_KEYS = ("score", "likes", "comments", "reposts", "quotes")
#: Hosts that are never "its own site": the platforms, shorteners and link pages.
_NOT_OWN_HOSTS = ("bsky.app", "bsky.social", "x.com", "twitter.com", "t.co", "bit.ly",
                  "linktr.ee", "youtu.be", "youtube.com")


def engagement_of(item) -> int | None:
    """Likes + replies + reposts + quotes of one post; None when the provider sent
    none of them (unknown)."""
    vals = [item.engagement.get(k) for k in ENGAGEMENT_KEYS
            if isinstance(item.engagement.get(k), int)
            and not isinstance(item.engagement.get(k), bool)]
    return sum(vals) if vals else None


def _median(xs: list[int]) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    m = len(xs) // 2
    return float(xs[m]) if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2


def _host(link: str | None) -> str:
    try:
        return (urlsplit(link or "").hostname or "").lower().removeprefix("www.")
    except ValueError:  # a malformed link is no host
        return ""


def week_of(at: datetime) -> str:
    return (at.date() - timedelta(days=at.weekday())).isoformat()


def bio_roles(bio: str | None, dcfg: dict) -> list[str] | None:
    """The industries whose ROLE WORDS the bio names (`enough.role_words`), as whole
    words, case ignored. None when no bio was read (unknown, never "names none")."""
    if not isinstance(bio, str):
        return None
    return sorted(d for d, words in dcfg["enough"]["role_words"].items()
                  if any(re.search(rf"(?<![A-Za-z0-9]){re.escape(w)}(?![A-Za-z0-9])", bio,
                                   re.I) for w in words))


_PHRASE_DROP = re.compile(r"https?://\S+|[#@]\S+")
_PHRASE_WORD = re.compile(r"[a-z0-9']+")


def same_pattern_posts(posts: list, n: int = 3) -> int:
    """How many of `posts` share the phrase that recurs most: the posts containing the
    commonest run of `n` words (case folded; links, #tags and @names left out), each
    post counted once. 0 when no phrase is in two posts. Only the count leaves here:
    the phrase is post text, and post text is stored nowhere."""
    seen: Counter = Counter()
    for it in posts:
        w = _PHRASE_WORD.findall(_PHRASE_DROP.sub(" ", (it.text or "").lower()))
        seen.update({" ".join(w[i:i + n]) for i in range(len(w) - n + 1)})
    top = max(seen.values(), default=0)
    return top if top >= 2 else 0


def account_counts(items: list, results: dict, *, dcfg: dict, cfg: Config, platform: str,
                   handle: str | None, profile: dict | None, created_at: datetime | None,
                   truncated: bool | None, replies_to_others: int | None,
                   now: datetime) -> tuple[dict, list[str], list[str]]:
    """(counts, junk reasons, labels) for one account whose lookup answered.

    `counts` is everything later steps and the page read: how much it posts, its valid
    AI posts, the ones that name an industry, "also mentions" by industry, the facts
    told to the model and the profile. `junk reasons` non-empty: dropped for good at
    step 5. `labels` never drop.

    A VALID AI POST: its own post (no reply, no repost - reposts never reach here),
    dated inside the lookback, kept by every post rule. NOTHING HERE JUDGES WHETHER A
    POST IS REAL WORK."""
    from collect.industry_ai.rules import domain_terms_found

    j, lb = dcfg["junk"], dcfg["labels"]
    dated = [it for it in items if it.created_at
             and results[it.id].reason != "outside_window"]
    own = [it for it in dated if not it.reply_to]
    replies = len(dated) - len(own) + int(replies_to_others or 0)
    posted = len(own) + replies
    valid = [it for it in own if results[it.id].verdict == "kept"]
    # Each valid AI post's industries, named well enough (`named_industries`).
    industries_of = {it.id: named_industries(results[it.id], it.text, dcfg, cfg)
                     for it in valid}
    named = [it for it in valid if industries_of[it.id]]
    n, why = _junk_shares(own, results, dcfg, cfg)

    times = sorted(it.created_at for it in own)
    span = (times[-1] - times[0]).total_seconds() / 86400 if len(times) >= 2 else None
    # The rate over at least `rate_min_posts` posts AND at least a day: a burst of 25
    # posts in an hour scaled to a day would read as 600 a day.
    rate = (round(len(times) / span, 1)
            if span is not None and span >= 1 and len(times) >= int(j["rate_min_posts"])
            else None)
    if rate is not None and rate > int(j["max_posts_per_day"]):
        why.append("posts_flood")
    mostly_replies = (posted >= int(j["min_posts"])
                      and len(own) / posted < float(lb["min_own_share"]))

    bio = (profile or {}).get("bio") if profile is not None else None
    br = j["brand"]
    i_re, we_re = re.compile(br["i_pattern"], re.I), re.compile(br["we_pattern"], re.I)
    i_voice = sum(1 for it in own if i_re.search(it.body or ""))
    we_only = sum(1 for it in own
                  if not i_re.search(it.body or "") and we_re.search(it.body or ""))
    voiced = i_voice + we_only
    bio_brand = (any(re.search(x, bio, re.I) for x in br["bio_patterns"])
                 if isinstance(bio, str) else None)
    we_share = _share(we_only, voiced)
    if not i_voice and (bio_brand or (voiced >= int(br["min_voiced"])
                                      and we_share > float(br["we_share_above"]))):
        why.append("brand_account")
    clustered = [it for it in valid
                 if any(f == CLUSTER_FLAGS[0] or f.startswith(CLUSTER_FLAGS[1])
                        for f in results[it.id].flags)]
    first_person = [it for it in valid if FIRST_PERSON_FLAG in results[it.id].flags]
    if (len(valid) >= int(j["min_posts"]) and len(clustered) == len(valid)
            and not first_person):
        why.append("one_product")

    labels = []
    news = sum(results[it.id].content_type == "news" for it in valid)
    if len(valid) >= int(j["min_posts"]) and news / len(valid) > float(lb["news_above"]):
        labels.append("news_account")
    prof = profile or {}
    fo, fi = prof.get("followers"), prof.get("following")
    if (isinstance(fo, int) and isinstance(fi, int)
            and fi >= int(lb["follow_farm_min_following"])
            and fo < fi * float(lb["follow_farm_max_ratio"])):
        labels.append("follow_farm")
    if isinstance(bio, str) and any(re.search(x, bio, re.I)
                                    for x in lb["selling_bio_patterns"]):
        labels.append("selling_bio")
    if (isinstance(bio, str) and not bio.strip() and handle
            and sum(ch.isdigit() for ch in handle) >= int(lb["faceless_min_digits"])):
        labels.append("faceless")
    age = (now - created_at).days if created_at else None
    if age is not None and age < int(lb["emerging_account_days"]):
        labels.append("emerging")
    if truncated:
        labels.append("cut_off")
    if mostly_replies:
        # A label since 2026-12-16, never a drop: step 6 asks for enough own posts.
        labels.append("mostly_replies")
    biz = sum(1 for it in valid if ai_business(it.text, dcfg))
    if valid and biz / len(valid) > float(dcfg["enough"]["ai_business"]["account_share"]):
        labels.append("ai_business")
    pattern = same_pattern_posts(own)
    if (len(own) >= int(lb["pattern_min_posts"])
            and pattern / len(own) >= float(lb["pattern_share"])):
        labels.append("same_pattern")

    hosts = Counter(h for it in own if (h := _host(it.link)))
    name = (handle or "").lower().lstrip("@").split(".")[0]
    low_bio = bio.lower() if isinstance(bio, str) else ""
    own_hosts = {h for h in hosts if h not in _NOT_OWN_HOSTS and not any(
        h.endswith("." + x) for x in _NOT_OWN_HOSTS) and (
        (len(name) >= 4 and name in h.replace("-", "").replace(".", "")) or h in low_bio)}
    eng = [e for e in (engagement_of(it) for it in own) if e is not None]
    also = {d: k for d in dcfg["search"]["domains"] if d in cfg.domains
            and (k := sum(bool(domain_terms_found(text_of(it), cfg.domains[d], cfg))
                          for it in own))}
    # THE MAIN INDUSTRY (disc-6): its valid AI posts that name an industry in their own
    # words, counted per industry. A post naming two counts for both.
    per = Counter(d for it in named for d in industries_of[it.id])
    industry_counts = dict(sorted(per.items(), key=lambda kv: (-kv[1], kv[0])))
    counts = {
        "platform": platform,
        "posted": posted, "own_posts": len(own), "replies": replies,
        "valid_ai_posts": len(valid), "industry_posts": len(named),
        # Code's count by industry, most first, and the top one (a tie goes to the
        # name): the middle of the trace keyword -> code -> model.
        "industry_counts": industry_counts,
        "main_industry": next(iter(industry_counts), None),
        "first_person": len(first_person),
        "weeks": len({week_of(it.created_at) for it in own}),
        "truncated": truncated,
        "junk": {**n, "posts_per_day": rate, "i_voice": i_voice, "we_only": we_only,
                 "we_share": we_share, "bio_brand": bio_brand, "one_product": len(clustered)},
        "news": news,
        # "Also mentions": the account's own posts naming each industry's terms. It
        # says the account TALKS about an industry, not that it applies AI there.
        "also_mentions": dict(sorted(also.items(), key=lambda kv: (-kv[1], kv[0]))),
        "bio_roles": bio_roles(bio, dcfg),
        "facts": {
            "followers": fo, "following": fi, "posts_total": prof.get("posts_count"),
            "account_age_days": age, "posts_per_day": rate,
            "engagement_median": _median(eng), "engagement_posts": len(eng),
            "own_posts_read": len(own),
            "same_pattern_posts": pattern,
            "ai_business_posts": biz, "valid_ai_posts": len(valid),
            # Selling seen by code (J6 caps only when there is some, disc-6).
            "selling_posts": n["selling"],
            "selling_bio": "selling_bio" in labels,
            "with_link": sum(1 for it in own if _host(it.link)),
            "to_own_sites": sum(1 for it in own if _host(it.link) in own_hosts),
            "top_link_hosts": hosts.most_common(3),
        },
        "profile": ({"bio": bio[:500] if isinstance(bio, str) else None,
                     "followers": fo, "following": fi,
                     "posts_count": prof.get("posts_count"),
                     "found_on": prof.get("found_on")} if profile is not None else None),
    }
    return counts, list(dict.fromkeys(why)), labels


def industry_ok(counts: dict, dcfg: dict) -> bool | None:
    """THE MAIN-INDUSTRY CHECK (disc-6): at least `enough.min_industry_posts` valid AI
    posts naming ONE industry in their own words, or a bio naming that industry's role
    words and at least `enough.role_industry_posts` such posts. An unread bio cannot
    pass the role path, and cannot fail it: the posts alone decide then."""
    en = dcfg["enough"]
    per = counts.get("industry_counts") or {}
    if max(per.values(), default=0) >= int(en["min_industry_posts"]):
        return True
    roles = counts.get("bio_roles") or []
    return any(per.get(d, 0) >= int(en["role_industry_posts"]) for d in roles)


def audience_short(platform: str, audience: dict | None, dcfg: dict) -> list[str]:
    """THE AUDIENCE CHECK BEFORE THE LOOKUP (2026-12-17): step 6's follower and
    posts-in-all floors (`enough.audience`), read from what the search or the free bio
    read already returned, so an account under them costs no lookup. The same floors
    as step 6, so it sets aside no account step 6 would have passed. An unknown count
    fires nothing (rule 6). The median engagement needs the account's posts and stays
    at step 6."""
    au = dcfg["enough"]["audience"][platform]
    a = audience or {}
    why = []
    if isinstance(a.get("followers"), int) and a["followers"] < int(au["followers_under"]):
        why.append("few_followers")
    if isinstance(a.get("posts_total"), int) and a["posts_total"] < int(au["posts_under"]):
        why.append("few_posts")
    return why


def enough(counts: dict, dcfg: dict) -> list[str]:
    """STEP 6, counts only: why an account is NOT sent to the model, or [] when it is.
    `few_industry_posts` is unmeasured (rule 8): its set-asides go first on the audit
    list."""
    en = dcfg["enough"]
    why = []
    if counts["own_posts"] < int(en["min_own_posts"][counts["platform"]]):
        why.append("too_few_own_posts")
    if counts["valid_ai_posts"] < int(en["min_ai_posts"]):
        why.append("too_few_ai_posts")
    in_industry = industry_ok(counts, dcfg)
    if not in_industry:
        why.append("few_industry_posts")
    # THE AUDIENCE CHECKS, each one alone: the profile's followers and posts in all,
    # and the median engagement of its own posts read - with its own limit for an
    # account that passed the industry check. An unknown (no profile read, no
    # engagement reported) fires none of them (rule 6).
    au = en["audience"][counts["platform"]]
    f = counts.get("facts") or {}
    followers, total, eng = f.get("followers"), f.get("posts_total"), f.get("engagement_median")
    if isinstance(followers, int) and followers < int(au["followers_under"]):
        why.append("few_followers")
    if isinstance(total, int) and total < int(au["posts_under"]):
        why.append("few_posts")
    limit = au["industry_engagement_at_most" if in_industry else "engagement_at_most"]
    if eng is not None and eng <= float(limit):
        why.append("low_engagement")
    return why


#: The one step-6 reason an AI expert may have been set aside for.
AI_EXPERT_FROM = ("few_industry_posts",)


def ai_expert_short(counts: dict, dcfg: dict) -> list[str]:
    """THE AI EXPERTS LIST (Parvathi, 2026-12-18): what an account set aside at step 6
    for `few_industry_posts` alone falls short of on `enough.ai_experts`, or [] when it
    joins the list, by code with no model call. An unknown follower count or median
    engagement meets nothing (rule 6): the list stands on reach it can see."""
    ae = dcfg["enough"]["ai_experts"]
    if not ae["enabled"]:
        return ["ai_experts_off"]
    v = ae[counts["platform"]]
    f = counts.get("facts") or {}
    own = counts.get("own_posts") or 0
    ai = counts.get("valid_ai_posts") or 0
    why = []
    followers, eng = f.get("followers"), f.get("engagement_median")
    if not isinstance(followers, int) or isinstance(followers, bool):
        why.append("followers_unknown")
    elif followers < int(v["followers_at_least"]):
        why.append("under_expert_followers")
    if not isinstance(eng, (int, float)) or isinstance(eng, bool):
        why.append("engagement_unknown")
    elif eng < float(v["engagement_at_least"]):
        why.append("under_expert_engagement")
    if ai < int(v["ai_posts_at_least"]):
        why.append("too_few_expert_ai_posts")
    if not own or ai / own < float(v["ai_share_at_least"]):
        why.append("low_ai_share")
    if f.get("selling_bio"):
        why.append("selling_bio")
    # A share needs `junk.min_flagged_posts` posts of its kind, as junk's shares do: on
    # 9 posts read one selling post was 11% and failed an account (mardehaym, 2026-12-18).
    selling = f.get("selling_posts") or 0
    if (own and selling >= int(dcfg["junk"]["min_flagged_posts"])
            and selling / own > float(v["selling_share_at_most"])):
        why.append("selling_posts")
    return why


# ── step 7: which posts the model reads ──────────────────────────────────────────────


def judge_posts(items: list, results: dict, dcfg: dict, cfg: Config, *, seed: str,
                main: str | None) -> list[dict]:
    """THE POSTS THE MODEL READS for one account, NUMBERED BY CODE: up to
    `judge.ai_posts` valid AI posts - posts naming `main` (code's main industry) well
    first, then posts naming any industry well, then first-person posts, then newest
    (2026-12-17: the model rated the first run's healthcare account 5 from posts that
    were mostly not about healthcare) - marked `ai`, then up to `judge.sample_posts` of its
    other own posts drawn at random (seeded by the run and the account, so a re-run
    draws the same) marked `sample`. Each: {n, mark, id, url, text, at}. The model
    answers with numbers; the text never leaves this run except the openings code
    keeps as evidence (`judge.evidence_posts`)."""
    jd = dcfg["judge"]
    own = [it for it in items if it.created_at and not it.reply_to
           and results[it.id].reason != "outside_window"]
    valid = [it for it in own if results[it.id].verdict == "kept"]
    names = {it.id: named_industries(results[it.id], it.text, dcfg, cfg) for it in valid}
    valid.sort(key=lambda it: (main not in names[it.id], not names[it.id],
                               FIRST_PERSON_FLAG not in results[it.id].flags,
                               -it.created_at.timestamp()))
    ai = valid[: int(jd["ai_posts"])]
    taken = {it.id for it in ai}
    rest = sorted((it for it in own if it.id not in taken and text_of(it)),
                  key=lambda it: it.id)
    sample = random.Random(seed).sample(rest, min(int(jd["sample_posts"]), len(rest)))
    return [{"n": i, "mark": mark, "id": it.id, "url": it.url, "text": text_of(it),
             "at": it.created_at}
            for i, (mark, it) in enumerate([*(("ai", it) for it in ai),
                                            *(("sample", it) for it in sample)], 1)]


def as_json(obj: Any) -> str:
    """JSON for the run's event file and jsonb columns: times as ISO text, sets
    sorted, every string `storable`."""
    def clean(o):
        if isinstance(o, dict):
            return {storable(k): clean(v) for k, v in o.items()}
        if isinstance(o, (list, tuple)):
            return [clean(v) for v in o]
        if isinstance(o, (set, frozenset)):
            return sorted(clean(v) for v in o)
        return storable(o)

    class _Enc(json.JSONEncoder):
        def default(self, o):
            if isinstance(o, datetime):
                return o.isoformat()
            return super().default(o)

    return json.dumps(clean(obj), cls=_Enc, ensure_ascii=False)
