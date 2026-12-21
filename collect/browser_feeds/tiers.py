"""The Industry AI tiers of each feed post: a RECORDED FIELD that decides nothing.

Restored 2026-12-14 at Parvathi's #746 review (anooj agreed the same day). The
SELECTED / SKIPPED status (selection.py) steers the account through the review
page's suggestions; if the same model's scores also measured whether steering
worked, a rise could mean the feed matches what that model likes. Condition 8
(CLAUDE.md, the fifth exception) therefore counts Tier 1 + 2 of the organic
posts, which code alone computes. That is this field's one named reader (rule
9); no status, review list or sample draw reads it.

No model (rule 2): `collect/industry_ai/rules.py` is code over the post's own
words, configured by `contract/industry_ai.yaml`, run unchanged; the registry's
model names are added to its AI terms as the lane adds them. The labels are
the ones the lane gave before 2026-12-11 (relevance.py, removed then and
restored here), so the baseline agreed on #743 is read with the same code.

TIERS, the question being "does this post connect an industry with AI, as a
use case, research, a tool or tips?" (anooj, 2026-12-09):

    1         an AI term AND an industry's terms AND a priority content type
              (`relevance.priority_types` in contract/browser_feeds.yaml)
    2         an AI term and an industry, another content type (news, discussion)
    3         an AI term, no industry named ("General AI" in the lane)
    0         no AI term
    filtered  the lane's filters drop it (too short, spam, promo, hiring, a
              sign-up ad, not English); `reason` says which
    maker     an AI post (tier 1, 2 or 3, kept in `ai_tier`) from the account of
              the tool or company it is about. Counted as organic, never as
              Tier 1 or 2. See `maker_of` for the two ways it is known.
    ad        the feed marked it an ad; never counted as organic
    None      no text was read, so no tier - never read as 0 (rule 6)

A feed post goes through the lane as a WATCHED post (option A, 2026-11-20): no
keyword query found it, so it is filed under every industry whose own terms
it names, and a post naming none is General AI, not dropped.
"""

from __future__ import annotations

import dataclasses
import re
from collections import Counter
from datetime import datetime
from typing import Any

from collect.browser_feeds import model_names
from collect.browser_feeds.makers import Makers, fold_account
from collect.industry_ai import config as iai_config
from collect.industry_ai import rules

#: The query key a feed post carries into the lane's rules; the `watch:` prefix
#: is what makes the lane treat it as found by a watch list, not by a keyword.
FEED_QUERY_KEY = "watch:feed:{platform}"

TIER_ORDER = ("1", "2", "3", "0", "maker", "filtered", "ad", "none")

#: Condition 8's tiers: an AI post that names an industry.
CONDITION8_TIERS = ("1", "2")


class TiersError(ValueError):
    pass


def load_rules(priority_types: tuple[str, ...], model_names_file: str) -> iai_config.Config:
    """The Industry AI rules, with the registry's model names added to the AI
    terms as the lane adds them (model_names.py), with their brand-less forms
    (`Config.registry_terms`, iai-22). `model_names_file` "" = none, on purpose; a
    set path that is missing is refused."""
    cfg = iai_config.load()
    unknown = [t for t in priority_types if t not in cfg.type_order]
    if unknown:
        raise TiersError(
            f"relevance.priority_types {unknown} are not content types of "
            f"contract/industry_ai.yaml (have {list(cfg.type_order)})"
        )
    try:
        names, _ = model_names.read(model_names_file)
    except model_names.ModelNamesError as e:
        raise TiersError(str(e)) from e
    return dataclasses.replace(cfg, extra_ai_terms=cfg.registry_terms(names))


# ── maker posts ──────────────────────────────────────────────────────────

_URL_OR_MENTION = re.compile(r"https?://\S+|@\w+")
_WORD = re.compile(r"[A-Za-z0-9]+")


def _fold(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _names_another(term: str, own_key: str, general: frozenset[str]) -> bool:
    if own_key in _fold(term) or _fold(term) in own_key:
        return False  # the author's own name ("Higgsfield" from @higgsfield)
    words = [w for w in re.split(r"[^a-z0-9]+", term.lower()) if w]
    return bool(words) and not all(w in general for w in words)


def maker_of(post: dict[str, Any], makers: Makers, rel, ai_terms: list[str]) -> dict | None:
    """Is this post from the account of what it is about? Two ways, both code:

    list    the author is on the person-kept maker list - a person's ruling;
    name    the author's handle is spelled out in the post's own words, as one
            to `maker_handle_max_words` consecutive words with case and spaces
            ignored: @ValsAI writing "now live on Vals AI". @mentions and links
            are removed first, so a post NAMING another account never counts.
            UNMEASURED (rule 8): it moves a post between tiers of a recorded
            field and drops nothing. Its known miss: a maker whose handle is
            not its product's name; the list covers those.

    A name match that ALSO names another model, product or lab is NOT a maker
    post: it gets `exempt` True and `names_others`, and stays in its tier. A
    LISTED account has no exemption: the person ruled the account.
    """
    author = post.get("author")
    if not author:
        return None
    if fold_account(author) in makers.accounts:
        return {"by": "list"}
    key = _fold(author)
    if len(key) < rel.maker_handle_min_chars:
        return None
    general = frozenset(rel.maker_general_words)
    words = _WORD.findall(_URL_OR_MENTION.sub(" ", post.get("text") or ""))
    for n in range(1, rel.maker_handle_max_words + 1):
        for i in range(len(words) - n + 1):
            if "".join(words[i : i + n]).lower() == key:
                hit = {"by": "name", "match": " ".join(words[i : i + n])}
                others = [t for t in ai_terms if _names_another(t, key, general)]
                if others:
                    return {**hit, "exempt": True, "names_others": others}
                return hit
    return None


# ── labels ───────────────────────────────────────────────────────────────


def _when(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _ai_label(post: dict[str, Any], cfg: iai_config.Config, priority: tuple[str, ...]) -> dict:
    if post.get("promoted") is True:
        return {"tier": "ad"}
    text = post.get("text")
    if text is None:
        return {"tier": None, "reason": "no text read"}
    item = rules.Item(
        id=f"{post['platform']}:{post['post_id']}",
        platform=post["platform"],
        external_id=post["post_id"],
        url=post["url"],
        title="",
        body=text,
        created_at=_when(post.get("created_at")),
        lang=post.get("lang"),
        query_keys={FEED_QUERY_KEY.format(platform=post["platform"])},
    )
    why, matched, ai_terms = rules.sieve(item, cfg)
    if why == "no_ai_term":
        return {"tier": "0"}
    if why is not None:  # pragma: no cover - a watched post is never dropped for its domain
        return {"tier": "filtered", "reason": why}
    reason, flags = rules.filter_reason(item, cfg)
    if reason is not None:
        return {"tier": "filtered", "reason": reason, "ai_terms": ai_terms}
    v = rules.label(item, matched, cfg)
    tier = "1" if v.domains and v.content_type in priority else ("2" if v.domains else "3")
    return {
        "tier": tier,
        "domains": v.domains,
        "groups": v.groups,
        "content_type": v.content_type,
        "ai_terms": ai_terms,
        "flags": sorted(set(flags) | set(v.flags)),
    }


def label_post(post: dict[str, Any], cfg: iai_config.Config, rel, makers: Makers) -> dict:
    """The tier of one post, as a dict stored beside it."""
    out = _ai_label(post, cfg, rel.priority_types)
    if out["tier"] in ("1", "2", "3"):
        maker = maker_of(post, makers, rel, out.get("ai_terms", []))
        if maker is not None and maker.get("exempt"):
            out = {**out, "maker_check": maker}  # named itself AND others: stays
        elif maker is not None:
            out = {**out, "ai_tier": out["tier"], "tier": "maker", "maker": maker}
    return out


def tier_of(post: dict[str, Any]) -> str | None:
    """A post's tier as stored, or None where it was never labelled."""
    t = post.get("industry_tier")
    return None if t is None else t.get("tier")


def label_record(
    record: dict[str, Any], cfg: iai_config.Config, rel, makers: Makers
) -> dict[str, Any]:
    """Label every post of one session record in place; store and return the summary.

    Counts carry their denominators (rule 7): organic = every post the feed did
    not mark as an ad and that has a tier, the same count as before 2026-12-11.
    `condition8` is Tier 1 + 2 "of the organic posts".
    """
    posts = [p for p in record.get("posts", []) if p.get("post_id")]
    for p in posts:
        p["industry_tier"] = label_post(p, cfg, rel, makers)
    tiers = Counter(str(tier_of(p)).lower() for p in posts)
    organic = sum(n for t, n in tiers.items() if t not in ("ad", "none"))
    summary = {
        "rules": f"industry_ai {cfg.pipeline_version}",
        "priority_types": list(rel.priority_types),
        "model_names": len(cfg.extra_ai_terms),
        "organic": organic,
        "tiers": {t: tiers.get(t, 0) for t in TIER_ORDER},
        "condition8": sum(tiers.get(t, 0) for t in CONDITION8_TIERS),
        "maker_list": {
            "path": makers.list_path,
            "present": makers.list_present,
            "accounts": len(makers.accounts),
        },
        "maker_by": dict(
            Counter(
                p["industry_tier"]["maker"]["by"] for p in posts if p["industry_tier"].get("maker")
            )
        ),
        "maker_exempt": sum(1 for p in posts if p["industry_tier"].get("maker_check")),
    }
    record["industry_tiers"] = summary
    return summary


def report_line(summary: dict | None) -> str:
    if not summary:
        return "  Industry AI tiers (recorded, decide nothing): not labelled"
    t = summary["tiers"]
    return (
        f"  Industry AI tiers (recorded, decide nothing; condition 8 counts Tier 1 + 2): "
        f"Tier 1 + 2 {summary['condition8']} of {summary['organic']} organic "
        f"(1: {t['1']}, 2: {t['2']}, 3: {t['3']}, 0: {t['0']}, maker: {t['maker']}, "
        f"filtered: {t['filtered']})"
    )
