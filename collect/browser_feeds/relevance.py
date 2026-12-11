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

import dataclasses
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from collect.browser_feeds import model_names
from collect.industry_ai import config as iai_config
from collect.industry_ai import rules, score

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
    general_words: frozenset[str]


def read_maker_list(list_path: str) -> tuple[frozenset[str], bool]:
    """The listed accounts, folded, and whether the file exists at all."""
    p = Path(list_path) if list_path else None
    if p is None or not p.is_file():
        return frozenset(), False
    accounts = set()
    for line in p.read_text(encoding="utf-8-sig").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            accounts.add(fold_account(line))
    return frozenset(accounts), True


def makers_for(cfg, plat) -> Makers:
    """The platform's Makers from the browser-feeds config and its maker list."""
    accounts, present = read_maker_list(plat.maker_list)
    return Makers(
        accounts,
        plat.maker_list,
        present,
        cfg.maker_handle_min_chars,
        cfg.maker_handle_max_words,
        frozenset(w.lower() for w in cfg.maker_general_words),
    )


_URL_OR_MENTION = re.compile(r"https?://\S+|@\w+")
_WORD = re.compile(r"[A-Za-z0-9]+")


def maker_of(post: dict, makers: Makers, ai_terms: list[str]) -> dict | None:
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

    A name match that ALSO names another model, product or lab is NOT a maker
    post (anooj, 2026-12-09): a leaderboard posting other models' scores is
    reporting on them. "Another" = one of the post's AI terms that is not the
    author's own name and is not made only of `general_words` ("AI model",
    "coding agents"). Such a post gets `{"by": "name", "names_others": [...]}`
    with `exempt` True, so the page can show why it stayed. When the word list
    misses a concept, the post stays in its tier, which is the safe side. A
    LISTED account has no exemption: the person ruled the account.
    """
    author = post.get("author")
    if not author:
        return None
    acct = fold_account(author)
    if acct in makers.accounts:
        return {"by": "list"}
    key = _fold(author)
    if len(key) < makers.handle_min_chars:
        return None
    words = _WORD.findall(_URL_OR_MENTION.sub(" ", post.get("text") or ""))
    for n in range(1, makers.handle_max_words + 1):
        for i in range(len(words) - n + 1):
            if "".join(words[i : i + n]).lower() == key:
                hit = {"by": "name", "match": " ".join(words[i : i + n])}
                others = [t for t in ai_terms if _names_another(t, key, makers.general_words)]
                if others:
                    return {**hit, "exempt": True, "names_others": others}
                return hit
    return None


def _fold(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _names_another(term: str, own_key: str, general: frozenset[str]) -> bool:
    if own_key in _fold(term) or _fold(term) in own_key:
        return False  # the author's own name ("Higgsfield" from @higgsfield)
    words = [w for w in re.split(r"[^a-z0-9]+", term.lower()) if w]
    return bool(words) and not all(w in general for w in words)


def load_rules(priority_types: tuple[str, ...], model_names_file: str) -> iai_config.Config:
    """The Industry AI rules, with the registry's model names added to the AI
    terms as the lane adds them (model_names.py). `model_names_file` "" = none,
    on purpose; a set path that is missing is refused."""
    cfg = iai_config.load()
    unknown = [t for t in priority_types if t not in cfg.type_order]
    if unknown:
        raise RelevanceError(
            f"relevance.priority_types {unknown} are not content types of "
            f"contract/industry_ai.yaml (have {list(cfg.type_order)})"
        )
    try:
        names, _ = model_names.read(model_names_file)
    except model_names.ModelNamesError as e:
        raise RelevanceError(str(e)) from e
    return dataclasses.replace(cfg, extra_ai_terms=names)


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
        maker = maker_of(post, makers, out.get("ai_terms", []))
        if maker is not None and maker.get("exempt"):
            out = {**out, "maker_check": maker}  # named itself AND others: stays
        elif maker is not None:
            out = {**out, "ai_tier": out["tier"], "tier": "maker", "maker": maker}
    if out["tier"] not in ("ad", None):
        out["detail"] = detail_of(post, out.get("content_type"))
    return out


_FIGURE = re.compile(r"\d[\d,.]*%?")


def post_format(post: dict) -> str | None:
    """One word for what a reader meets first; None where media was not read."""
    m = post.get("media")
    if m is None:
        return None
    if m["videos"]:
        return "video"
    if m["photos"]:
        return "photo"
    if m["x_article"]:
        return "x_article"
    if m["card"]:
        return "link"
    return "text"


def detail_of(post: dict, content_type: str | None) -> dict:
    """What a person needs to judge "fresh and detailed" (the team's bar,
    2026-12-09), RECORDED, never used to tier (rule 8: unmeasured):

    words       of the text the feed showed; with `truncated` the post is
                longer than this - the feed cut it at "Show more"
    figures     numbers in the words (a measured claim has some)
    signals     the Industry AI lane's own order signals over the same words
                (use_case_story, reasoned_view, selling_pitch)
    format      video / photo / x_article / link / text
    """
    text = post.get("text") or ""
    return {
        "words": len(text.split()),
        "truncated": post.get("truncated"),
        "expanded": post.get("expanded"),
        "figures": len(_FIGURE.findall(_URL_OR_MENTION.sub(" ", text))),
        "signals": sorted(
            score.order_signals_of(text, platform=post["platform"], content_type=content_type)
        ),
        "format": post_format(post),
        "quoted": post.get("quoted"),
    }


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
    posts: list[dict],
    cfg: iai_config.Config,
    priority: tuple[str, ...],
    makers: Makers,
    seen_at: datetime | None,
) -> dict:
    """Label every post in place; return the session's summary.

    `seen_at` (the session's start) gives each post its `age_hours` when the
    feed showed it; None leaves age out rather than guessing it.

    The summary is counts with their denominators (rule 7): Tier 1 "of the
    organic posts", where organic = every post the feed did not mark as an ad
    and that has a tier. An unknown-ad post (promoted None) counts as organic,
    and the count of those is reported beside it so the reader can see it.
    """
    for p in posts:
        p["relevance"] = label_post(p, cfg, priority, makers)
        if seen_at is not None and p["relevance"].get("detail") is not None:
            made = _when(p.get("created_at"))
            p["relevance"]["detail"]["age_hours"] = (
                round((seen_at - made).total_seconds() / 3600, 1) if made else None
            )
    tiers = Counter(str(p["relevance"]["tier"]).lower() for p in posts)
    organic = sum(n for t, n in tiers.items() if t not in ("ad", "none"))
    org = [p for p in posts if p["relevance"].get("detail") is not None]
    return {
        "organic_formats": dict(
            Counter(str(p["relevance"]["detail"]["format"]) for p in org).most_common()
        ),
        "organic_cut_short": f"{sum(1 for p in org if p.get('truncated'))} of {len(org)}",
        "rules": f"industry_ai {cfg.pipeline_version}",
        "priority_types": list(priority),
        "posts": len(posts),
        "organic": organic,
        "organic_ad_unknown": sum(
            1 for p in posts if p.get("promoted") is None and p["relevance"]["tier"] is not None
        ),
        "tiers": {t: tiers.get(t, 0) for t in TIER_ORDER},
        "tier1_of_organic": f"{tiers.get('1', 0)} of {organic}",
        # Registry model names added to the AI terms (model_names.py); 0 = none used.
        "model_names": len(cfg.extra_ai_terms),
        "maker_list": {
            "path": makers.list_path,
            "present": makers.list_present,
            "accounts": len(makers.accounts),
        },
        "maker_by": dict(
            Counter(p["relevance"]["maker"]["by"] for p in posts if p["relevance"].get("maker"))
        ),
        "maker_exempt": sum(1 for p in posts if p["relevance"].get("maker_check")),
        "domains": dict(
            Counter(d for p in posts for d in p["relevance"].get("domains", [])).most_common()
        ),
    }
