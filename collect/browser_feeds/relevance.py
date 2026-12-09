"""How relevant is each feed post? The Industry AI lane's rules, run unchanged.

No model (rule 2): `collect/industry_ai/rules.py` is code over the post's own
words, configured by `contract/industry_ai.yaml`. Using the lane's rules, not
a second copy of them, means "Tier 1 in the feed" and "kept by the lane" mean
the same thing, and a rule change there re-labels the feed too (`reparse`).

TIERS, the question being "does this post connect an industry with AI, as a
use case, research, a tool or tips?" (anooj, 2026-12-09):

    1         an AI term AND an industry's terms AND a priority content type
              (`relevance.priority_types` in contract/browser_feeds.yaml)
    2         an AI term and an industry, another content type (news, discussion)
    3         an AI term, no industry named ("General AI" in the lane)
    0         no AI term
    filtered  the lane's filters drop it (too short, spam, promo, hiring, a
              sign-up ad, not English); `reason` says which
    maker     an AI post (tier 1, 2 or 3 by the rules above, kept in `ai_tier`)
              from the account of the tool or company it is about: a maker
              introducing its own product is not what the board wants, a person
              saying how they use it is (anooj, 2026-12-09). Counted as organic,
              never as Tier 1. See `maker_of` for the two ways it is known.
    ad        the feed marked it an ad; never counted as organic
    None      no text was read, so no tier - never read as 0 (rule 6)

A feed post goes through the lane as a WATCHED post (option A, 2026-11-20): no
keyword query found it, so it is filed under every industry whose own terms
it names, and a post naming none is General AI, not dropped.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from collect.industry_ai import config as iai_config
from collect.industry_ai import rules

#: The query key a feed post carries into the lane's rules; the `watch:` prefix
#: is what makes the lane treat it as found by a watch list, not by a keyword.
FEED_QUERY_KEY = "watch:feed:{platform}"

TIER_ORDER = ("1", "2", "3", "0", "maker", "filtered", "ad", "none")


class RelevanceError(ValueError):
    pass


# ── maker accounts ───────────────────────────────────────────────────────


def fold_account(handle: str) -> str:
    """`@Name`, `name` and `@NAME` are one X account: X compares handles without case."""
    return "@" + handle.strip().lstrip("@").lower()


@dataclass(frozen=True)
class Makers:
    """Who counts as a tool's or company's own account.

    `accounts` is the person-kept list (platforms.<p>.maker_list), folded; the
    two numbers bound the name match (relevance.maker in the contract).
    `list_present` False means the file does not exist yet, which the summary
    says, rather than reading as "a list with nobody on it".
    """

    accounts: frozenset[str]
    list_path: str
    list_present: bool
    handle_min_chars: int
    handle_max_words: int


def load_makers(list_path: str, handle_min_chars: int, handle_max_words: int) -> Makers:
    p = Path(list_path)
    present = p.is_file()
    accounts: set[str] = set()
    if present:
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                accounts.add(fold_account(line))
    return Makers(frozenset(accounts), list_path, present, handle_min_chars, handle_max_words)


def makers_for(cfg, plat) -> Makers:
    """The platform's Makers from the browser-feeds config and its maker list."""
    return load_makers(plat.maker_list, cfg.maker_handle_min_chars, cfg.maker_handle_max_words)


_URL_OR_MENTION = re.compile(r"https?://\S+|@\w+")
_WORD = re.compile(r"[A-Za-z0-9]+")


def maker_of(post: dict, makers: Makers) -> dict | None:
    """Is this post from the account of what it is about? Two ways, both code:

    list    the author is on the person-kept maker list - a person's ruling;
    name    the author's handle is spelled out in the post's own words, as one
            to `handle_max_words` consecutive words with case and spaces
            ignored: @ValsAI writing "now live on Vals AI". @mentions and links
            are removed first, so a post NAMING another account never counts.
            UNMEASURED (rule 8): checked on one session's 40 posts on
            2026-12-09, so a match labels and lists the post, it drops nothing.
            Its known miss: a maker whose handle is not its product's name
            (a lab account posting about its model); the list covers those.
    """
    author = post.get("author")
    if not author:
        return None
    acct = fold_account(author)
    if acct in makers.accounts:
        return {"by": "list"}
    key = re.sub(r"[^a-z0-9]", "", author.lower())
    if len(key) < makers.handle_min_chars:
        return None
    words = _WORD.findall(_URL_OR_MENTION.sub(" ", post.get("text") or ""))
    for n in range(1, makers.handle_max_words + 1):
        for i in range(len(words) - n + 1):
            if "".join(words[i : i + n]).lower() == key:
                return {"by": "name", "match": " ".join(words[i : i + n])}
    return None


def load_rules(priority_types: tuple[str, ...]) -> iai_config.Config:
    cfg = iai_config.load()
    unknown = [t for t in priority_types if t not in cfg.type_order]
    if unknown:
        raise RelevanceError(
            f"relevance.priority_types {unknown} are not content types of "
            f"contract/industry_ai.yaml (have {list(cfg.type_order)})"
        )
    return cfg


def _when(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def label_post(
    post: dict, cfg: iai_config.Config, priority: tuple[str, ...], makers: Makers
) -> dict:
    """The relevance of one post, as a dict stored beside it."""
    out = _ai_label(post, cfg, priority)
    if out["tier"] in ("1", "2", "3"):
        maker = maker_of(post, makers)
        if maker is not None:
            out = {**out, "ai_tier": out["tier"], "tier": "maker", "maker": maker}
    return out


def _ai_label(post: dict, cfg: iai_config.Config, priority: tuple[str, ...]) -> dict:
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


def label_all(
    posts: list[dict], cfg: iai_config.Config, priority: tuple[str, ...], makers: Makers
) -> dict:
    """Label every post in place; return the session's summary.

    The summary is counts with their denominators (rule 7): Tier 1 "of the
    organic posts", where organic = every post the feed did not mark as an ad
    and that has a tier. An unknown-ad post (promoted None) counts as organic,
    and the count of those is reported beside it so the reader can see it.
    """
    for p in posts:
        p["relevance"] = label_post(p, cfg, priority, makers)
    tiers = Counter(str(p["relevance"]["tier"]).lower() for p in posts)
    organic = sum(n for t, n in tiers.items() if t not in ("ad", "none"))
    return {
        "rules": f"industry_ai {cfg.pipeline_version}",
        "priority_types": list(priority),
        "posts": len(posts),
        "organic": organic,
        "organic_ad_unknown": sum(
            1 for p in posts if p.get("promoted") is None and p["relevance"]["tier"] is not None
        ),
        "tiers": {t: tiers.get(t, 0) for t in TIER_ORDER},
        "tier1_of_organic": f"{tiers.get('1', 0)} of {organic}",
        "maker_list": {
            "path": makers.list_path,
            "present": makers.list_present,
            "accounts": len(makers.accounts),
        },
        "maker_by": dict(
            Counter(p["relevance"]["maker"]["by"] for p in posts if p["relevance"].get("maker"))
        ),
        "domains": dict(
            Counter(d for p in posts for d in p["relevance"].get("domains", [])).most_common()
        ),
    }
