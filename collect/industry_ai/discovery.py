"""ACCOUNT DISCOVERY (PROPOSED, feat/iai-account-discovery, Parvathi 2026-12-10).

Keyword searches find POSTS; their AUTHORS become candidate accounts for AI Watch.
Pure code: no database and no model here. scripts/run_account_discovery.py runs it,
stores what it returns; the quality judge is judge/industry_ai/discovery_judge.py.

STAGES (plan ai-watch-account-discovery-plan.md §4):
  A  the board's own post rules (`pipeline.evaluate`) over what a search returned
  B  free checks per author over the search results: LABELS (selling, one product)
  -  the lookup queue: 80% in order of exact counts, 20% at random (`lookup_order`)
  C  one search of each queued account's own recent posts, the same rules over them,
     and the score's INPUTS and the stage C LABELS (`account_inputs`)

NEVER: a stored post (D1), a read of the stored backlog, the score itself (rule 3:
judge/ computes it where the list is read). A looked-up account's public profile (bio,
followers) is kept in its inputs for the B part. `known` and `exists` filter; the
`set_aside` checks set an account aside (a recorded departure from rule 8, CLAUDE.md);
every other check labels.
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
from collect.industry_ai.rules import Item, review_flags

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "contract" / "account_discovery.yaml"

#: The platforms discovery reads: people on X and Bluesky, COMMUNITIES (subreddits) on
#: Reddit (2026-12-11). Hacker News, dev.to, GitHub and Instagram are left out.
PLATFORMS = ("x", "bluesky", "reddit", "devto")
#: Platforms whose candidates are COMMUNITIES (a subreddit), not people (2026-12-11).
COMMUNITY_PLATFORMS = ("reddit",)
#: Labels about a PERSON, never asked of a community: a community has many authors.
PERSON_ONLY_LABELS = ("bot_listed", "heavy_poster", "one_product", "automation",
                      "brand_account")
#: Search arms: each has its own request cap (`search.max_requests`).
ARMS = ("x", "x_explore", "x_voice", "bluesky", "bluesky_voice", "reddit", "devto")
PRIORITY_TYPES = ("use_case", "tool_or_product", "research", "how_to")
#: The labels stage B sets from search results. Each run REPLACES them for the accounts
#: it saw; stage C keeps them when it relabels an account (scripts/run_account_discovery.py).
STAGE_B_LABELS = ("selling", "hiring", "bot_listed", "one_product", "heavy_poster",
                  # The PRE-SPEND checks (2026-12-11): stage C's set-aside checks asked
                  # early over the search results, under the same names.
                  "non_english", "copying", "link_only", "filler", "automation",
                  # Selling or hiring over fewer than `stage_b.min_posts` posts read: a
                  # label, ordered last in the lookup queue, never a set-aside.
                  "promo_post", "hiring_post",
                  # Engagement bait and listicles (2026-12-11, `stage_c.bait_above`).
                  "listicle")
#: Drop reasons that mean selling, counted per author (plan §2: a dropped post carries
#: no domain, so selling is counted over everything returned for the author). Hiring
#: and the bot list are NOT selling (review, 2026-12-10): they have labels of their own.
SELL_REASONS = frozenset({"signup_ad", "promo", "spam"})
HIRING_REASON = "hiring"
BOT_REASON = "bot"
#: The board's own author cluster (contract/industry_ai.yaml run.author_cluster): one
#: account's kept posts leading to one product. `one_product` reads these flags.
CLUSTER_FLAGS = ("cluster_lead", "cluster_of:")


def _promo(flags) -> bool:
    """A kept post's flags say promotion: any `promo_*` flag, or `for_sale`. Read by
    prefix, so a promo flag the board adds later counts here too (review, 2026-12-10:
    a hard-coded list would miss it silently)."""
    return any(f.startswith("promo_") or f == "for_sale" for f in flags)

#: Dedupe reasons that mean the author repeats or copies.
COPY_REASONS = frozenset({"repeat_post", "copied_post", "near_duplicate"})
#: Query keys this module gives the posts it fetches (never `iai:` or `watch:`, so the
#: board's rules treat them as keyword-found: an industry term is needed).
SEARCH_KEY = "disc:"
LOOKUP_KEY = "disc:lookup:"

_TOP = {"pipeline_version", "search", "stage_b", "evidence", "set_aside", "qualify",
        "community", "account_signals", "snowball", "brand", "lookup", "stage_c", "score",
        "judge", "publish", "retention"}
#: Every label stage C (`account_inputs`) can set. `low_relevance` and `not_repeat`
#: became the `qualify` gate (2026-12-11).
STAGE_C_LABELS = ("lookup_failed", "no_recent_posts", "selling", "copying", "non_english",
                  "filler", "link_only", "news_account", "automation", "emerging",
                  "brand_account", "listicle",
                  # From the profile (2026-12-11, `account_signals`).
                  "follow_farm", "posts_flood", "selling_bio", "faceless",
                  # Its own posts under `stage_c.min_own_share` of what it posts.
                  "mostly_replies")
#: Labels the run script sets on a stored account after `qualify` (2026-12-11): a cut-off
#: lookup whose weeks were not all read, and an account that qualified before and no
#: longer does. Information, never a drop.
RECHECK_LABELS = ("weeks_unread", "went_quiet")
#: Why a looked-up account did not qualify (`qualify`), as recorded in `iai_set_aside`.
QUALIFY_REASONS = ("no_recent_posts", "too_few_on_topic", "too_few_weeks",
                   "too_few_weeks_read", "low_share", "no_real_work", "one_product",
                   "brand_account", "too_few_discussions", "too_few_discussion_weeks",
                   "selling_post", "too_few_authors",
                   # A community's quality (2026-12-11, `community`).
                   "few_comments", "one_poster_dominates", "heavily_removed",
                   # Under `qualify.min_originals` of its own posts read (2026-12-11).
                   "too_few_own_posts",
                   # The score gate before the judge, and too few posts to show it (rework).
                   "below_score_gate", "too_little_to_judge")
#: The reasons that are FLOORS (`qualify`'s counts): with `qualify.judge_decides` they
#: order the judge's queue and drop nobody, so an account dropped by them alone before
#: is looked up and judged again (`requeue_floor_failures` in the run script).
FLOOR_REASONS = frozenset({"low_share", "too_few_on_topic", "too_few_weeks",
                           "too_few_weeks_read", "no_real_work", "too_few_discussions",
                           "too_few_discussion_weeks", "selling_post", "below_score_gate"})
#: How an account qualified in a domain (`qualify`). `ai_posts`: with
#: `qualify.judge_decides`, on-topic posts but neither route's counts - the judge reads it.
ROUTES = ("real_work", "discussion", "ai_posts")
_QUALIFY = {"min_originals", "min_on_topic", "min_weeks", "min_share", "min_real_work",
            "platform_overrides", "discussion",
            "bio_ai_posts", "bio_max_per_kept",
            "judge_decides", "judge_min_on_topic", "account_ai_posts"}
_BRAND = {"bio_patterns", "we_pattern", "i_pattern", "we_share_above", "min_posts"}
_SEARCH = {"window_days", "x_pages", "x_ai_words", "max_requests", "stop_after_failures",
           "devto_pace", "voice_templates", "starter_packs", "bluesky_exclude",
           "bluesky_only", "domains", "window_overlap_hours", "default_platforms",
           "bluesky_voice_phrases", "retire_after_runs"}
_STAGE_B = {"selling_share", "hiring_share", "min_posts"}
_EVIDENCE = {"points", "weekly_cap", "carry_factor", "carry_weeks", "lookup_threshold"}
_EVIDENCE_POINTS = {"strong", "real_work", "kept", "multi_query", "referral"}
_LOOKUP = {"max_accounts", "x_pages", "x_ai_pages", "bluesky_pages", "reddit_pages",
           "devto_pages", "lookback_days", "random_share", "recheck_days",
           "max_sample_links"}
_STAGE_C = {"selling_above",
            "automation_posts_per_day", "automation_min_posts", "link_only_above",
            "copying_above", "filler_above",
            "non_english_above", "news_above", "emerging_account_days",
            "emerging_history_days", "evidence_hosts", "bait_above", "bait_patterns",
            "min_own_share"}
_SCORE = {"type_points", "p_scale", "p_min_posts", "c_bands", "f_bands", "v_bands",
          "first_hand_points", "b_points", "e_bands", "e_min_posts", "rank_min_parts",
          "m_bands", "rewards", "gate"}
#: The score parts code computes for the gate before the judge (`score.gate.parts`).
GATE_PARTS = ("P", "C", "F", "V")
#: Bluesky's getProfiles takes at most this many accounts a request.
PROFILES_PER_REQUEST = 25
_JUDGE = {"enabled", "model", "endpoint", "daily_budget_usd", "max_calls", "top_posts",
          "sample_posts", "min_posts", "max_chars", "max_quotes", "quote_min_chars",
          "keep_min_rating", "drop", "max_waits", "timeout_seconds", "stop_after_failures",
          "max_minutes", "instructions", "rating_scale", "categories"}
#: The labels the profile step can set (the rework's stage 3), before posts are read.
PROFILE_LABELS = ("follow_farm", "posts_flood", "selling_bio", "faceless")
_COMMUNITY = {"min_authors", "min_median_comments", "max_top_author_share",
              "max_removed_share", "skip"}
_SIGNALS = {"follow_farm_min_following", "follow_farm_max_ratio", "flood_posts_per_day",
            "faceless_min_digits", "selling_bio_patterns"}
_RETENTION = {"sighting_weeks", "candidate_days"}

_X_URL = re.compile(r"^https://(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/status/")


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


def _num(v: Any, where: str, *, whole: bool = False, share: bool = False) -> float:
    if isinstance(v, bool) or not isinstance(v, int if whole else (int, float)) or v <= 0:
        raise DiscoveryConfigError(f"{where} must be a positive {'whole ' if whole else ''}number")
    if share and v > 1:
        raise DiscoveryConfigError(f"{where} must be a share, at most 1")
    return v


def _bands(v: Any, where: str, *, share: bool) -> list:
    if not isinstance(v, list) or not v:
        raise DiscoveryConfigError(f"{where} must be a list of [threshold, points]")
    for b in v:
        if not (isinstance(b, list) and len(b) == 2):
            raise DiscoveryConfigError(f"{where}: {b!r} is not [threshold, points]")
        _num(b[0], f"{where} threshold", whole=not share, share=share)
        _num(b[1], f"{where} points", whole=True)
    if [b[0] for b in v] != sorted((b[0] for b in v), reverse=True):
        raise DiscoveryConfigError(f"{where} must run from the highest threshold down")
    return v


def _patterns(v: Any, where: str) -> None:
    if not isinstance(v, list) or not v:
        raise DiscoveryConfigError(f"{where} must be a non-empty list of patterns")
    for x in v:
        try:
            re.compile(x)
        except (re.error, TypeError) as e:
            raise DiscoveryConfigError(f"{where}: not a pattern: {x!r} ({e})") from e


def load(cfg: Config, path: Path | None = None) -> dict[str, Any]:
    """The discovery contract, checked against the board's own (`cfg`)."""
    raw = yaml.safe_load((path or CONTRACT).read_text(encoding="utf-8"))
    _exact(raw, _TOP, "account_discovery.yaml")
    if not isinstance(raw["pipeline_version"], str) or not raw["pipeline_version"].strip():
        raise DiscoveryConfigError("pipeline_version must be a non-empty string")
    s = _exact(raw["search"], _SEARCH, "search")
    for k in ("window_days", "x_pages", "stop_after_failures"):
        _num(s[k], f"search.{k}", whole=True)
    if not isinstance(s["x_ai_words"], str) or not s["x_ai_words"].strip():
        raise DiscoveryConfigError("search.x_ai_words must be a non-empty string")
    _num(s["window_overlap_hours"], "search.window_overlap_hours")
    _num(s["retire_after_runs"], "search.retire_after_runs", whole=True)
    if not isinstance(s["default_platforms"], list) or not s["default_platforms"] or not set(
            s["default_platforms"]) <= set(PLATFORMS):
        raise DiscoveryConfigError(f"search.default_platforms must list platforms of {PLATFORMS}")
    if not isinstance(s["bluesky_voice_phrases"], list) or not all(
            isinstance(x, str) and x.strip() for x in s["bluesky_voice_phrases"]):
        raise DiscoveryConfigError("search.bluesky_voice_phrases must be a list of phrases")
    dp = _exact(s["devto_pace"], {"min_seconds", "retry_wait_seconds"}, "search.devto_pace")
    for k in ("min_seconds", "retry_wait_seconds"):
        _num(dp[k], f"search.devto_pace.{k}")
    if not isinstance(s["voice_templates"], list) or not all(
            isinstance(t, str) and "{ai}" in t and "{terms}" in t for t in s["voice_templates"]):
        raise DiscoveryConfigError("search.voice_templates must be texts with {ai} and {terms}")
    sp = _exact(s["starter_packs"], {"max_packs", "max_members", "queries"},
                "search.starter_packs")
    for k in ("max_packs", "max_members"):
        _num(sp[k], f"search.starter_packs.{k}", whole=True)
    if not isinstance(sp["queries"], dict) or not all(
            isinstance(v, list) and all(isinstance(x, str) and x.strip() for x in v)
            for v in sp["queries"].values()):
        raise DiscoveryConfigError("search.starter_packs.queries must map domains to lists")
    _exact(s["max_requests"], set(ARMS), "search.max_requests")
    for arm in ARMS:
        _num(s["max_requests"][arm], f"search.max_requests.{arm}", whole=True)
    if not isinstance(s["bluesky_exclude"], list):
        raise DiscoveryConfigError("search.bluesky_exclude must be a list")
    if not isinstance(s["bluesky_only"], dict):
        raise DiscoveryConfigError("search.bluesky_only must be a mapping")
    active = set(cfg.active_domains)
    if not isinstance(s["domains"], dict) or not s["domains"]:
        raise DiscoveryConfigError("search.domains must name at least one domain")
    suffix = cfg.query_suffix.get("x", "")
    for d, q in s["domains"].items():
        if d not in active:
            raise DiscoveryConfigError(f"search.domains.{d} is not an active domain of "
                                       "contract/industry_ai.yaml")
        _exact(q, {"x", "x_explore"}, f"search.domains.{d}")
        for arm in ("x", "x_explore"):
            if not isinstance(q[arm], list) or not all(isinstance(x, str) and x.strip()
                                                       for x in q[arm]):
                raise DiscoveryConfigError(f"search.domains.{d}.{arm} must be a list of queries")
            for x in q[arm]:
                full = " ".join(p for p in (x, s["x_ai_words"], suffix) if p)
                if len(full) > MAX_QUERY_CHARS:
                    raise DiscoveryConfigError(
                        f"search.domains.{d}.{arm}: {len(full)} characters with the AI words "
                        f"and the X suffix, over X's {MAX_QUERY_CHARS}: {x[:60]!r}")
        for t in s["voice_templates"] if isinstance(s["voice_templates"], list) else []:
            full = f"{voice_query(t, s, q)} {suffix}".strip()
            if len(full) > MAX_QUERY_CHARS:
                raise DiscoveryConfigError(
                    f"search.voice_templates: {len(full)} characters for {d}, over X's "
                    f"{MAX_QUERY_CHARS}: {t[:50]!r}")
    if not all(isinstance(x, str) and x.strip() for x in s["bluesky_exclude"]):
        raise DiscoveryConfigError("search.bluesky_exclude must be a list of queries")
    for d in s["starter_packs"]["queries"]:
        if d not in s["domains"]:
            raise DiscoveryConfigError(f"search.starter_packs.queries.{d} is not a discovery "
                                       "domain")
    for d, qs in s["bluesky_only"].items():
        if d not in s["domains"]:
            raise DiscoveryConfigError(f"search.bluesky_only.{d} is not a discovery domain")
        if not isinstance(qs, list) or not qs or not all(isinstance(x, str) and x.strip()
                                                         for x in qs):
            raise DiscoveryConfigError(f"search.bluesky_only.{d} must be a non-empty list "
                                       "of queries")
    sa = _exact(raw["set_aside"], {"search", "profile", "lookup"}, "set_aside")
    for stage, allowed in (("search", STAGE_B_LABELS), ("profile", PROFILE_LABELS),
                           ("lookup", STAGE_C_LABELS)):
        if not isinstance(sa[stage], list) or not all(x in allowed for x in sa[stage]):
            raise DiscoveryConfigError(f"set_aside.{stage} must list labels of {allowed}")
    b = _exact(raw["stage_b"], _STAGE_B, "stage_b")
    for k in ("selling_share", "hiring_share"):
        _num(b[k], f"stage_b.{k}", share=True)
    _num(b["min_posts"], "stage_b.min_posts", whole=True)
    qf = _exact(raw["qualify"], _QUALIFY, "qualify")
    for k in ("min_originals", "min_on_topic", "min_weeks", "min_real_work"):
        _num(qf[k], f"qualify.{k}", whole=True)
    _num(qf["min_share"], "qualify.min_share", share=True)
    if not isinstance(qf["platform_overrides"], dict):
        raise DiscoveryConfigError("qualify.platform_overrides must be a mapping")
    for plat, over in qf["platform_overrides"].items():
        if plat not in PLATFORMS or not isinstance(over, dict) or not set(over) <= {
                "min_originals", "min_on_topic", "min_weeks", "min_share", "min_real_work"}:
            raise DiscoveryConfigError(f"qualify.platform_overrides.{plat} may set only the "
                                       "floors of qualify")
    qd = _exact(qf["discussion"], {"min_posts", "min_weeks", "min_words"},
                "qualify.discussion")
    for k in ("min_posts", "min_weeks", "min_words"):
        _num(qd[k], f"qualify.discussion.{k}", whole=True)
    if not isinstance(qf["bio_ai_posts"], bool):
        raise DiscoveryConfigError("qualify.bio_ai_posts must be true or false")
    _num(qf["bio_max_per_kept"], "qualify.bio_max_per_kept")
    for k in ("judge_decides", "account_ai_posts"):
        if not isinstance(qf[k], bool):
            raise DiscoveryConfigError(f"qualify.{k} must be true or false")
    _num(qf["judge_min_on_topic"], "qualify.judge_min_on_topic", whole=True)
    br = _exact(raw["brand"], _BRAND, "brand")
    if not isinstance(br["bio_patterns"], list) or not br["bio_patterns"]:
        raise DiscoveryConfigError("brand.bio_patterns must be a non-empty list")
    for k, pats in (("bio_patterns", br["bio_patterns"]), ("we_pattern", [br["we_pattern"]]),
                    ("i_pattern", [br["i_pattern"]])):
        for x in pats:
            try:
                re.compile(x)
            except (re.error, TypeError) as e:
                raise DiscoveryConfigError(f"brand.{k}: not a pattern: {x!r} ({e})") from e
    _num(br["we_share_above"], "brand.we_share_above", share=True)
    _num(br["min_posts"], "brand.min_posts", whole=True)
    lk = _exact(raw["lookup"], _LOOKUP, "lookup")
    _exact(lk["max_accounts"], set(PLATFORMS), "lookup.max_accounts")
    for p in PLATFORMS:
        _num(lk["max_accounts"][p], f"lookup.max_accounts.{p}", whole=True)
    for k in ("x_pages", "x_ai_pages", "bluesky_pages", "reddit_pages", "devto_pages",
              "lookback_days",
              "recheck_days", "max_sample_links"):
        _num(lk[k], f"lookup.{k}", whole=True)
    _num(lk["random_share"], "lookup.random_share", share=True)
    c = _exact(raw["stage_c"], _STAGE_C, "stage_c")
    for k in ("automation_posts_per_day", "automation_min_posts", "emerging_account_days",
              "emerging_history_days"):
        _num(c[k], f"stage_c.{k}", whole=True)
    for k in ("selling_above", "link_only_above", "copying_above",
              "filler_above", "non_english_above", "news_above", "bait_above",
              "min_own_share"):
        _num(c[k], f"stage_c.{k}", share=True)
    _patterns(c["bait_patterns"], "stage_c.bait_patterns")
    if not isinstance(c["evidence_hosts"], list) or not c["evidence_hosts"] or not all(
            isinstance(h, str) and h.strip() and "/" not in h for h in c["evidence_hosts"]):
        raise DiscoveryConfigError("stage_c.evidence_hosts must be a non-empty list of "
                                   "host names (no scheme, no path)")
    sc = _exact(raw["score"], _SCORE, "score")
    _exact(sc["type_points"], set(PRIORITY_TYPES), "score.type_points")
    for t in PRIORITY_TYPES:
        _num(sc["type_points"][t], f"score.type_points.{t}", whole=True)
    _num(sc["p_scale"], "score.p_scale", whole=True)
    _num(sc["p_min_posts"], "score.p_min_posts", whole=True)
    _num(sc["first_hand_points"], "score.first_hand_points", whole=True)
    _bands(sc["c_bands"], "score.c_bands", share=False)
    _bands(sc["f_bands"], "score.f_bands", share=True)
    _bands(sc["v_bands"], "score.v_bands", share=True)
    _bands(sc["e_bands"], "score.e_bands", share=False)
    _bands(sc["m_bands"], "score.m_bands", share=False)
    _exact(sc["b_points"], {"ai_term", "industry_term"}, "score.b_points")
    for k in ("ai_term", "industry_term"):
        _num(sc["b_points"][k], f"score.b_points.{k}", whole=True)
    _num(sc["e_min_posts"], "score.e_min_posts", whole=True)
    _num(sc["rank_min_parts"], "score.rank_min_parts", whole=True)
    if sc["rank_min_parts"] > 7:
        raise DiscoveryConfigError("score.rank_min_parts is a count of the seven parts")
    if not isinstance(sc["rewards"], str) or not sc["rewards"].strip():
        raise DiscoveryConfigError("score.rewards must say in words what the order rewards")
    jd = _exact(raw["judge"], _JUDGE, "judge")
    if not isinstance(jd["enabled"], bool):
        raise DiscoveryConfigError("judge.enabled must be true or false")
    for k in ("model", "endpoint", "instructions"):
        if not isinstance(jd[k], str) or not jd[k].strip():
            raise DiscoveryConfigError(f"judge.{k} must be text")
    _num(jd["daily_budget_usd"], "judge.daily_budget_usd")
    for k in ("max_calls", "top_posts", "sample_posts", "min_posts", "max_chars",
              "max_quotes", "quote_min_chars", "keep_min_rating", "max_waits",
              "timeout_seconds", "stop_after_failures", "max_minutes"):
        _num(jd[k], f"judge.{k}", whole=True)
    if int(jd["min_posts"]) > int(jd["top_posts"]) + int(jd["sample_posts"]):
        raise DiscoveryConfigError("judge.min_posts cannot be over top_posts + sample_posts")
    dr = _exact(jd["drop"], {"fails_in_a_row", "points"}, "judge.drop")
    for k in ("fails_in_a_row", "points"):
        _num(dr[k], f"judge.drop.{k}", whole=True)
    if sorted(jd["rating_scale"]) != [1, 2, 3, 4, 5] or not all(
            isinstance(v, str) and v.strip() for v in jd["rating_scale"].values()):
        raise DiscoveryConfigError("judge.rating_scale must describe each rating 1 to 5")
    if not 1 <= int(jd["keep_min_rating"]) <= 5:
        raise DiscoveryConfigError("judge.keep_min_rating must be a rating 1 to 5")
    if not isinstance(jd["categories"], dict) or len(jd["categories"]) < 2 or not all(
            re.fullmatch(r"[a-z_]+", k) and isinstance(v, str) and v.strip()
            for k, v in jd["categories"].items()):
        raise DiscoveryConfigError("judge.categories must name at least two categories")
    ev = _exact(raw["evidence"], _EVIDENCE, "evidence")
    _exact(ev["points"], _EVIDENCE_POINTS, "evidence.points")
    for k in _EVIDENCE_POINTS:
        _num(ev["points"][k], f"evidence.points.{k}")
    _num(ev["weekly_cap"], "evidence.weekly_cap")
    _num(ev["carry_factor"], "evidence.carry_factor", share=True)
    _num(ev["carry_weeks"], "evidence.carry_weeks", whole=True)
    _exact(ev["lookup_threshold"], set(PLATFORMS), "evidence.lookup_threshold")
    for p in PLATFORMS:
        _num(ev["lookup_threshold"][p], f"evidence.lookup_threshold.{p}")
    g = _exact(sc["gate"], {"parts", "min_known", "min_points", "drop"}, "score.gate")
    if not isinstance(g["drop"], bool):
        raise DiscoveryConfigError("score.gate.drop must be true or false")
    if not isinstance(g["parts"], list) or not g["parts"] or not set(g["parts"]) <= set(
            GATE_PARTS):
        raise DiscoveryConfigError(f"score.gate.parts must list parts of {GATE_PARTS}")
    _num(g["min_known"], "score.gate.min_known", whole=True)
    _num(g["min_points"], "score.gate.min_points")
    if int(g["min_known"]) > len(g["parts"]):
        raise DiscoveryConfigError("score.gate.min_known cannot be over its parts")
    cm = _exact(raw["community"], _COMMUNITY, "community")
    for k in ("min_authors", "min_median_comments"):
        _num(cm[k], f"community.{k}", whole=True)
    for k in ("max_top_author_share", "max_removed_share"):
        _num(cm[k], f"community.{k}", share=True)
    if not isinstance(cm["skip"], list) or not all(isinstance(x, str) and x == x.lower()
                                                   for x in cm["skip"]):
        raise DiscoveryConfigError("community.skip must list subreddit names in lower case")
    sg = _exact(raw["account_signals"], _SIGNALS, "account_signals")
    for k in ("follow_farm_min_following", "flood_posts_per_day", "faceless_min_digits"):
        _num(sg[k], f"account_signals.{k}", whole=True)
    _num(sg["follow_farm_max_ratio"], "account_signals.follow_farm_max_ratio", share=True)
    _patterns(sg["selling_bio_patterns"], "account_signals.selling_bio_patterns")
    sb = _exact(raw["snowball"], {"min_referrers", "max_new_per_run", "max_curated_per_run"},
                "snowball")
    for k in ("min_referrers", "max_new_per_run", "max_curated_per_run"):
        _num(sb[k], f"snowball.{k}", whole=True)
    pb = _exact(raw["publish"], {"database_env"}, "publish")
    if not isinstance(pb["database_env"], str) or not re.fullmatch(r"[A-Z][A-Z0-9_]*",
                                                                    pb["database_env"]):
        raise DiscoveryConfigError("publish.database_env must name an environment variable")
    r = _exact(raw["retention"], _RETENTION, "retention")
    for k in _RETENTION:
        _num(r[k], f"retention.{k}", whole=True)
    return raw


# ── the plan: which searches a run makes ─────────────────────────────────────────────


@dataclass(frozen=True)
class Planned:
    domain: str
    arm: str        # x | x_explore | bluesky
    platform: str   # x | bluesky
    query: str      # as sent, before the board's X suffix

    @property
    def key(self) -> str:
        return f"{SEARCH_KEY}{self.domain}:{self.arm}:{self.query}"


def voice_query(template: str, s: dict, q: dict) -> str:
    """One first-person or tutorial X query: the template with the AI words and the
    domain's SHORTEST X query (the one that leaves the most room under X's limit)."""
    terms = min([*q["x"], *q["x_explore"]], key=len)
    return template.replace("{ai}", s["x_ai_words"]).replace("{terms}", terms)


def plan(dcfg: dict, cfg: Config, *, platforms: tuple[str, ...] = PLATFORMS) -> list[Planned]:
    """Every search a run would make, domain by domain. No network."""
    s = dcfg["search"]
    out: list[Planned] = []
    excluded = {q.lower() for q in s["bluesky_exclude"]}
    for d, q in s["domains"].items():
        if "x" in platforms:
            out += [Planned(d, "x", "x", f"{x} {s['x_ai_words']}") for x in q["x"]]
            out += [Planned(d, "x_explore", "x", f"{x} {s['x_ai_words']}")
                    for x in q["x_explore"]]
            out += [Planned(d, "x_voice", "x", voice_query(t, s, q))
                    for t in s["voice_templates"]]
        if "bluesky" in platforms:
            if d in s["bluesky_only"]:
                bq = list(s["bluesky_only"][d])
            else:
                dom = cfg.domains[d]
                bq = list(dom.terms.queries["bluesky"]["search"])
                for g in dom.groups.values():
                    bq += list(g.terms.queries["bluesky"]["search"])
            seen = set()
            for x in bq:
                if x.lower() in excluded or x.lower() in seen:
                    continue
                seen.add(x.lower())
                out.append(Planned(d, "bluesky", "bluesky", x))
            # FIRST-PERSON SEARCHES ON BLUESKY (rework fix 1): Bluesky has no OR, so each
            # phrase is its own search, with the industry's first Bluesky term.
            first = next((x for x in bq if x.lower() not in excluded), None)
            if first:
                out += [Planned(d, "bluesky_voice", "bluesky", f"{ph} {first}")
                        for ph in s["bluesky_voice_phrases"]]
        if "reddit" in platforms:
            # THE BOARD'S OWN REDDIT KEYWORD SEARCHES for the domain and its groups, as
            # the keyword harvest sends them (2026-12-11).
            dom = cfg.domains[d]
            rq = list((dom.terms.queries.get("reddit") or {}).get("search") or [])
            for g in dom.groups.values():
                rq += list((g.terms.queries.get("reddit") or {}).get("search") or [])
            seen = set()
            for x in rq:
                if x.lower() not in seen:
                    seen.add(x.lower())
                    out.append(Planned(d, "reddit", "reddit", x))
        if "devto" in platforms:
            # THE BOARD'S OWN DEV.TO SEARCHES for the domain and its groups (2026-12-11).
            dom = cfg.domains[d]
            vq = list((dom.terms.queries.get("devto") or {}).get("search") or [])
            for g in dom.groups.values():
                vq += list((g.terms.queries.get("devto") or {}).get("search") or [])
            seen = set()
            for x in vq:
                if x.lower() not in seen:
                    seen.add(x.lower())
                    out.append(Planned(d, "devto", "devto", x))
    return out


def known_subreddits(cfg: Config) -> set[str]:
    """The subreddits the board already reads (its watch list and every domain's and
    group's listed subreddits), lower-cased: a community found again there is known."""
    out = {s.lower() for s in cfg.watch.get("reddit", [])}
    for dom in cfg.domains.values():
        for t in (dom.terms, *(g.terms for g in dom.groups.values())):
            out |= {s.lower() for s in (t.queries.get("reddit") or {}).get("subreddits") or []}
    return out


def in_turn(planned: list[Planned], *, rotate: int = 0) -> list[Planned]:
    """One arm's searches, a domain at a time in turn, so the cap cannot starve the
    domains listed last (the keyword agent's `round_robin`). `rotate` starts each
    domain's list that many places on (2026-12-11: Reddit has 169 searches under a cap
    of 40, so without it every run asked the same first 40; the run passes the week
    number, so successive weeks ask the rest)."""
    by: dict[str, list[Planned]] = {}
    for p in planned:
        by.setdefault(p.domain, []).append(p)
    lists = [x[rotate % len(x):] + x[:rotate % len(x)] for x in by.values()]
    return [x[i] for i in range(max((len(x) for x in lists), default=0))
            for x in lists if i < len(x)]


def request_ceiling(dcfg: dict, *, platforms: tuple[str, ...] = PLATFORMS) -> dict[str, int]:
    """THE MOST A RUN PLANS TO SPEND, per meter: what `--plan` prints as the run's
    budget. Each cap is checked before every query and charged with every request the
    query made, retries included; a query's own retries can take a run a few requests
    past its cap, never more (review, 2026-12-11)."""
    s, lk = dcfg["search"], dcfg["lookup"]
    out = {}
    if "x" in platforms:
        out["x_search"] = int(s["max_requests"]["x"])
        out["x_explore"] = int(s["max_requests"]["x_explore"])
        out["x_lookups"] = int(lk["max_accounts"]["x"]) * (int(lk["x_pages"])
                                                          + int(lk["x_ai_pages"]))
    if "bluesky" in platforms:
        out["bluesky_search (free)"] = int(s["max_requests"]["bluesky"])
        out["bluesky_voice (free)"] = int(s["max_requests"]["bluesky_voice"])
        out["bluesky_lookups (free)"] = (int(lk["max_accounts"]["bluesky"])
                                         * int(lk["bluesky_pages"]))
        # Profiles: the profile step (up to 4x the lookups), the lookups' own, and the
        # referred accounts' handles (up to 4x `snowball.max_new_per_run`).
        out["bluesky_profiles (free)"] = (
            -(-4 * int(lk["max_accounts"]["bluesky"]) // PROFILES_PER_REQUEST)
            + -(-int(lk["max_accounts"]["bluesky"]) // PROFILES_PER_REQUEST)
            + -(-4 * int(dcfg["snowball"]["max_new_per_run"]) // PROFILES_PER_REQUEST))
    if "x" in platforms:
        out["x_voice"] = int(s["max_requests"]["x_voice"])
    if "reddit" in platforms:
        out["reddit_search"] = int(s["max_requests"]["reddit"])
        out["reddit_lookups"] = int(lk["max_accounts"]["reddit"]) * int(lk["reddit_pages"])
    if "devto" in platforms:
        out["devto_search (free)"] = int(s["max_requests"]["devto"])
        out["devto_lookups (free)"] = int(lk["max_accounts"]["devto"]) * int(lk["devto_pages"])
    return out


# ── nothing kept: the store the adapters are given, and one check per account ───────


class DiscardStore:
    """THE RAW STORE THE ADAPTERS ARE GIVEN: IT KEEPS NOTHING (D1, review 2026-12-10).
    The X and Bluesky adapters save every page and post they read; a keyword post must
    be saved nowhere, the local disk included. Answers `put` as the raw store does
    (`collect.rawstore.StoredPayload`), with the content hash it would have used, and
    writes nothing."""

    def put(self, data, *, namespace=None):
        import hashlib

        from collect.rawstore import StoredPayload

        raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
        digest = hashlib.sha256(raw).hexdigest()
        return StoredPayload(ref=f"discarded:{digest}", content_hash=digest, size=len(raw),
                             already_present=False)


def evaluate_per_account(items: list, cfg: Config, *, since: datetime, is_bot,
                         now: datetime, ai_term_suffices: bool = False
                         ) -> tuple[dict, dict]:
    """The board's rules (`pipeline.evaluate`) over ONE ACCOUNT'S POSTS AT A TIME
    (review, 2026-12-10). Over every account at once, its duplicate passes fold one
    account's post into ANOTHER's (a shared article, the same text, a near-duplicate):
    the post loses its kept state, type and domain, and a `copied_post` reads as the
    later account copying. Per account, only an account repeating ITSELF is folded,
    which is what `copying` means here. Posts with no author are checked together.
    Returns (results, counts) with the counts summed over the accounts."""
    from collect.industry_ai.pipeline import evaluate

    groups: dict = {}
    for it in items:
        # A COMMUNITY'S POSTS are checked PERSON BY PERSON (review, 2026-12-11): grouped
        # by subreddit, the board's copy passes folded two different people sharing one
        # article or one text, and counted a lively community as copying itself.
        key = author_of(it)
        if key is not None and is_community(it.platform):
            key = (*key, str(it.author_id or ""))
        groups.setdefault(key, []).append(it)
    results: dict = {}
    total = {"items": 0, "kept": 0, "dropped": Counter()}
    for members in groups.values():
        # `ai_term_suffices`: a lookup's own posts with an AI term count for the
        # industries the account was found in (`qualify.account_ai_posts`).
        r, c = evaluate(members, cfg, since=since, is_bot=is_bot, now=now,
                        ai_term_suffices=ai_term_suffices)
        results.update(r)
        total["items"] += c["items"]
        total["kept"] += c["kept"]
        total["dropped"].update(c["dropped"])
    total["dropped"] = dict(sorted(total["dropped"].items()))
    total["accounts"] = len({k[:2] for k in groups if k is not None})
    return results, total


# ── the searches: the board's own runners, keeping who posted ────────────────────────


def _x_account_created(payload: Any) -> datetime | None:
    """When an X account was made, from the post's own payload (the author's user
    result). None when the payload does not carry it: never guessed (rule 6)."""
    try:
        res = json.loads(payload) if isinstance(payload, str) else (payload or {})
        # A post X shows with a visibility note comes wrapped: {"tweet": {...}}.
        if "core" not in res and isinstance(res.get("tweet"), dict):
            res = res["tweet"]
        user = ((res.get("core") or {}).get("user_results") or {}).get("result") or {}
        core = user.get("core") or {}
        # X's current shape (checked on 175 stored X posts, 2026-12-11): `core.
        # created_at_ms`, milliseconds since 1970. The older `created_at` string second.
        ms = core.get("created_at_ms")
        if isinstance(ms, (int, float)) and not isinstance(ms, bool) or (
                isinstance(ms, str) and ms.isdigit()):
            return datetime.fromtimestamp(int(ms) / 1000, tz=UTC)
        raw = core.get("created_at") or (user.get("legacy") or {}).get("created_at")
        return datetime.strptime(raw, "%a %b %d %H:%M:%S %z %Y") if raw else None
    except (TypeError, ValueError, AttributeError):
        return None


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


def x_profile(payload: Any) -> dict | None:
    """AN X AUTHOR'S PUBLIC PROFILE from a post's own payload (no extra request): bio,
    followers, following, post count, verified. X moved these out of `legacy`
    (collect/adapters/x.py): the current paths are read first, `legacy` second, and a
    field found on neither path is None (unknown, rule 6), never 0. `found_on` says
    which path answered, so a field that moves again shows up as a count in the run
    log rather than as a corpus of empty bios. None when there is no user object."""
    try:
        res = json.loads(payload) if isinstance(payload, str) else (payload or {})
        if "core" not in res and isinstance(res.get("tweet"), dict):
            res = res["tweet"]
        user = ((res.get("core") or {}).get("user_results") or {}).get("result") or {}
    except (TypeError, ValueError, AttributeError):
        return None
    if not isinstance(user, dict) or not user:
        return None
    legacy = user.get("legacy") or {}
    rel = user.get("relationship_counts") or {}
    bio = user.get("profile_bio") or {}
    ver = user.get("verification") or {}
    new_bio = bio.get("description") if isinstance(bio, dict) else None
    new_followers = _int(rel.get("followers")) if isinstance(rel, dict) else None
    out = {
        "bio": _first(new_bio, legacy.get("description")),
        "followers": _first(new_followers, _int(legacy.get("followers_count"))),
        "following": _first(_int(rel.get("following")) if isinstance(rel, dict) else None,
                            _int(legacy.get("friends_count"))),
        "posts_count": _first(_int(rel.get("tweets")) if isinstance(rel, dict) else None,
                              _int(legacy.get("statuses_count"))),
        "verified": _first(ver.get("verified") if isinstance(ver, dict) else None,
                           user.get("is_blue_verified"), legacy.get("verified")),
    }
    out["found_on"] = ("current" if new_bio is not None or new_followers is not None
                       else "legacy" if any(v is not None for v in out.values()) else "none")
    return out


def bluesky_profile(p: dict) -> dict:
    """A Bluesky getProfiles answer for one account: its bio (`description`), counts
    and when it was made. A missing field is None, never 0 (rule 6)."""
    return {"bio": p.get("description") if "description" in p else "",
            "followers": _int(p.get("followersCount")),
            "following": _int(p.get("followsCount")),
            "posts_count": _int(p.get("postsCount")),
            "verified": None,
            "created_at": p.get("createdAt"),
            "handle": p.get("handle"),
            "found_on": "getProfiles"}


def _is_retweet(post) -> bool:
    """An X RETWEET (2026-12-11): someone else's post shared as is. Left out of what an
    account posts, so another person's use case never counts as the sharer's work. Read
    from the text ("RT @", the classic form) and from the payload's `retweeted_status`,
    wherever the provider puts it."""
    if (getattr(post, "text", None) or "").lstrip().startswith("RT @"):
        return True
    pl = getattr(post, "payload", None)
    if isinstance(pl, str):
        try:
            pl = json.loads(pl)
        except ValueError:
            return False
    if not isinstance(pl, dict):
        return False
    # A retweet carries the original under a `retweeted_*` key: in `legacy` (older
    # shape) or on the result or its `details` (X's current shape, which keeps most
    # fields outside `legacy`). `retweeted` alone is the VIEWER's state, not this.
    for part in (pl, pl.get("legacy"), pl.get("details")):
        if isinstance(part, dict) and any(k.startswith("retweeted_") and v
                                          for k, v in part.items()):
            return True
    return False


def own_words_only(item):
    """THE ACCOUNT'S OWN WORDS (2026-12-11): a QUOTED post's text, and a Reddit
    crosspost's original, are someone else's, so they are taken off the item before
    the board's rules read it - else a quote of another person's use case reads as the
    quoter's real work. Alt text stays (the author wrote it). The board's media text
    joins its kinds into one string, so an item with a quote loses its alt text too."""
    if not item.media_text or not set(item.media_text_from) & {"quoted_post",
                                                                "crosspost_parent"}:
        return item
    return dataclasses.replace(item, media_text=None, media_text_from=())


_DID_IN_URI = re.compile(r"^at://(did:[a-z]+:[A-Za-z0-9._:%-]+)/")
_SUBREDDIT_NAMED = re.compile(r"(?<![A-Za-z0-9_/])/?r/([A-Za-z0-9][A-Za-z0-9_]{2,20})\b")


def x_refs(payload: Any) -> list[tuple[str, str, str | None, str]]:
    """THE ACCOUNTS AN X POST MENTIONS (2026-12-11, the snowball): (platform, id,
    handle, via) from the post's own payload - `mention_entities` (X's current shape,
    checked on 175 stored X posts) or `legacy.entities.user_mentions`."""
    try:
        res = json.loads(payload) if isinstance(payload, str) else (payload or {})
    except ValueError:
        return []
    if not isinstance(res, dict):
        return []
    found = res.get("mention_entities")
    if not isinstance(found, list):
        found = ((res.get("legacy") or {}).get("entities") or {}).get("user_mentions")
    out = []
    for m in found if isinstance(found, list) else []:
        if isinstance(m, dict) and m.get("id_str"):
            out.append(("x", str(m["id_str"]), m.get("screen_name"), "mention"))
    return out


def bluesky_refs(raw: dict) -> list[tuple[str, str, str | None, str]]:
    """THE ACCOUNTS A BLUESKY POST MENTIONS OR REPLIES TO (2026-12-11): mention facets
    (`app.bsky.richtext.facet#mention`, a DID) and the DID in the replied-to post's
    address. Handles are not in the post: they are read later (getProfiles)."""
    rec = (raw or {}).get("record") or {}
    out = []
    for f in rec.get("facets") or []:
        for feat in (f or {}).get("features") or []:
            if (isinstance(feat, dict) and str(feat.get("$type", "")).endswith("#mention")
                    and feat.get("did")):
                out.append(("bluesky", feat["did"], None, "mention"))
    parent = ((rec.get("reply") or {}).get("parent") or {}).get("uri") or ""
    m = _DID_IN_URI.match(parent)
    if m:
        out.append(("bluesky", m.group(1), None, "reply"))
    return out


def subreddit_refs(text: str) -> list[tuple[str, str, str | None, str]]:
    """THE SUBREDDITS A REDDIT POST NAMES ("r/<name>", 2026-12-11): other communities."""
    return [("reddit", m.group(1).lower(), m.group(1), "subreddit_link")
            for m in _SUBREDDIT_NAMED.finditer(text or "")]


def _reaches(items: list, since: datetime) -> bool:
    """Whether the oldest dated post read is still at or after `since`: the window has
    more in it than was read. No dated post: unknown, said as cut off (rule 6), so
    "no repeat" is not said of an account on a page that could not be checked."""
    dated = [it.created_at for it in items if it.created_at]
    return min(dated) >= since if dated else bool(items)


def _runner_classes():
    """The X and Bluesky runners of the keyword agent, with two changes: a page count
    of discovery's own (not `run.pages_per_query`), and each author's handle (and, on
    X, when the account was made) kept from the provider's answer. Built lazily so
    importing this module touches no adapter."""
    from collect.industry_ai import harvest as hv

    class DiscX(hv._X):
        def __init__(self, cfg, rows, contract, store, client_factory, since, *, pages):
            super().__init__(cfg, rows, contract, store, client_factory, since)
            self.pages = int(pages)
            self.authors: dict[str, dict] = {}
            #: Item id -> the accounts the post mentions or replies to (the snowball).
            self.refs: dict[str, list] = {}
            #: Whether the last query stopped at its page cap with more to read.
            self.last_truncated = False

        def _full(self, query: str) -> str:
            # A LOOKUP (`(from:<handle>) ...`) does NOT get the board's keyword suffix
            # (`lang:en -is:retweet -hiring -giveaway`): over an account's own posts it
            # would hide exactly what the junk checks count - another language, hiring,
            # giveaways (2026-12-11). `lookup` adds its own: no replies, no retweets.
            if query.startswith("(from:"):
                return query
            return f"{query} {self.suffix}".strip()

        def cost(self, query):
            return self.pages

        def run(self, query):
            from collect.adapters.x import shape_counts, shape_warnings

            if self.pages not in self._by_pages:
                self._by_pages[self.pages] = self._build(self.pages)
            run = self._by_pages[self.pages].search(self._full(query), search_type="Latest")
            shared = [p for p in run.posts if _is_retweet(p)]
            items = [own_words_only(hv._x_item(p)) for p in run.posts if not _is_retweet(p)]
            # CUT OFF: the page cap was reached with a next page offered AND the oldest
            # post read is still inside the window. X offers a next cursor even when the
            # window is used up, so the cursor alone read nearly every lookup as cut off
            # (review, 2026-12-10).
            self.last_truncated = (bool(run.next_cursor) and run.search_calls >= self.pages
                                   and _reaches(items, self.since))
            if run.quota_limit is not None:
                self.quota = {"quota_limit": run.quota_limit,
                              "quota_remaining": run.quota_remaining}
            for k, n in shape_counts(run).items():
                self.shape[k] += n
            for p in run.posts:
                if not _is_retweet(p):
                    self.refs[f"x:{p.post_id}"] = x_refs(p.payload)
                if p.author_external_id:
                    a = self.authors.setdefault(str(p.author_external_id), {})
                    a["handle"] = a.get("handle") or p.author_handle
                    a["created_at"] = a.get("created_at") or _x_account_created(p.payload)
                    if a.get("profile") is None:
                        a["profile"] = x_profile(p.payload)
            detail = "; ".join([f"{self.pages} page(s)"]
                               + ([f"{run.retries} retried"] if run.retries else [])
                               + ([f"{len(shared)} retweet(s) left out"] if shared else [])
                               + (["quota exhausted"] if run.quota_exhausted else [])
                               + shape_warnings(run))
            # A RETRY IS A REQUEST (2026-12-11): it spends a quota unit like any other,
            # so it is counted in the requests and against the cap. The first run's
            # 503s sent up to twice the requests its counts showed.
            return (items, max(run.search_calls + run.retries, 1), detail,
                    hv.failure_of(run), hv.provider_failed(run))

    class DiscBluesky(hv._Bluesky):
        def __init__(self, cfg, rows, contract, store, client_factory, since, *, pages=1):
            super().__init__(cfg, rows, contract, store, client_factory, since)
            self.since = since
            self.pages = int(pages)
            self.authors: dict[str, dict] = {}
            self.refs: dict[str, list] = {}
            self.last_truncated = False
            self.graph_requests = self.graph_failed = 0

        def cost(self, query):
            return self.pages

        def run(self, query):
            run = self.mod.BlueskyRun(query=query, started_at=datetime.now(UTC))
            hits, payload, cursor, full, answered, later_failed = [], None, None, False, 0, False
            # A LOOKUP (`from:<handle>`) reads the account's OWN FEED, which pages back
            # freely; searchPosts refused the cursor of most lookups (403, 2026-12-11).
            actor = query[len("from:"):].strip() if query.startswith("from:") else None
            for _ in range(self.pages):
                payload = (self.h.author_feed(run, actor, cursor=cursor) if actor
                           else self.h.search(run, cursor=cursor, since=self.since))
                if payload is None:
                    # A LATER PAGE THAT FAILED leaves the pages already read: the lookup
                    # stands, said as cut off (the rest of the window was not read).
                    later_failed = answered > 0
                    break
                answered += 1
                raw = payload.get("posts") or []
                got = [h for h in (self.mod._hit_of(p) for p in raw) if h]
                hits += got
                cursor = payload.get("cursor")
                # A FULL PAGE is counted on what Bluesky SENT, not on the posts that
                # parsed (2026-12-11: a page with one unparsable post read as short).
                full = int(payload.get("count", len(raw))) >= int(self.mod.PER_PAGE)
                # Paging stops once a page reaches past the window: older posts are
                # outside it anyway.
                if not (cursor and full and _reaches([hv._bluesky_item(h) for h in got],
                                                     self.since)):
                    break
            items = []
            for h in hits:
                it = own_words_only(hv._bluesky_item(h))
                self.refs[it.id] = bluesky_refs(h.raw)
                # Reposts and quotes, which the board's item leaves out, for E.
                it.engagement = {**it.engagement,
                                 "reposts": _int(h.raw.get("repostCount")),
                                 "quotes": _int(h.raw.get("quoteCount"))}
                items.append(it)
            # CUT OFF: the last page read was full, Bluesky offered more, and the oldest
            # post read is still inside the window.
            self.last_truncated = later_failed or bool(
                payload is not None and cursor and full and _reaches(items, self.since))
            for h in hits:
                if h.did:
                    a = self.authors.setdefault(h.did, {})
                    a["handle"] = a.get("handle") or h.handle
                    a.setdefault("created_at", None)  # not in a search answer (rule 6)
            if later_failed:
                return (items, run.search_calls,
                        f"{answered} page(s) read; page {answered + 1} failed "
                        f"({hv.failure_of(run) or 'no answer'})", None, False)
            failure = hv.failure_of(run) or (None if payload is not None else "no answer")
            return (items, max(run.search_calls, 1), "", failure, hv.provider_failed(run))

        def profiles(self, dids: list[str]) -> tuple[dict[str, dict], int, int]:
            """THE ACCOUNTS' PUBLIC PROFILES: app.bsky.actor.getProfiles, free, at most
            `PROFILES_PER_REQUEST` accounts a request, paced by the search's own limiter.
            Returns (did -> profile, requests, failed requests). A failed request leaves
            its accounts with no profile: B is then unknown (rule 6), never 0."""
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

        # ── STARTER PACKS AND LISTS (2026-12-11): curated groups of accounts, free ─────
        # Read through Bluesky's public app view (app.bsky.graph.*), paced by the same
        # limiter. Each answer is checked for its shape; a request that fails or an
        # answer of another shape gives nothing and is counted, never guessed from.

        def _graph(self, method: str, params: dict) -> dict | None:
            url = f"{self.mod.BASE_URL}/app.bsky.graph.{method}"
            self.h._limiter.wait(url)
            self.graph_requests += 1
            try:
                r = self.client.get(url, params=params)
                body = r.json() if r.status_code == 200 else None
            except Exception:  # noqa: BLE001 - a curated list is extra; the run stands
                body = None
            if not isinstance(body, dict):
                self.graph_failed += 1
                return None
            return body

        def list_members(self, list_uri: str, limit: int) -> list[dict]:
            """A list's members (did, handle), up to `limit`, paging by cursor."""
            out, cursor = [], None
            while len(out) < limit:
                params = {"list": list_uri, "limit": min(100, limit - len(out))}
                if cursor:
                    params["cursor"] = cursor
                body = self._graph("getList", params)
                items = (body or {}).get("items")
                if not isinstance(items, list):
                    break
                for x in items:
                    sub = (x or {}).get("subject") or {}
                    if sub.get("did"):
                        out.append({"did": sub["did"], "handle": sub.get("handle")})
                cursor = body.get("cursor")
                if not cursor or not items:
                    break
            return out[:limit]

        def starter_packs(self, query: str, limit: int) -> list[dict]:
            """Starter packs whose name or description matches `query`:
            {uri, creator, list} (searchStarterPacks; the pack's record names its list)."""
            body = self._graph("searchStarterPacks", {"q": query, "limit": min(25, limit)})
            out = []
            for sp in (body or {}).get("starterPacks") or []:
                rec = (sp or {}).get("record") or {}
                lst = rec.get("list")
                creator = ((sp or {}).get("creator") or {}).get("did")
                if sp.get("uri") and isinstance(lst, str) and creator:
                    out.append({"uri": sp["uri"], "creator": creator, "list": lst,
                                "name": rec.get("name")})
            return out[:limit]

        def curated_lists(self, did: str) -> list[str]:
            """The CURATED lists an account made (never moderation lists)."""
            body = self._graph("getLists", {"actor": did, "limit": 50})
            return [x["uri"] for x in (body or {}).get("lists") or []
                    if isinstance(x, dict) and x.get("uri")
                    and str(x.get("purpose", "")).endswith("#curatelist")]

    class DiscReddit(hv._Reddit):
        """REDDIT COMMUNITIES (2026-12-11): the board's Reddit runner, with discovery's
        own page count, each post marked with its SUBREDDIT (the candidate), and a
        crosspost's original text taken off (`own_words_only`). A query `r/<name>` is a
        listing of that subreddit, newest first; any other query is a keyword search."""

        def __init__(self, cfg, rows, contract, store, client_factory, since, *, pages):
            super().__init__(cfg, rows, contract, store, client_factory, since)
            self.since = since
            self.pages = int(pages)
            self.authors: dict[str, dict] = {}
            self.refs: dict[str, list] = {}
            self.last_truncated = False

        def cost(self, query):
            return self.pages

        def run(self, query):
            if query.startswith("r/"):
                run = self.h.list_subreddit(query[2:], pages=self.pages)
            else:
                run = self.h.search(query, sort=self.sort, pages=self.pages)
            q = {k: getattr(run, k, None) for k in ("quota_limit", "quota_remaining")}
            if any(v is not None for v in q.values()):
                self.quota = q
            items = []
            for p in run.posts:
                if not p.subreddit:
                    continue   # no community to credit (never seen on a search answer)
                base = own_words_only(hv._reddit_item(p))
                self.refs[base.id] = [r for r in subreddit_refs(base.text)
                                      if r[1] != p.subreddit.lower()]
                items.append(CommunityItem(**{f.name: getattr(base, f.name)
                                              for f in dataclasses.fields(Item)},
                                           community=p.subreddit))
                self.authors.setdefault(p.subreddit.lower(), {"handle": p.subreddit,
                                                              "created_at": None})
            # CUT OFF: every page asked was read, the subreddit had more, and the
            # oldest post read is still inside the window.
            self.last_truncated = (not getattr(run, "exhausted", False)
                                   and run.pages_fetched >= self.pages
                                   and _reaches(items, self.since))
            # EVERY REQUEST COUNTS (review, 2026-12-11): retries for an empty page are
            # requests on the subscription too (`search_calls`), as X's retries are.
            return (items, max(run.search_calls, run.pages_fetched, 1),
                    (f"truncated: {run.truncated_by}" if run.truncated_by else ""),
                    hv.failure_of(run), hv.provider_failed(run))

    class DiscDevto(hv._Devto):
        """DEV.TO AUTHORS (2026-12-11): the board's dev.to runner, keeping each author's
        username. A query `u/<username>` reads that author's recent articles
        (`GET /articles?username=`, newest first, the Forem API's documented filter);
        any other query is the board's keyword search. An article carries only its
        title, blurb and tags, which is what the board's rules read here."""

        def __init__(self, cfg, rows, contract, store, client_factory, since, *, pages,
                     pace=None):
            super().__init__(cfg, rows, contract, store, client_factory, since)
            self.since = since
            self.pages = int(pages)
            self.authors: dict[str, dict] = {}
            self.refs: dict[str, list] = {}
            self.last_truncated = False
            # DISCOVERY'S OWN PACE (`search.devto_pace`, 2026-12-11): requests spaced by
            # `min_seconds`, and a refusal for asking too often (HTTP 429) asked once
            # more after `retry_wait_seconds`. None: the board's pace, no second ask.
            self.retry_wait = None
            if pace:
                from collect.limiter import HostLimiter

                self.h._limiter = HostLimiter(min_interval=float(pace["min_seconds"]))
                self.retry_wait = float(pace["retry_wait_seconds"])

        def cost(self, query):
            return self.pages if query.startswith("u/") else 1

        def run(self, query):
            items, used, detail, failure, provider = self._ask(query)
            if self.retry_wait and failure and "429" in failure:
                time.sleep(self.retry_wait)
                items, used2, detail, failure, provider = self._ask(query)
                used += used2
                detail = "; ".join(x for x in (detail, "asked again after HTTP 429") if x)
            return items, used, detail, failure, provider

        def _ask(self, query):
            from collect.adapters import devto

            if not query.startswith("u/"):
                run = self.h.search(query.replace("-", " "))
                hits = run.hits
            else:
                run = devto.DevtoRun(query=query, started_at=datetime.now(UTC))
                hits, answered, later_failed = [], 0, False
                for page in range(1, self.pages + 1):
                    resp = self.h._get("/articles", {"username": query[2:], "per_page": 30,
                                                     "page": page}, run)
                    run.search_calls += 1
                    payload = None
                    if resp is not None:
                        try:
                            payload = resp.json()
                        except ValueError:
                            payload = None
                        if not isinstance(payload, list):
                            run.http_errors += 1
                    if not isinstance(payload, list):
                        # A LATER PAGE THAT FAILED leaves the pages already read: the
                        # lookup stands, said as cut off (review, 2026-12-11).
                        later_failed = answered > 0
                        break
                    answered += 1
                    hits += [devto._hit_of(x) for x in payload if isinstance(x, dict)]
                    if len(payload) < 30:
                        run.exhausted = True
                        break
                if later_failed:
                    items = [hv._devto_item(h) for h in hits if h.url and h.title]
                    self._keep_authors(hits)
                    self.last_truncated = True
                    return (items, max(run.search_calls, 1),
                            f"{answered} page(s) read; page {answered + 1} failed", None, None)
            items = [hv._devto_item(h) for h in hits if h.url and h.title]
            self._keep_authors(hits)
            self.last_truncated = (query.startswith("u/") and not getattr(run, "exhausted", False)
                                   and _reaches(items, self.since))
            return (items, max(run.search_calls, 1), "", hv.failure_of(run), None)

        def _keep_authors(self, hits) -> None:
            for h in hits:
                if h.author_external_id:
                    self.authors.setdefault(str(h.author_external_id),
                                            {"handle": h.author_handle, "created_at": None})

    return DiscX, DiscBluesky, DiscReddit, DiscDevto


@dataclass
class Found:
    """What one run's searches (or lookups) returned. Nothing here is stored as a post."""

    harvest: Any                                   # collect.industry_ai.harvest.Harvest
    authors: dict[tuple[str, str], dict] = field(default_factory=dict)
    stopped: dict[str, str] = field(default_factory=dict)   # platform -> why it stopped


def _open(platform, cfg, rows, contract, store, client_factory, since, *, pages,
          pace: dict | None = None):
    """A runner for `platform`. `pace` (`search.devto_pace`) is dev.to's own."""
    DiscX, DiscBluesky, DiscReddit, DiscDevto = _runner_classes()
    if platform == "devto":
        return DiscDevto(cfg, rows, contract, store, client_factory, since, pages=pages,
                         pace=pace)
    cls = {"x": DiscX, "bluesky": DiscBluesky, "reddit": DiscReddit}[platform]
    return cls(cfg, rows, contract, store, client_factory, since, pages=pages)


def search(dcfg: dict, cfg: Config, *, platforms: tuple[str, ...], rows, contract, store,
           client_factory, since: datetime | dict, log=print,
           retired: frozenset | set = frozenset()) -> Found:
    """STAGE A's input: every planned search, each arm under its own request cap and in
    turn by domain. A query's posts get the query's domain as a hint and `Planned.key`.
    An arm stops after `search.stop_after_failures` provider failures in a row."""
    from collect.industry_ai import harvest as hv

    s = dcfg["search"]
    out = hv.Harvest(requests=dict.fromkeys((*ARMS, *(f"{p}_lookup" for p in PLATFORMS)), 0))
    found = Found(harvest=out)
    budget = hv.Budget({arm: int(s["max_requests"][arm]) for arm in ARMS})
    planned = plan(dcfg, cfg, platforms=platforms)
    for platform in platforms:
        try:
            # `since` may be one time or one per platform (the run's per-platform window).
            runner = _open(platform, cfg, rows, contract, store, client_factory,
                           since[platform] if isinstance(since, dict) else since,
                           pages=s["x_pages"] if platform == "x" else 1,
                           pace=s["devto_pace"])
        except Exception as e:  # noqa: BLE001 - a refused platform must not stop the other
            reason = " ".join(str(e).split())[:400] or type(e).__name__
            out.notes.append(f"{platform}: skipped - {reason}")
            # Reported as stopped, so the run says so and its window is not moved on.
            found.stopped[platform] = reason
            for p in [x for x in planned if x.platform == platform]:
                out.queries.append(hv.QueryStat(key=p.key, domain=p.domain, platform=p.arm,
                                                query=p.query, status="skipped",
                                                detail=reason))
            log(f"  {platform}: skipped - {reason}")
            continue
        try:
            for arm in [a for a in ARMS if a.split("_")[0] == platform]:
                failures = capped = 0
                asked: dict[str, tuple[str, list]] = {}   # query -> (domain, items)
                rot = datetime.now(UTC).isocalendar().week
                for p in in_turn([x for x in planned if x.arm == arm], rotate=rot):
                    stat = hv.QueryStat(key=p.key, domain=p.domain, platform=arm, query=p.query)
                    out.queries.append(stat)
                    if p.key in retired:
                        # RETIRED (the feedback loop): it led to no kept account in its
                        # last `search.retire_after_runs` runs.
                        stat.status, stat.detail = "skipped", "retired: no kept account lately"
                        continue
                    same = asked.get(p.query.lower())
                    if same is not None:
                        # THE SAME SEARCH under a second domain (a Bluesky term two domains
                        # share): its answer is reused, with this domain as a hint too, not
                        # asked again (review, 2026-12-10).
                        stat.items, stat.detail = len(same[1]), f"same query as {same[0]}"
                        for it in same[1]:
                            out.add(it, domain=p.domain, key=p.key)
                        continue
                    if platform in found.stopped:
                        stat.status, stat.detail = ("skipped",
                                                    f"not run: {found.stopped[platform]}")
                        continue
                    items, provider = hv._run_query(
                        runner, p.query, stat, budget, out, arm,
                        cap_note=f"search.max_requests.{arm} reached")
                    for it in items or []:
                        out.add(it, domain=p.domain, key=p.key)
                    if items is not None and stat.status == "ok":
                        asked[p.query.lower()] = (p.domain, items)
                    failures = failures + 1 if provider else 0
                    if failures >= int(s["stop_after_failures"]) and platform not in found.stopped:
                        # THE PLATFORM, not the arm: x_explore asks the same provider as x,
                        # so it is not run against a provider already failing (review,
                        # 2026-12-10).
                        found.stopped[platform] = f"{failures} provider failures in a row ({arm})"
                        log(f"  {platform}: stopped, {found.stopped[platform]}")
                    if stat.status == "capped":
                        capped += 1   # one line per arm below, not one per query
                    elif stat.status != "ok":
                        log(f"  {arm} {p.domain}: {stat.status} {stat.detail[:120]}")
                # ONE LINE PER ARM (2026-12-11): what worked as well as what did not, so a
                # log is never only its errors; "not run" for the cap is by design.
                st = Counter(q.status for q in out.queries if q.platform == arm)
                log(f"  {arm}: {st['ok']} worked, {st['error']} failed"
                    + (f", {capped} not run (search.max_requests.{arm} reached; a "
                       "different set runs each week)" if capped else "")
                    + (f", {st['skipped']} not run (the provider was failing)"
                       if st["skipped"] else ""))
            hv._shape_note(runner, platform, out)
            out.quota[platform] = runner.quota
            for aid, a in runner.authors.items():
                found.authors[(platform, aid)] = a
        finally:
            runner.close()
    return found


# ── stage A + B: sightings and the free per-author labels ────────────────────────────


@dataclass
class CommunityItem(Item):
    """A Reddit post with the SUBREDDIT it was posted in: the candidate it counts for.
    `author_id` stays the person who posted it (the board's rules read it)."""

    community: str = ""


def is_community(platform: str) -> bool:
    return platform in COMMUNITY_PLATFORMS


def author_of(item) -> tuple[str, str] | None:
    """(platform, candidate id) of a post: the account that posted it, or for Reddit
    the subreddit it was posted in (lower case). None when there is neither."""
    if is_community(item.platform):
        c = getattr(item, "community", "")
        return (item.platform, c.lower()) if c else None
    return (item.platform, str(item.author_id)) if item.author_id else None


def handle_from(item, authors: dict) -> str | None:
    a = authors.get(author_of(item) or ("", ""), {})
    if a.get("handle"):
        return a["handle"]
    if is_community(item.platform):
        return getattr(item, "community", "") or None
    m = _X_URL.match(item.url or "") if item.platform == "x" else None
    return m.group(1) if m else None


def week_of(at: datetime) -> str:
    """The Monday of `at`'s week, as an ISO date: the unit a repeat sighting counts in."""
    return (at.date() - timedelta(days=at.weekday())).isoformat()


def _search_domains(item) -> set[str]:
    return {k.split(":", 2)[1] for k in item.query_keys
            if k.startswith(SEARCH_KEY) and not k.startswith(LOOKUP_KEY)}


def _signals(r) -> set[str]:
    """The board's stored signals of a kept post (iai-16 `score_signals`); none for a
    post that is not kept."""
    return set(getattr(r, "score_signals", None) or [])


def is_selling(r) -> bool:
    """A post read as SELLING: dropped as a signup ad, promotion or spam, or kept with a
    promotion flag or the board's `selling_pitch` signal (2026-12-11: Jev read 32 kept
    posts as selling that no promotion flag had caught)."""
    return (r.verdict == "dropped" and r.reason in SELL_REASONS) or (
        r.verdict == "kept" and (_promo(r.flags) or "selling_pitch" in _signals(r)))


def real_work(r) -> bool:
    """A kept post that is REAL WORK: a priority type, in the author's own voice, or the
    board's `use_case_story` signal (someone applied AI to a task) - never a post the
    board reads as a pitch (2026-12-11: Jev disagreed with 16 of 43 posts typed real
    work)."""
    sig = _signals(r)
    return r.verdict == "kept" and "selling_pitch" not in sig and (
        r.content_type in PRIORITY_TYPES or "voice_first_hand" in r.flags
        or "use_case_story" in sig
        # A subreddit's own "showcase" flair (2026-12-11): its members' work.
        or "flair_showcase" in r.flags)


def makes_a_point(item, r, dq: dict, i_said: set) -> bool:
    """A kept DISCUSSION post that makes a point (`qualify.discussion`): not a pitch,
    not a question or help request, not a reply, at least `min_words` words, and it
    argues (the board's connectives) or speaks in the first person. The question and
    connective patterns are the board's own (collect/industry_ai/score.py), so the two
    cannot drift apart."""
    from collect.industry_ai.score import _CONNECT, _REPLY, _asks

    text = item.body or ""
    if (r.verdict != "kept" or r.content_type != "discussion" or item.reply_to
            or "selling_pitch" in _signals(r) or _REPLY.match(text) or _asks(text)
            or len(text.split()) < int(dq["min_words"])):
        return False
    # Or it is CONCRETE (2026-12-11): the board's `two_numbers` signal - figures.
    return (bool(_CONNECT.search(text)) or item.id in i_said or "voice_first_hand" in r.flags
            or "two_numbers" in _signals(r))


def strong_post(item, r) -> bool:
    """A STRONG POST (the rework's stage 2, fixes 5): kept, the author's own post (not a
    reply), in its own voice (the board's first-hand flag), SPECIFIC - figures (the
    board's `two_numbers` signal) or steps (a how-to) - and never a pitch or a post the
    board flags as promotion, so marketing copy with numbers does not pass."""
    sig = _signals(r)
    return (r.verdict == "kept" and not item.reply_to and "voice_first_hand" in r.flags
            and "selling_pitch" not in sig and not _promo(r.flags)
            and ("two_numbers" in sig or r.content_type == "how_to"))


def run_evidence(c: dict, dcfg: dict) -> dict:
    """ONE RUN'S EVIDENCE POINTS for an author (stage 2), over its DISTINCT kept posts
    (fix 3: one post found by two overlapping searches counts once): strong, other real
    work, other kept; `multi_query` once when two of its posts came from different
    searches; at most `evidence.weekly_cap` (fix 4). Referrals and earlier weeks are
    added by the caller."""
    ev = dcfg["evidence"]
    pts = ev["points"]
    kept = c["_kept"]
    strong, real = c["_strong"], c["_real"] - c["_strong"]
    other = len(kept) - len(strong) - len(real)
    multi = len({q for q in kept.values()}) > 1 and len(kept) > 1
    raw = (len(strong) * float(pts["strong"]) + len(real) * float(pts["real_work"])
           + other * float(pts["kept"]) + (float(pts["multi_query"]) if multi else 0.0))
    return {"kept": len(kept), "real_work": len(real) + len(strong), "strong": len(strong),
            "multi_query": multi, "points": min(raw, float(ev["weekly_cap"]))}


def own_post_industries(items: list, results: dict, domains: list[str],
                        min_posts: int) -> list[str]:
    """THE INDUSTRIES AN ACCOUNT'S OWN POSTS NAME beyond the ones its searches found it
    in (2026-12-11: an account a marketing search found posts about AI in law, and its
    legal posts were counted nowhere): each industry the board notes on at least
    `min_posts` of its kept original posts (`also_matches:<industry>`)."""
    n = Counter(f.split(":", 1)[1] for it in items
                if not it.reply_to and results[it.id].verdict == "kept"
                for f in results[it.id].flags if f.startswith("also_matches:"))
    return sorted(d for d, k in n.items() if k >= int(min_posts) and d not in domains)


def evidence_since(ids: dict, counted: set[str], dcfg: dict) -> dict:
    """`run_evidence` over the posts NOT ALREADY COUNTED this week (`counted`, the
    week's stored post ids; 2026-12-11: three runs on one day counted the same posts
    three times through the runs' overlap)."""
    kept = {i: frozenset(q) for i, q in ids["kept"].items() if i not in counted}
    return run_evidence({"_kept": kept, "_strong": set(ids["strong"]) & set(kept),
                         "_real": set(ids["real"]) & set(kept)}, dcfg)


def sightings(items: dict, results: dict, authors: dict, *, known: set[tuple[str, str]],
              dcfg: dict, now: datetime, protected: frozenset | set = frozenset()
              ) -> tuple[dict, dict, dict, dict]:
    """STAGE A + B over one run's search results. Returns (queued, set_aside, counts,
    sighted).

    THE QUEUE (the rework's stage 2): an author with a kept post in a searched domain
    earns this run's EVIDENCE POINTS (`run_evidence`: strong posts, real work, other
    kept posts, capped a week). It is QUEUED for a lookup when they reach its
    platform's `evidence.lookup_threshold`; otherwise it is SIGHTED: returned apart,
    written to `iai_sighting` by the caller, which adds earlier weeks' points and
    referrals and queues it once the total reaches the threshold.

    SET ASIDE (Parvathi, 2026-12-11): an author with a kept post whose stage B labels
    include one of `set_aside.search` is NOT a candidate: it goes to `set_aside` (same
    shape) and is counted by reason. Besides selling, hiring and the bot list, the
    PRE-SPEND checks ask stage C's set-aside questions early, over the author's posts
    inside the window, so junk is set aside before an X lookup or a Jev call: another
    language, copying itself, links only, generated filler (each over at least
    `stage_b.min_posts` posts) and automation-like volume (original posts on one day).

    candidates: (platform, account id) -> {handle, created_at, domains: {domain:
    {returned, kept, priority}}, returned, selling, labels}.

    A CANDIDATE HAS AT LEAST ONE KEPT POST in a searched domain (the plan's any-type
    rule; review 2026-12-10): an author whose every post was dropped - spam, another
    language, no industry term - is counted, never stored or queued. A KNOWN account
    (watched, a source, or already decided) is counted and skipped. Selling is counted
    over EVERYTHING returned for the author, since a dropped post carries no domain
    (plan §0A). `results` must come from `evaluate_per_account`."""
    b, sc = dcfg["stage_b"], dcfg["stage_c"]
    cands: dict[tuple[str, str], dict] = {}
    counts = Counter()
    for it in items.values():
        who = author_of(it)
        if who is None:
            counts["no_author"] += 1
            continue
        if who in known:
            counts["known_posts"] += 1
            continue
        r = results[it.id]
        a = authors.get(who, {})
        c = cands.setdefault(who, {"handle": handle_from(it, authors),
                                   "created_at": a.get("created_at"), "domains": {},
                                   "returned": 0, "selling": 0, "hiring": 0, "bot": False,
                                   "cluster": False, "heavy_poster": False, "labels": [],
                                   "read": 0, "kept_all": 0, "non_english": 0, "copies": 0,
                                   "link_only": 0, "filler": 0, "bait": 0,
                                   # Stage 2's evidence: DISTINCT kept posts in a searched
                                   # domain, and which searches found each.
                                   "_kept": {}, "_strong": set(), "_real": set(),
                                   "by_day": Counter()})
        c["returned"] += 1
        # THE PRE-SPEND COUNTS, over posts inside the window (a post outside it was not
        # judged, so it says nothing either way).
        if r.reason != "outside_window":
            c["read"] += 1
            c["non_english"] += r.verdict == "dropped" and r.reason == "non_english"
            c["copies"] += r.reason in COPY_REASONS
            if it.created_at and not it.reply_to:
                c["by_day"][it.created_at.date()] += 1
        if r.verdict == "kept":
            c["kept_all"] += 1
            c["link_only"] += "link_only" in r.flags
            c["filler"] += "generated_looking" in r.flags
            c["bait"] += is_bait(it, r, dcfg)
        if is_selling(r):
            c["selling"] += 1
        c["hiring"] += r.verdict == "dropped" and r.reason == HIRING_REASON
        c["bot"] |= r.verdict == "dropped" and r.reason == BOT_REASON
        c["cluster"] |= any(f.startswith(CLUSTER_FLAGS) for f in r.flags)
        c["heavy_poster"] |= "heavy_poster" in r.flags
        for d in _search_domains(it):
            dd = c["domains"].setdefault(d, {"returned": 0, "kept": 0, "priority": 0,
                                             "first_hand": 0, "real_work": 0, "strong": 0})
            dd["returned"] += 1
            if r.verdict == "kept" and d in r.domains:
                dd["kept"] += 1
                dd["priority"] += r.content_type in PRIORITY_TYPES
                dd["first_hand"] += "voice_first_hand" in r.flags
                dd["real_work"] += real_work(r)
                dd["strong"] += strong_post(it, r)
                c["_kept"][it.id] = frozenset(it.query_keys)
                if real_work(r):
                    c["_real"].add(it.id)
                if strong_post(it, r):
                    c["_strong"].add(it.id)
    out, aside, sighted = {}, {}, {}
    for who, c in cands.items():
        if not any(d["kept"] for d in c["domains"].values()):
            counts["no_kept_post"] += 1
            continue
        enough, kept_enough = c["read"] >= int(b["min_posts"]), c["kept_all"] >= int(
            b["min_posts"])
        busiest = max(c["by_day"].values(), default=0)
        for name, on in (
                # Over posts INSIDE THE WINDOW (2026-12-11): a post outside it is never
                # judged selling or hiring, so counting it diluted the share. A
                # candidate has a kept post, so `read` is at least 1. Under
                # `min_posts` read it is a label only (`promo_post`, `hiring_post`):
                # one promotional post of one read set a founder aside for 90 days.
                ("selling", enough and c["selling"] / c["read"] > b["selling_share"]),
                ("promo_post", not enough and c["selling"] / c["read"] > b["selling_share"]),
                ("hiring", enough and c["hiring"] / c["read"] > b["hiring_share"]),
                ("hiring_post", not enough and c["hiring"] / c["read"] > b["hiring_share"]),
                ("bot_listed", c["bot"]), ("one_product", c["cluster"]),
                ("heavy_poster", c["heavy_poster"]),
                ("non_english", enough and c["non_english"] / c["read"] > sc["non_english_above"]),
                ("copying", enough and c["copies"] / c["read"] > sc["copying_above"]),
                ("link_only", kept_enough
                 and c["link_only"] / c["kept_all"] > sc["link_only_above"]),
                ("filler", kept_enough and c["filler"] / c["kept_all"] > sc["filler_above"]),
                ("listicle", kept_enough and c["bait"] / c["kept_all"] > sc["bait_above"]),
                ("automation", busiest > int(sc["automation_posts_per_day"]))):
            # A COMMUNITY is never asked a person's question (bot list, heavy poster,
            # one product, automation): it has many authors.
            if on and not (is_community(who[0]) and name in PERSON_ONLY_LABELS):
                c["labels"].append(name)
        c["busiest_day"] = busiest
        # THE EVIDENCE POINTS of this run (stage 2), read before the post sets they
        # count are dropped below; kept on a set-aside row too (rework fix 22).
        c["evidence"] = run_evidence(c, dcfg)
        # THE POSTS THE POINTS CAME FROM, so the caller counts each post once a week
        # (`evidence_since`): runs overlap, and a week's points add up across runs.
        c["evidence_ids"] = {"kept": {i: sorted(q) for i, q in c["_kept"].items()},
                             "strong": sorted(c["_strong"]), "real": sorted(c["_real"])}
        for k in ("hiring", "bot", "cluster", "heavy_poster", "by_day", "_kept", "_strong",
                  "_real"):
            c.pop(k)
        why = [x for x in c["labels"] if x in dcfg["set_aside"]["search"]]
        # AN ACCOUNT THAT ALREADY QUALIFIED (`protected`, review 2026-12-11) is only
        # LABELLED here: one week's search sample never overrides the verdict its full
        # lookup gave. Its next recheck asks the same questions over its own posts.
        if why and who not in protected:
            c["set_aside"] = why
            aside[who] = c
            for x in why:
                counts[f"set_aside:{x}"] += 1
            continue
        c["useful"] = sum(d["real_work"] for d in c["domains"].values())
        # Queued now when this run's points reach its platform's
        # `evidence.lookup_threshold`; otherwise watched, and the caller adds earlier
        # weeks and referrals before deciding.
        if c["evidence"]["points"] >= float(dcfg["evidence"]["lookup_threshold"][who[0]]):
            out[who] = c
        else:
            sighted[who] = c
    counts["authors"] = len(cands)
    counts["candidates"] = len(out)
    counts["sighted"] = len(sighted)
    counts["set_aside"] = len(aside)
    return out, aside, dict(counts), sighted


# ── the lookup queue ─────────────────────────────────────────────────────────────────


def lookup_order(queue: list[dict], dcfg: dict, *, seed: str) -> dict[str, list[dict]]:
    """Which queued accounts get a lookup this run, per platform. `queue` rows carry
    platform, account_id, labelled (has a stage B label), useful, kept, weeks_seen.

    80% IN ORDER OF EXACT COUNTS (more real-work posts in searches, then more kept
    posts, then more weeks seen; a labelled account after an unlabelled one), 20% AT
    RANDOM from the rest, seeded by the run id so a re-run picks the same (plan §0A).
    No score: these are counts."""
    lk = dcfg["lookup"]
    out = {}
    rng = random.Random(seed)
    for p in PLATFORMS:
        rows = [r for r in queue if r["platform"] == p]
        cap = int(lk["max_accounts"][p])
        # A member only a starter pack or list named (`curated_only`, 2026-12-11) comes
        # after every account the searches found or a confirmed account pointed to.
        ordered = sorted(rows, key=lambda r: (bool(r["labelled"]),
                                              bool(r.get("curated_only")),
                                              -float(r.get("useful", 0)),
                                              -int(r["kept"]), -int(r["weeks_seen"]),
                                              r["account_id"]))
        n_rand = int(round(cap * float(lk["random_share"])))
        head = ordered[: cap - n_rand]
        rest = ordered[cap - n_rand:]
        tail = rng.sample(rest, min(n_rand, len(rest)))
        for r in head:
            r["picked"] = "counts"
        for r in tail:
            r["picked"] = "random"
        out[p] = head + tail
    return out


def lookup_query(platform: str, handle: str, since: datetime) -> str:
    """X: `since:` is X's own operator, as AI Watch's watch queries use it. BLUESKY: only
    `from:<handle>`, read as the account's own feed (`DiscBluesky.run`, getAuthorFeed,
    2026-12-11; was the search form AI Watch reads with, config.watch_queries). A
    `since:` in Bluesky's search text was never checked, and an operator the search
    does not know can be read as a word to match, returning nothing (review,
    2026-12-10). The page is newest first, and the board's own window
    (`lookup.lookback_days`, in `evaluate`) drops what is older."""
    if platform == "x":
        return f"(from:{handle}) since:{since:%Y-%m-%d}"
    if is_community(platform):
        return f"r/{handle}"   # the subreddit's listing, newest first
    if platform == "devto":
        return f"u/{handle}"   # the author's articles, newest first
    return f"from:{handle}"


def lookup(picked: dict[str, list[dict]], dcfg: dict, cfg: Config, *, rows, contract, store,
           client_factory, now: datetime, out, log=print) -> dict[tuple[str, str], dict]:
    """STAGE C's input: one search of each picked account's own recent posts
    (`lookup.lookback_days`; X `lookup.x_pages` pages, replies left out as AI Watch
    leaves them). Posts get the account's discovery domains as hints and
    `disc:lookup:<platform>:<id>`; a post by anyone else is not kept. Returns
    (platform, id) -> {items, status, detail, truncated, other_authors, profile}.
    `profile`: the account's public profile (X: from its posts' payload; Bluesky: one
    free getProfiles request per `PROFILES_PER_REQUEST` accounts); None when not read.

    status: `ok`; `failed` (a request was made and failed); `not_run` (NO REQUEST WAS
    MADE: the cap was reached, the provider was failing, the platform was refused, or
    there is no handle). A `not_run` account is left as it was, so the next run asks
    it again (review, 2026-12-10). `truncated`: the lookup stopped at its page cap with
    more to read, so the posts read are the newest only."""
    from collect.industry_ai import harvest as hv

    lk = dcfg["lookup"]
    since = now - timedelta(days=int(lk["lookback_days"]))
    res: dict[tuple[str, str], dict] = {}
    for platform in PLATFORMS:
        if not picked.get(platform):
            continue
        arm = f"{platform}_lookup"
        pages = int(lk[f"{platform}_pages"])
        # An X lookup is a plain page and then, if its profile passes, an AI-posts page.
        per = pages + (int(lk["x_ai_pages"]) if platform == "x" else 0)
        cap = int(lk["max_accounts"][platform]) * per
        budget = hv.Budget({arm: cap})
        try:
            runner = _open(platform, cfg, rows, contract, store, client_factory, since,
                           pages=pages, pace=dcfg["search"]["devto_pace"])
        except Exception as e:  # noqa: BLE001 - a refused platform must not stop the other
            reason = " ".join(str(e).split())[:400] or type(e).__name__
            out.notes.append(f"{arm}: skipped - {reason}")
            for r in picked[platform]:
                res[(platform, r["account_id"])] = {"items": [], "status": "not_run",
                                                    "detail": reason}
            continue
        failures = 0
        try:
            for r in picked[platform]:
                who = (platform, r["account_id"])
                if not r.get("handle"):
                    res[who] = {"items": [], "status": "not_run", "detail": "no handle"}
                    continue
                q = lookup_query(platform, r["handle"], since)
                if platform == "x":
                    q = " ".join(x for x in (q, cfg.watch.get("x_suffix", ""),
                                             "-is:retweet") if x)
                key = f"{LOOKUP_KEY}{platform}:{r['account_id']}"
                stat = hv.QueryStat(key=key, domain=",".join(r["domains"]), platform=arm,
                                    query=q)
                out.queries.append(stat)
                if failures >= int(dcfg["search"]["stop_after_failures"]):
                    stat.status, stat.detail = "skipped", "not run: provider failing"
                    res[who] = {"items": [], "status": "not_run", "detail": stat.detail}
                    continue
                items, provider = hv._run_query(runner, q, stat, budget, out, arm,
                                                cap_note="lookup cap reached")
                failures = failures + 1 if provider else 0
                # ITS OWN POSTS: by the account, or for a community, posted in it.
                own = [it for it in items or [] if author_of(it) == who]
                for it in own:
                    it.domain_hints.update(r["domains"])
                    it.query_keys.add(key)
                if stat.status == "capped":
                    status = "not_run"
                else:
                    status = "ok" if items is not None and stat.status == "ok" else "failed"
                if status == "ok" and platform == "devto" and items and not own:
                    # THE USERNAME FILTER WAS NOT HONOURED (the answer holds articles,
                    # none by this author): failed, never read as "no recent posts".
                    status, stat.detail = "failed", "the answer held no article by this author"
                truncated = bool(runner.last_truncated) if status == "ok" else None
                share_ids, profile_aside, profile_labels = None, [], []
                if platform == "x" and status == "ok":
                    # STEP BY STEP (rework fixes 6 and 9): the plain page carries the
                    # profile; the profile check runs on it, and only an account that
                    # passes gets its AI-posts page, read over the whole lookback so an
                    # active account's on-topic weeks can be read.
                    a = runner.authors.get(r["account_id"]) or {}
                    made = a.get("created_at")
                    profile_labels, profile_aside = profile_check(
                        a.get("profile"), r.get("handle"),
                        (now - made).days if made else None, dcfg)
                    share_ids = {it.id for it in own}
                    if not profile_aside and int(lk["x_ai_pages"]) > 0:
                        q2 = " ".join(x for x in (
                            f"(from:{r['handle']}) {dcfg['search']['x_ai_words']} "
                            f"since:{since:%Y-%m-%d}", cfg.watch.get("x_suffix", ""),
                            "-is:retweet") if x)
                        stat2 = hv.QueryStat(key=key, domain=stat.domain, platform=arm,
                                             query=q2)
                        out.queries.append(stat2)
                        runner.pages = int(lk["x_ai_pages"])
                        try:
                            items2, provider2 = hv._run_query(runner, q2, stat2, budget, out,
                                                              arm, cap_note="lookup cap reached")
                        finally:
                            runner.pages = pages
                        failures = failures + 1 if provider2 else 0
                        # THE AI PAGE IS WHAT IT IS JUDGED ON: without it the account is
                        # never read off its plain page alone (set aside on half its
                        # posts); it is asked again, like any failed lookup.
                        if stat2.status != "ok":
                            status = "not_run" if stat2.status == "capped" else "failed"
                            stat.detail = (f"AI-posts page: {stat2.status} "
                                           f"{stat2.detail or ''}").strip()
                        seen_ids = {it.id for it in own}
                        for it in items2 or []:
                            if author_of(it) == who and it.id not in seen_ids:
                                it.domain_hints.update(r["domains"])
                                it.query_keys.add(key)
                                own.append(it)
                                seen_ids.add(it.id)
                        # Cut off now means the AI page could not reach back far enough.
                        truncated = bool(runner.last_truncated) if stat2.status == "ok" \
                            else truncated
                # THE SNOWBALL: whom its own posts mention or reply to (never itself).
                refs = [(*ref, it.external_id) for it in own
                        for ref in runner.refs.get(it.id, []) if (ref[0], ref[1]) != who]
                res[who] = {"items": own, "status": status, "detail": stat.detail,
                            "truncated": truncated,
                            "other_authors": len(items or []) - len(own), "refs": refs,
                            # The posts its shares and junk checks are read over (X: the
                            # plain page; None: all of them).
                            "share_ids": share_ids,
                            "profile_labels": profile_labels, "profile_aside": profile_aside}
                if status == "failed":
                    log(f"  lookup {platform} @{r['handle']}: {stat.status} {stat.detail[:100]}")
            out.quota[arm] = runner.quota
            for aid, a in runner.authors.items():
                if (platform, aid) in res and a.get("created_at"):
                    res[(platform, aid)]["created_at"] = a["created_at"]
                if (platform, aid) in res and a.get("profile") is not None:
                    res[(platform, aid)]["profile"] = a["profile"]
            if platform == "bluesky":
                dids = [aid for (p, aid), v in res.items()
                        if p == "bluesky" and v["status"] == "ok"]
                profs, asked, failed = runner.profiles(dids) if dids else ({}, 0, 0)
                out.requests["bluesky_profiles"] = out.requests.get("bluesky_profiles", 0) + asked
                for did, prof in profs.items():
                    res[("bluesky", did)]["profile"] = prof
                    made = when_of(prof.get("created_at"))
                    if made and not res[("bluesky", did)].get("created_at"):
                        res[("bluesky", did)]["created_at"] = made
                if failed:
                    out.notes.append(f"bluesky_profiles: {failed} of {asked} request(s) failed; "
                                     "those accounts' Bio is unknown")
                log(f"  bluesky profiles: {len(profs)} of {len(dids)} read in {asked} "
                    f"request(s){f', {failed} failed' if failed else ''}")
            elif platform == "x":
                found = Counter((v.get("profile") or {}).get("found_on", "none")
                                for (p, _), v in res.items() if p == "x" and v["status"] == "ok")
                if found:
                    # A FIELD THAT MOVED shows here as a count, not as empty bios.
                    log("  x profiles from the posts' payload: "
                        + ", ".join(f"{k} {n}" for k, n in sorted(found.items())))
        finally:
            runner.close()
    return res


# ── stage C: the score's inputs and the account labels ───────────────────────────────


def when_of(raw: Any) -> datetime | None:
    """An ISO time (Bluesky's `createdAt`) as a datetime; None when it is not one."""
    if not isinstance(raw, str) or not raw:
        return None
    try:
        at = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=UTC)


#: What counts as ENGAGEMENT on a post (E): likes, replies, reposts, quotes. X's
#: `score` is its likes. Views and bookmarks are left out: X alone reports them.
ENGAGEMENT_KEYS = ("score", "likes", "comments", "reposts", "quotes")


def engagement_of(item) -> int | None:
    """Likes + replies + reposts + quotes of one post; None when the provider sent none
    of them (unknown, rule 6)."""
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


def profile_inputs(profile: dict | None, domains: list[str], cfg: Config) -> dict | None:
    """The profile kept for B and the approver: its counts, its bio (at most 500
    characters), and the AI and industry terms the bio names, matched with the board's
    own term rules (`rules.ai_terms_found`, `rules.domain_terms_found`). None when no
    profile was read (B unknown, rule 6)."""
    from collect.industry_ai.rules import ai_terms_found, domain_terms_found

    if profile is None:
        return None
    bio = profile.get("bio")
    text = bio.strip() if isinstance(bio, str) else ""
    return {
        "bio": bio[:500] if isinstance(bio, str) else None,
        "followers": profile.get("followers"), "following": profile.get("following"),
        "posts_count": profile.get("posts_count"), "verified": profile.get("verified"),
        "found_on": profile.get("found_on"),
        # None: the bio itself was not read (a field X moved), so B is unknown.
        "bio_ai_terms": (ai_terms_found(text, cfg) if text else []) if bio is not None else None,
        "bio_domain_terms": ({d: (domain_terms_found(text, cfg.domains[d], cfg) if text else [])
                              for d in domains if d in cfg.domains}
                             if bio is not None else None),
    }


def _share(n: int, d: int) -> float | None:
    return round(n / d, 4) if d else None   # no posts: unknown, never 0 (rule 6)


def _host(link: str | None) -> str:
    try:
        return (urlsplit(link or "").hostname or "").lower().removeprefix("www.")
    except ValueError:  # a malformed link (an unclosed IPv6 bracket) is no host
        return ""


#: Hosts that are never "its own site": the platforms, shorteners and link pages.
_NOT_OWN_HOSTS = ("bsky.app", "bsky.social", "x.com", "twitter.com", "t.co", "bit.ly",
                  "linktr.ee", "youtu.be", "dev.to")


def account_facts(items: list, handle: str | None, profile: dict | None,
                  account: dict) -> dict:
    """WHAT THE JUDGE IS TOLD ABOUT THE ACCOUNT, counted by code (Parvathi, 2026-12-11:
    "the posts and accounts are not much engaged, then how do they have a quality score
    of 4 and 5"): followers, its life and pace, how much its own posts are engaged with,
    and how much of what it posts links out - and to ITS OWN sites (a host naming its
    handle, or written in its bio). Self-promotion caps the rating (`judge.instructions`);
    low engagement alone does not. An unknown stays None, never 0 (rule 6)."""
    own = [it for it in items if not it.reply_to]
    hosts = Counter(h for it in own if (h := _host(it.link)))
    name = (handle or "").lower().lstrip("@").split(".")[0]
    bio = ((profile or {}).get("bio") or "").lower()
    own_hosts = {h for h in hosts if h not in _NOT_OWN_HOSTS and not any(
        h.endswith("." + x) for x in _NOT_OWN_HOSTS) and (
        (len(name) >= 4 and name in h.replace("-", "").replace(".", "")) or h in bio)}
    prof = profile or {}
    return {
        "followers": prof.get("followers"), "following": prof.get("following"),
        "posts_total": prof.get("posts_count"),
        "account_age_days": account.get("account_age_days"),
        "posts_per_day": account.get("posts_per_day_rate"),
        "engagement_median": account.get("engagement_median"),
        "engagement_posts": account.get("engagement_posts"),
        "own_posts_read": len(own),
        "with_link": sum(1 for it in own if _host(it.link)),
        "to_own_sites": sum(1 for it in own if _host(it.link) in own_hosts),
        "top_link_hosts": hosts.most_common(3),
    }


#: Signals that make a post CONCRETE (2026-12-11): figures, a reasoned case, a use told.
CONCRETE_SIGNALS = ("two_numbers", "reasoned_view", "use_case_story")


def is_bait(item, r, dcfg: dict) -> bool:
    """A kept post that is a LISTICLE or ENGAGEMENT BAIT (2026-12-11): the board's
    `list_post` flag, or one of `stage_c.bait_patterns` (case ignored)."""
    if r.verdict != "kept":
        return False
    if "list_post" in r.flags:
        return True
    text = item.text if hasattr(item, "text") else (item.body or "")
    return any(re.search(p, text, re.I | re.M) for p in dcfg["stage_c"]["bait_patterns"])


def profile_signals(prof: dict | None, handle: str | None, age_days: int | None,
                    dcfg: dict) -> list[str]:
    """THE ACCOUNT SIGNALS (2026-12-11, `account_signals`) from its profile. A signal
    whose input is unknown is never set (rule 6)."""
    sg = dcfg["account_signals"]
    if not prof:
        return []
    out = []
    fo, fi = prof.get("followers"), prof.get("following")
    if (isinstance(fo, int) and isinstance(fi, int)
            and fi >= int(sg["follow_farm_min_following"])
            and fo < fi * float(sg["follow_farm_max_ratio"])):
        out.append("follow_farm")
    pc = prof.get("posts_count")
    if isinstance(pc, int) and age_days and pc / max(age_days, 1) > float(
            sg["flood_posts_per_day"]):
        out.append("posts_flood")
    bio = prof.get("bio")
    if isinstance(bio, str) and any(re.search(x, bio, re.I) for x in sg["selling_bio_patterns"]):
        out.append("selling_bio")
    if (bio is not None and not str(bio).strip() and handle
            and sum(ch.isdigit() for ch in handle) >= int(sg["faceless_min_digits"])):
        out.append("faceless")
    return out


def bio_posts(items: list, results: dict, cfg: Config | None, *, is_bot=None) -> list:
    """POSTS ON TOPIC THROUGH THE BIO, AFTER THE BOARD'S OWN CHECKS (2026-12-11: "only
    code passed ... should reach jev"). The board drops a post with an AI term and no
    industry term at its first check (`no_domain_term`), before its duplicate, spam,
    promotion, bot, language and too-short checks, so here each one is put through
    those checks (`rules.filter_reason`) and a copy of a post already counted (the
    board's `copy_text`) is left out. Dated original posts only. None without `cfg`."""
    if cfg is None:
        return []
    from collect.industry_ai.rules import copy_text, filter_reason

    seen = {copy_text(it.text) for it in items if results[it.id].verdict == "kept"}
    out = []
    for it in items:
        r = results[it.id]
        if (it.reply_to or not it.created_at or r.verdict != "dropped"
                or r.reason != "no_domain_term"):
            continue
        why, _ = filter_reason(it, cfg, is_bot=is_bot or (lambda item: False))
        key = copy_text(it.text)
        if why or key is None or key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out


def cap_bio(posts: list, kept_n: int, dcfg: dict) -> list:
    """The bio posts that may count: at most `qualify.bio_max_per_kept` per kept
    on-topic post (rounded down), newest first (Parvathi, 2026-12-11)."""
    n = int(kept_n * float(dcfg["qualify"]["bio_max_per_kept"]))
    return sorted(posts, key=lambda it: it.created_at, reverse=True)[:n]


def profile_check(profile: dict | None, handle: str | None, age_days: int | None,
                  dcfg: dict) -> tuple[list[str], list[str]]:
    """THE PROFILE STEP (the rework's stage 3): (its profile labels, the ones that set
    it aside before its posts are read: `set_aside.profile`). Unknown inputs set no
    label (rule 6)."""
    labels = profile_signals(profile, handle, age_days, dcfg)
    return labels, [x for x in labels if x in dcfg["set_aside"]["profile"]]


def account_inputs(items: list, results: dict, *, domains: list[str], dcfg: dict,
                   created_at: datetime | None, lookup_status: str, truncated: bool | None,
                   now: datetime, cfg: Config | None = None, profile: dict | None = None,
                   platform: str | None = None, handle: str | None = None, is_bot=None,
                   share_ids: set | None = None) -> tuple[dict, list[str], list[str]]:
    """(inputs, labels, sample links) for one looked-up account whose lookup RAN
    (`ok` or `failed`; a `not_run` account is never passed here). INPUTS only: the
    score is computed where the Admin list is sorted and never stored (rule 3).
    Every check here is a LABEL (rule 8); none removes the account.

    `truncated`: the lookup stopped at its page cap, so the posts are the newest only.
    Then the span they cover says nothing about how long the account has posted:
    `history_days` is None (unknown, rule 6), and emerging is asked of the account's
    age alone. Automation reads the most posts on one day AND the rate over the span
    read (review, 2026-12-10)."""
    c = dcfg["stage_c"]
    hosts = {h.lower() for h in c["evidence_hosts"]}
    dated = [it for it in items if results[it.id].reason not in ("outside_window",)]
    posts = len(dated)
    kept = [it for it in dated if results[it.id].verdict == "kept"]
    # ITS OWN POSTS ARE ITS ORIGINALS (2026-12-11): a reply is conversation, and a
    # chatty reply thread drowned the share of what it posts about.
    originals = [it for it in dated if not it.reply_to]
    # THE SHARE SAMPLE (rework fix 9): an X lookup adds a page of the account's AI
    # posts, all on topic by design, so its SHARES and JUNK CHECKS are read over the
    # plain page only (`share_ids`); counts and weeks over everything read.
    s_dated = dated if share_ids is None else [it for it in dated if it.id in share_ids]
    s_kept = [it for it in s_dated if results[it.id].verdict == "kept"]
    s_originals = [it for it in s_dated if not it.reply_to]
    in_sample = (lambda it: True) if share_ids is None else (lambda it: it.id in share_ids)
    prof = profile_inputs(profile, domains, cfg) if cfg is not None else None
    # A BRAND ACCOUNT (2026-12-11, contract `brand`): its bio reads as a company or a
    # product, or its original posts speak as "we/our" and never "I/my".
    br = dcfg["brand"]
    i_re, we_re = re.compile(br["i_pattern"], re.I), re.compile(br["we_pattern"], re.I)
    i_said = {it.id for it in originals if i_re.search(it.body or "")}
    we_only = sum(1 for it in originals
                  if it.id not in i_said and we_re.search(it.body or ""))
    voiced = we_only + len(i_said)
    bio = (prof or {}).get("bio")
    bio_brand = (any(re.search(x, bio, re.I) for x in br["bio_patterns"])
                 if isinstance(bio, str) else None)
    we_share = round(we_only / voiced, 4) if voiced else None
    community = bool(platform) and is_community(platform)
    # A community has many voices: the brand rule is about one account speaking.
    brand = not community and (bool(bio_brand) or (
        voiced >= int(br["min_posts"]) and we_share > float(br["we_share_above"])))

    def is_real_work(it) -> bool:
        """Real work; for a brand account, not its own tool or product posts, and its
        own voice only when a person speaks ("I")."""
        r = results[it.id]
        if not brand:
            return real_work(r)
        sig = _signals(r)
        return r.verdict == "kept" and "selling_pitch" not in sig and (
            r.content_type in PRIORITY_TYPES and r.content_type != "tool_or_product"
            or (("voice_first_hand" in r.flags or "use_case_story" in sig)
                and it.id in i_said))

    # POSTS ON TOPIC THROUGH THE BIO (`qualify.bio_ai_posts`): an original post with an
    # AI term and no industry term, from an account whose bio names the industry - and
    # only one that passes the board's own post checks (`bio_posts`).
    no_term = bio_posts(originals, results, cfg, is_bot=is_bot)
    bio_terms = (prof or {}).get("bio_domain_terms") or {}
    per_dom = {}
    for d in domains:
        mine = [it for it in kept if d in results[it.id].domains and not it.reply_to]
        pri = [it for it in mine if results[it.id].content_type in PRIORITY_TYPES]
        weeks = {week_of(it.created_at) for it in mine if it.created_at}
        talk = [it for it in mine if makes_a_point(it, results[it.id],
                                                   dcfg["qualify"]["discussion"], i_said)]
        # At most `qualify.bio_max_per_kept` bio posts per kept on-topic post, newest
        # first (2026-12-11): the bio route adds to an account's own posts, it never
        # carries it.
        via_bio = cap_bio(no_term, len(mine), dcfg) if bio_terms.get(d) else []
        per_dom[d] = {
            "on_topic": len(mine),
            "relevance": _share(sum(map(in_sample, mine)), len(s_originals)),
            "weeks": len(weeks),
            # Through the bio: counted apart, and with them the weeks and the share.
            "bio_ai_posts": len(via_bio),
            "weeks_any": len(weeks | {week_of(it.created_at) for it in via_bio
                                      if it.created_at}),
            "relevance_any": _share(sum(map(in_sample, mine)) + sum(map(in_sample, via_bio)),
                                    len(s_originals)),
            "types": dict(Counter(results[it.id].content_type for it in mine)),
            "priority": len(pri),
            "discussion": len(talk),
            "discussion_weeks": len({week_of(it.created_at) for it in talk
                                     if it.created_at}),
            # A person's own voice ("I ..."), read by the brand rule.
            "i_voice": sum(it.id in i_said for it in mine),
            # Different people behind the on-topic posts (a community needs several).
            "authors": len({it.author_id for it in mine if it.author_id}),
            # Its own voice, and real work (a priority type or its own voice).
            "first_hand": sum("voice_first_hand" in results[it.id].flags for it in mine),
            "first_hand_other": sum("voice_first_hand" in results[it.id].flags
                                    and results[it.id].content_type not in PRIORITY_TYPES
                                    for it in mine),
            "real_work": sum(is_real_work(it) for it in mine),
            # Over its PRIORITY posts (plan §6 V): a primary source behind the work.
            "evidence": sum(any(_host(it.link) == h or _host(it.link).endswith("." + h)
                                for h in hosts) for it in pri),
            # CONCRETE on-topic posts (2026-12-11): figures, a reasoned case or a use
            # told, or a link to a paper, code or data. Read by Verifiable evidence.
            "concrete": sum(bool(set(_signals(results[it.id])) & set(CONCRETE_SIGNALS))
                            or any(_host(it.link) == h or _host(it.link).endswith("." + h)
                                   for h in hosts) for it in mine),
            # The most on-topic posts one person wrote here (a community's check).
            "top_author": max(Counter(it.author_id for it in mine).values(), default=0),
        }
    flag = lambda name: sum(name in results[it.id].flags for it in s_kept)  # noqa: E731
    # AUTOMATION READS ORIGINAL POSTS ONLY (review, 2026-12-10): a Bluesky lookup
    # returns replies too, and a conversation or a thread is not automation.
    own = [it for it in dated if it.created_at and not it.reply_to]
    by_day = Counter(it.created_at.date() for it in own)
    times = sorted(it.created_at for it in own)
    span_days = (times[-1] - times[0]).total_seconds() / 86400 if len(times) >= 2 else None
    # How long the account has posted, over EVERY dated post read, replies included.
    every = sorted(it.created_at for it in dated if it.created_at)
    hist_days = ((every[-1] - every[0]).total_seconds() / 86400 if len(every) >= 2
                 else None)
    # The rate over what was read, over at least `automation_min_posts` dated posts AND
    # at least one day: a burst (25 posts in an hour, someone live-posting an event)
    # scaled up to a day read as "600 a day" in the first local run (2026-12-11), from
    # an account that never posted more than 25 in a day. Shorter: no rate (rule 6), and
    # the busiest day alone decides.
    rate = (round(len(times) / span_days, 1)
            if span_days is not None and span_days >= 1
            and len(times) >= int(c["automation_min_posts"]) else None)
    # E: engagement over the account's ORIGINAL posts read (a reply's engagement is the
    # conversation's), each post's likes + replies + reposts + quotes.
    eng = [e for e in (engagement_of(it) for it in dated if not it.reply_to) if e is not None]
    acct = {
        "posts": posts,
        "originals": len(originals),
        "kept": len(kept),
        "selling": sum(is_selling(results[it.id]) for it in s_dated),
        "copies": sum(results[it.id].reason in COPY_REASONS for it in s_dated),
        "filler": flag("generated_looking"),
        "link_only": flag("link_only"),
        "non_english": sum(results[it.id].reason == "non_english" for it in s_dated),
        "news": sum(results[it.id].content_type == "news" for it in s_kept),
        # FIRST-HAND OVER KEPT POSTS (plan §6 F): the flag is set only on kept posts, so
        # the share is first-hand kept posts over kept posts - one population.
        "first_hand": flag("voice_first_hand"),
        "max_per_day": max(by_day.values(), default=0),
        "posts_per_day_rate": rate,
        "truncated": truncated,
        "history_days": (None if truncated or hist_days is None else int(hist_days)),
        "account_age_days": (now - created_at).days if created_at else None,
        "engagement_posts": len(eng),
        "engagement_median": _median(eng),
        # Listicles and engagement bait among its kept posts (2026-12-11).
        "bait": sum(is_bait(it, results[it.id], dcfg) for it in s_kept),
        # AI-WRITTEN FILLER OVER ALL ITS OWN POSTS (2026-12-11): the board flags it on
        # kept posts only, so the board's own check (`rules.review_flags`) is run on
        # every original post read. None without the board's config.
        "filler_all": (sum("generated_looking" in review_flags(it, cfg) for it in s_originals)
                       if cfg is not None else None),
        # A COMMUNITY'S QUALITY (2026-12-11): the median comments its posts get (None:
        # Reddit gave no counts), and how many of its posts moderators removed.
        "comments_median": _median([it.engagement["comments"] for it in originals
                                    if isinstance(it.engagement.get("comments"), int)]),
        "removed": sum(results[it.id].reason == "removed_or_deleted" for it in dated),
        # The brand rule's counts: bio None = no bio read; we_share over the original
        # posts that speak as "I" or "we" (None: none do).
        "brand": {"is": brand, "bio": bio_brand, "we_only": we_only,
                  "i_voice": len(i_said), "we_share": we_share},
    }
    labels = []
    if lookup_status != "ok":
        labels.append("lookup_failed")
    elif posts == 0:
        labels.append("no_recent_posts")
    else:
        for name, n, above in (("selling", acct["selling"], c["selling_above"]),
                               ("copying", acct["copies"], c["copying_above"]),
                               ("non_english", acct["non_english"], c["non_english_above"])):
            if s_dated and n / len(s_dated) > above:
                labels.append(name)
        own_min = int(dcfg["stage_b"]["min_posts"])
        if (acct["filler_all"] is not None and len(originals) >= own_min
                and s_originals
                and acct["filler_all"] / len(s_originals) > float(c["filler_above"])):
            labels.append("filler")
        # MOSTLY REPLIES (2026-12-11): its own posts are a small share of what it posts.
        # Only for an account ALSO short of its own posts (rework fix 13): a genuine
        # person who mostly talks in replies but posts enough of its own stays.
        if (len(s_dated) >= own_min
                and len(originals) < int(floors(dcfg, platform)["min_originals"])
                and len(s_originals) / len(s_dated) < float(c["min_own_share"])):
            labels.append("mostly_replies")
        if kept:
            for name, n, above in (("filler", acct["filler"], c["filler_above"]),
                                   ("link_only", acct["link_only"], c["link_only_above"]),
                                   ("news_account", acct["news"], c["news_above"])):
                if s_kept and n / len(s_kept) > above:
                    labels.append(name)
        if not community and max(acct["max_per_day"], acct["posts_per_day_rate"] or 0) > int(
                c["automation_posts_per_day"]):
            labels.append("automation")
        if brand:
            labels.append("brand_account")
        if (len(s_kept) >= int(dcfg["stage_b"]["min_posts"])
                and acct["bait"] / len(s_kept) > float(c["bait_above"])):
            labels.append("listicle")
        if not community:
            labels += profile_signals(prof, handle, acct["account_age_days"], dcfg)
    acct["community"] = community
    acct["platform"] = platform
    age, hist = acct["account_age_days"], acct["history_days"]
    if not community and (
            (age is not None and age < int(c["emerging_account_days"]))
            or (hist is not None and hist < int(c["emerging_history_days"]))):
        labels.append("emerging")
    sample = []
    for it in sorted(kept, key=lambda it: (results[it.id].content_type not in PRIORITY_TYPES,
                                           -(it.created_at or now).timestamp())):
        if len(sample) >= int(dcfg["lookup"]["max_sample_links"]):
            break
        sample.append(it.url)
    out = {"domains": per_dom, "account": acct}
    if cfg is not None:
        out["profile"] = prof
    # A label set twice (filler, from its kept posts and from all its posts) is one.
    return out, list(dict.fromkeys(labels)), sample


def floors(dcfg: dict, platform: str | None) -> dict:
    """`qualify` with its platform's overrides (`qualify.platform_overrides`, rework fix
    10): dev.to authors post less often than people on X or Bluesky."""
    q = dcfg["qualify"]
    return {**q, **(q["platform_overrides"].get(platform or "") or {})}


def acct_platform(inputs: dict) -> str | None:
    return (inputs.get("account") or {}).get("platform")


def qualify(inputs: dict, stage_b_labels: list[str], dcfg: dict
            ) -> tuple[list[str], list[str], dict[str, str]]:
    """THE GATE (2026-12-11): (domains it qualifies in, why not, how it qualified in each:
    `real_work` or `discussion`). A GENUINE ACCOUNT WITH REAL POSTS, per domain over its
    original posts, by one of two routes:

    REAL WORK: `qualify.min_on_topic` on-topic posts in `qualify.min_weeks` weeks, at
    least `qualify.min_real_work` of them real work.
    DISCUSSION ("minimum 3 discussion posts is fine", 2026-12-11): at least
    `qualify.discussion.min_posts` on-topic posts typed discussion, in
    `qualify.discussion.min_weeks` weeks, and no post read as selling.

    Both need on-topic posts at least `qualify.min_share` of its originals. With
    `qualify.bio_ai_posts`, posts on topic through the bio count toward the on-topic
    posts, their weeks and the share (never toward real work or discussions). A
    `one_product` account (stage B) needs a post in its own voice; a `brand_account`
    a post in a person's voice ("I ...").

    `why` is read from the domain closest to qualifying (most on-topic posts) and is
    empty when it qualifies somewhere. It is exactly `["too_few_weeks_read"]` when the
    only failure is weeks a cut-off lookup could not read: unknown, not a fail (the
    caller keeps such an account queued).

    THE JUDGE DECIDES (`qualify.judge_decides`, Parvathi 2026-12-11, after two runs in
    which these floors passed a news curator and a crypto-bot advert and dropped every
    other account): the share, weeks, real-work and discussion floors become SIGNALS
    that order the judge's queue, never a drop. A domain passes with at least
    `qualify.judge_min_on_topic` on-topic posts and none of the account-level reasons
    (one product with no own voice, a brand with no person's voice, a community's
    checks). Its route says what it showed: real work, discussions, or AI posts only."""
    q = floors(dcfg, acct_platform(inputs))
    qd, bio_on = q["discussion"], bool(q["bio_ai_posts"])
    acct, doms = inputs["account"], inputs["domains"]
    if not acct.get("originals"):
        return [], ["no_recent_posts"], {}
    # ENOUGH OF ITS OWN POSTS TO JUDGE (2026-12-11): under `min_originals` read, it is
    # not judged a genuine account at all.
    if int(acct["originals"]) < int(q["min_originals"]):
        return [], ["too_few_own_posts"], {}
    brand = bool((acct.get("brand") or {}).get("is"))
    # A COMMUNITY (a subreddit): in place of weeks, on-topic posts from at least
    # `community.min_authors` different people (its newest posts span days).
    community = bool(acct.get("community"))
    min_authors = int(dcfg["community"]["min_authors"])
    routes, fails = {}, {}
    for d, v in doms.items():
        on = v["on_topic"] + (v["bio_ai_posts"] if bio_on else 0)
        weeks = v["weeks_any"] if bio_on else v["weeks"]
        share = v["relevance_any"] if bio_on else v["relevance"]
        common = []
        if share is None or share < float(q["min_share"]):
            common.append("low_share")
        if "one_product" in stage_b_labels and not v["first_hand"]:
            common.append("one_product")
        if brand and not v["i_voice"]:
            common.append("brand_account")
        work = []
        if on < int(q["min_on_topic"]):
            work.append("too_few_on_topic")
        if community:
            cm = dcfg["community"]
            if v["authors"] < min_authors:
                common.append("too_few_authors")
            # COMMUNITY QUALITY (2026-12-11): it talks, no one person carries it, and
            # its moderators did not remove much. An unknown count never fails it.
            med = acct.get("comments_median")
            if med is not None and med < int(cm["min_median_comments"]):
                common.append("few_comments")
            if v["on_topic"] and v["top_author"] / v["on_topic"] > float(
                    cm["max_top_author_share"]):
                common.append("one_poster_dominates")
            if acct.get("posts") and acct.get("removed", 0) / acct["posts"] > float(
                    cm["max_removed_share"]):
                common.append("heavily_removed")
        elif weeks < int(q["min_weeks"]):
            # A cut-off lookup's weeks are a floor: said apart, never as a plain fail.
            work.append("too_few_weeks_read" if acct.get("truncated") else "too_few_weeks")
        if v["real_work"] < int(q["min_real_work"]):
            work.append("no_real_work")
        if q["judge_decides"]:
            # Only the account-level reasons drop; the floors are read by the judge.
            junk = [x for x in common if x != "low_share"]
            if not junk and on >= int(q["judge_min_on_topic"]):
                routes[d] = ("real_work" if v["real_work"] >= int(q["min_real_work"])
                             else "discussion" if v["discussion"] else "ai_posts")
            else:
                fails[d] = junk + ([] if on >= int(q["judge_min_on_topic"])
                                   else ["too_few_on_topic"])
            continue
        talk = []
        if v["discussion"] < int(qd["min_posts"]):
            talk.append("too_few_discussions")
        if not community and v["discussion_weeks"] < int(qd["min_weeks"]):
            talk.append("too_few_discussion_weeks")
        # One selling post blocks a PERSON's discussion route; a community has many
        # authors, and its selling SHARE is already checked (`stage_c.selling_above`).
        if acct.get("selling") and not community:
            talk.append("selling_post")
        if not common and not work:
            routes[d] = "real_work"
        elif not common and not talk:
            routes[d] = "discussion"
        elif not common and work == ["too_few_weeks_read"]:
            fails[d] = ["too_few_weeks_read"]
        else:
            # The discussion route's reasons only where the account has discussions.
            fails[d] = common + work + (talk if v["discussion"] else [])
    if routes:
        return sorted(routes), [], dict(sorted(routes.items()))
    # UNKNOWN IN ANY DOMAIN IS NOT A FAIL (review, 2026-12-11): when some domain's only
    # shortfall is weeks a cut-off lookup could not read, the account is not judged.
    if any(f == ["too_few_weeks_read"] for f in fails.values()):
        return [], ["too_few_weeks_read"], {}
    closest = max(sorted(fails), key=lambda d: doms[d]["on_topic"]) if fails else None
    return [], (fails[closest] if closest else ["too_few_on_topic"]), {}


# ── the gate before the judge, and what the judge reads (the rework, 2026-12-11) ──────


def _band(value, bands) -> int:
    for floor, pts in bands:
        if value >= floor:
            return int(pts)
    return 0


def evidence_score(dom: dict, account: dict, dcfg: dict) -> dict:
    """THE EVIDENCE PARTS OF THE TRUST SCORE for one industry (`score.gate.parts`), as
    the Discovered accounts page shows them: P real work, C consistency, F first-hand
    voice, V verifiable evidence. A part with too little to read is None (unknown,
    rule 6), never 0. Bio, engagement and mentions are not here: they are shown, never
    gated on (rework fix 11)."""
    sc = dcfg["score"]
    types = dom.get("types") or {}
    pri = [(t, n) for t, n in types.items() if t in sc["type_points"]]
    fh = int(dom.get("first_hand_other") or 0)
    n_pri = sum(n for _, n in pri) + fh
    pts = sum(sc["type_points"][t] * n for t, n in pri) + int(sc["first_hand_points"]) * fh
    kept = account.get("kept") or 0
    first = account.get("first_hand")
    on = int(dom.get("on_topic") or 0)
    return {
        "P": (round(sc["p_scale"] * pts / n_pri) if n_pri >= int(sc["p_min_posts"]) else None),
        "C": _band(dom.get("weeks") or 0, sc["c_bands"]) if account.get("posts") else None,
        "F": _band(first / kept, sc["f_bands"]) if kept and first is not None else None,
        "V": (_band(int(dom.get("concrete") or 0) / on, sc["v_bands"]) if on else None),
    }


def score_gate(inputs: dict, ok_domains: list[str], dcfg: dict
               ) -> tuple[bool, dict[str, dict]]:
    """THE GATE BEFORE THE JUDGE (the rework's stage 4, `score.gate`): an account goes to
    the judge when, in at least one industry it qualified in, at least `min_known` of
    the gate's parts are known and they sum to at least `min_points`. Returns (passes,
    each industry's parts with their total and whether it passed)."""
    g = dcfg["score"]["gate"]
    out, passed = {}, False
    for d in ok_domains:
        parts = evidence_score(inputs["domains"][d], inputs["account"], dcfg)
        known = {k: v for k, v in parts.items() if k in g["parts"] and v is not None}
        total = sum(known.values())
        ok = len(known) >= int(g["min_known"]) and total >= float(g["min_points"])
        out[d] = {"parts": parts, "known": len(known), "total": total, "passed": ok}
        passed = passed or ok
    # `score.gate.drop: false` (2026-12-11): the gate ORDERS the judge's queue (by
    # `total`) and drops nobody; the judge decides.
    return (passed or not bool(g["drop"])), out


def judge_posts(items: list, results: dict, ok_domains: list[str], dcfg: dict, *,
                seed: str, cfg: Config | None = None, is_bot=None, bio_ok: bool = False
                ) -> list[dict]:
    """WHAT THE JUDGE READS for one account (rework fix 14): up to `judge.top_posts` of
    its best on-topic posts (real work first, then newest) marked `best`, and up to
    `judge.sample_posts` of its OTHER own posts picked at random (seeded by the run, so
    a re-run picks the same) marked `sample`, so the judge sees what it usually posts,
    not only its best. Dated original posts of this run's lookup only - never a stored
    post. `bio_ok`: its bio names the industry, so checked bio posts may count, under
    the same cap as qualifying."""
    jd = dcfg["judge"]
    own = [it for it in items if not it.reply_to and it.created_at]
    best = [it for it in own if results[it.id].verdict == "kept"
            and set(results[it.id].domains) & set(ok_domains)]
    if bio_ok and dcfg["qualify"]["bio_ai_posts"]:
        best += cap_bio(bio_posts(items, results, cfg, is_bot=is_bot), len(best), dcfg)
    best.sort(key=lambda it: (not real_work(results[it.id]), -it.created_at.timestamp()))
    best = best[: int(jd["top_posts"])]
    taken = {it.id for it in best}
    rest = sorted((it for it in own if it.id not in taken), key=lambda it: it.id)
    sample = random.Random(seed).sample(rest, min(int(jd["sample_posts"]), len(rest)))
    return ([{"mark": "best", "text": f"{it.title}\n{it.body}".strip(),
              "type": results[it.id].content_type} for it in best]
            + [{"mark": "sample", "text": f"{it.title}\n{it.body}".strip(),
                "type": results[it.id].content_type} for it in sample])


#: Link hosts that say nothing about who someone is (a shortener, a link page, the
#: platforms themselves): never read as two accounts being one person.
_GENERIC_HOSTS = ("t.co", "bit.ly", "linktr.ee", "x.com", "twitter.com", "bsky.app",
                  "reddit.com", "dev.to", "youtube.com", "youtu.be", "linkedin.com",
                  "instagram.com", "facebook.com", "beacons.ai")
#: A link in a bio: with its scheme, or a bare domain ending in a common web ending (so
#: "Node.js" or "e.g." is never read as a link and never merges two people).
_URL = re.compile(r"https?://[^\s)\]>,]+|\b(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\."
                  r"(?:com|dev|io|ai|org|net|co|me|app|xyz|blog|tech|uk|so|site|page)\b"
                  r"(?:/[^\s)\]>,]*)?", re.I)


def person_keys(platform: str, handle: str | None, bio: str | None) -> set[str]:
    """What identifies a PERSON across platforms (2026-12-11): the handle's name part
    (an X handle; a Bluesky `<name>.bsky.social`; a dev.to username) and the personal
    links in the bio (host and path, generic hosts left out)."""
    keys = set()
    h = (handle or "").lower().lstrip("@")
    if platform == "bluesky":
        h = h[: -len(".bsky.social")] if h.endswith(".bsky.social") else ""
    if platform in ("x", "bluesky", "devto") and len(h) >= 4:
        keys.add(f"handle:{h}")
    for u in _URL.findall(bio or ""):
        parts = urlsplit(u if "://" in u else f"https://{u}")
        host = (parts.hostname or "").lower().removeprefix("www.")
        if host and not any(host == g or host.endswith("." + g) for g in _GENERIC_HOSTS):
            keys.add(f"link:{host}{parts.path.rstrip('/').lower()}")
    return keys


def same_person(rows: list[dict]) -> dict[tuple[str, str], tuple[str, str]]:
    """ONE PERSON ON TWO PLATFORMS COUNTS ONCE (2026-12-11). `rows`: confirmed accounts
    {platform, account_id, handle, bio, real_work}. Accounts sharing a handle name or a
    personal bio link are one person; the one with the most real-work posts is KEPT
    (then X, Bluesky, dev.to). Returns each OTHER account -> the one kept."""
    order = {"x": 0, "bluesky": 1, "devto": 2}
    by_key: dict[str, list[dict]] = {}
    for r in rows:
        if r["platform"] in order:
            for k in person_keys(r["platform"], r.get("handle"), r.get("bio")):
                by_key.setdefault(k, []).append(r)
    parent: dict[tuple, tuple] = {}

    def find(x):
        while parent.get(x, x) != x:
            x = parent[x]
        return x

    for group in by_key.values():
        if len({g["platform"] for g in group}) < 2:
            continue   # the same handle on ONE platform is two accounts, not one
        ids = [(g["platform"], g["account_id"]) for g in group]
        for other in ids[1:]:
            parent[find(other)] = find(ids[0])
    clusters: dict[tuple, list[dict]] = {}
    for r in rows:
        who = (r["platform"], r["account_id"])
        if who in parent or any(find(x) == who for x in parent):
            clusters.setdefault(find(who), []).append(r)
    out = {}
    for members in clusters.values():
        if len(members) < 2:
            continue
        keep = min(members, key=lambda r: (-int(r.get("real_work") or 0),
                                           order.get(r["platform"], 9), r["account_id"]))
        for r in members:
            if r is not keep:
                out[(r["platform"], r["account_id"])] = (keep["platform"], keep["account_id"])
    return out


def lookup_set_aside(labels: list[str], dcfg: dict) -> list[str]:
    """The stage C labels that set a looked-up account aside (`set_aside.lookup`)."""
    return [x for x in labels if x in dcfg["set_aside"]["lookup"]]


def as_json(obj: Any) -> str:
    """A JSON line for the run file: dataclasses and datetimes made plain."""
    def default(o):
        if dataclasses.is_dataclass(o):
            return dataclasses.asdict(o)
        if isinstance(o, (datetime, set)):
            return o.isoformat() if isinstance(o, datetime) else sorted(o)
        return str(o)
    return json.dumps(obj, default=default, ensure_ascii=False)
