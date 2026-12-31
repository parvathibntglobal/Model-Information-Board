"""News stories (the public News page, /ai-news): headlines grouped by event,
with who covered each one. 2026-11-29, anooj (feat/data-representation).

A GROUND NEWS-STYLE VIEW OF OUR OWN FEEDS. The News page (/news, judge/news.py)
lists every headline on its own. Here the same headlines are GROUPED: one story
per event, and under it every source that carried it. Beside each story:

  coverage    how many of our news sources carried it, by the kind of source
              (vendor, press, newsletter, release notes: `stories.coverage_kinds`
              over each source's `group` in contract/news_sources.yaml)
  engineers   board reports on the models the story names, working / problems /
              neutral, dated since the story broke - the board's own counts
              (judge/verdict.py COUNTED), every source (rule 7: `since` travels)
  community   AI Watch posts (`iai_item`, kept, WATCH_ARM) that discuss
              the same event, matched by code - shown only as the public pages
              may show them (contract/publication.yaml `assistants_page`)
  two sides   for a story naming a model: one report of it working and one of
              problems, the evidence feed's checked paraphrases with sources
  split       beside the stories: models engineers reported on from both sides
              in the window, with one report from each side (2026-11-29 redraft;
              the Blindspots tab was dropped - anooj: shown in too many places)

NOTHING HERE IS WRITTEN OR DECIDED BY A MODEL (rule 2). The grouping and the
community match are word overlap, measured before it shipped
(docs/measurements/news-story-grouping-2026-11-29.md, read by hand): about 19 of
22 multi-source groups were one event (573 headlines, 14 days to 2026-11-29),
and about 20 of the 21 posts in the shown ("strong") community tier were about
their story (20,713 kept posts, 7 days to 2026-11-29). Measured on those
populations only, so it ships as a weight, never a gate (rule 8): a story that
groups wrongly is still listed, visibly, with the words it grouped on; nothing
is hidden because the matcher said so.

COUNTS ONLY, NO PLATFORM SPLIT. The community figure counts every kept post the
match found, whatever its platform (`withheld_from_public.totals_include_withheld`),
and names no platform beside a number. The posts SHOWN under a story follow the
assistants page's per-source rule: a `held` source shows nothing, an
`embed_only` source (Reddit, X) only its official embed by id - no text, handle
or community - and any other source its title with credit and an https link.
A post filed under a domain in `community.exclude_domains` (people's own lives)
or carrying an `exclude_flags` flag is counted but never shown.

SILENCE IS SAID, NEVER SCORED (rule 4). "Names no model we track" is not
"0 engineer reports", and "no community post matched" is not "nobody cares":
each is its own state in the payload, and the page words them differently.
"""

from __future__ import annotations

import bisect
import re
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

from judge import news
from judge.industry_ai.view import WATCH_ARM

TOKEN = re.compile(r"[a-z0-9][a-z0-9.+\-]*[a-z0-9+]|[a-z0-9]")
_SIDES = ("positive", "negative", "neutral")


class StoriesRequestError(ValueError):
    """A request the page should not have sent (a window outside the contract's)."""


class StoryNotFound(LookupError):
    """No story in the window has this key."""


# ── the contract ─────────────────────────────────────────────────────────────

_INT_KEYS = ("default_days", "max_days", "group_window_hours", "min_shared",
             "rare_title_max", "max_models", "split_min_side", "split_max",
             "two_sides_max_pages", "brief_max_words",
             "blindspot_min_reports", "blindspot_max", "labs_only_max",
             "pair_title_max", "pair_min_words", "discussed_min")
_COMMUNITY_INT_KEYS = ("before_hours", "after_days", "post_rare_per_10k", "post_rare_min",
                       "very_rare_title_max", "very_rare_post_per_10k",
                       "max_shown", "max_posts_read")


def rules(contract: dict[str, Any] | None = None) -> dict[str, Any]:
    """contract/news_sources.yaml `stories`, validated. Every key required;
    nothing defaulted (rule 12)."""
    raw = (contract if contract is not None else news._contract()).get("stories")
    if not isinstance(raw, dict):
        raise ValueError("contract/news_sources.yaml: no `stories` block")
    for key in _INT_KEYS:
        if not isinstance(raw.get(key), int) or raw[key] <= 0:
            raise ValueError(f"contract/news_sources.yaml: stories.{key} must be a "
                             "positive integer")
    if raw["default_days"] > raw["max_days"]:
        raise ValueError("contract/news_sources.yaml: stories.default_days exceeds max_days")
    com = raw.get("community")
    if not isinstance(com, dict):
        raise ValueError("contract/news_sources.yaml: no `stories.community` block")
    for key in _COMMUNITY_INT_KEYS:
        if not isinstance(com.get(key), int) or com[key] <= 0:
            raise ValueError(f"contract/news_sources.yaml: stories.community.{key} must be a "
                             "positive integer")
    for key in ("exclude_domains", "exclude_flags"):
        if not isinstance(com.get(key), list):
            raise ValueError(f"contract/news_sources.yaml: stories.community.{key} must be a list")
    kinds = raw.get("coverage_kinds")
    if not isinstance(kinds, dict) or not kinds:
        raise ValueError("contract/news_sources.yaml: stories.coverage_kinds must map each "
                         "source group to a kind")
    labels = raw.get("kind_labels")
    if not isinstance(labels, dict) or set(kinds.values()) - set(labels):
        raise ValueError("contract/news_sources.yaml: stories.kind_labels must name every kind "
                         "in coverage_kinds")
    stop = raw.get("stop_words")
    if not isinstance(stop, list) or not stop:
        raise ValueError("contract/news_sources.yaml: stories.stop_words must be a list")
    return raw | {"stop_words": frozenset(str(w).lower() for w in stop)}


# ── words ────────────────────────────────────────────────────────────────────

def words(text: str) -> list[str]:
    """The text's words, lower case, in order. A typographic apostrophe and a
    non-breaking hyphen read as their plain forms, so "GPT‑6.2" (U+2011) and
    "GPT-6.2" are one word (rule 10: a separator is not part of an identifier)."""
    text = (text or "").lower().replace("’", "'").replace("‑", "-")
    return [w.strip(".-") for w in TOKEN.findall(text)]


def content_words(text: str, stop: frozenset[str]) -> set[str]:
    """Words worth grouping on: three letters or more, not a stop word, not a
    bare number."""
    return {w for w in words(text) if len(w) >= 3 and w not in stop and not w.isdigit()}


def pairs(order: list[str], stop: frozenset[str]) -> set[str]:
    """Adjacent pairs of non-stop words: "claude ship", "tidal ban"."""
    kept = [w for w in order if w not in stop and len(w) >= 2]
    return {f"{a} {b}" for a, b in zip(kept, kept[1:], strict=False)}


def runs(order: list[str], shared: set[str]) -> int:
    """How many separate runs the shared words form in this word order. A
    two-word name ("Sam Altman") is ONE run, so a name alone never groups two
    stories - measured: person names pulled unrelated interviews together."""
    n, prev = 0, False
    for w in order:
        hit = w in shared
        if hit and not prev:
            n += 1
        prev = hit
    return n


# ── grouping ─────────────────────────────────────────────────────────────────

def group(items: list[dict], *, df_titles: Counter, df_pairs: Counter,
          r: dict) -> list[list[dict]]:
    """Headlines, oldest first, into stories. Each item needs `at`, `source_key`,
    `title`, `models` (canonical ids). Returns lists whose [0] is the story's
    LEAD - its first headline.

    GREEDY AND LEAD-ANCHORED. A headline joins the story whose lead it matches
    best: at least `min_shared` matches, the lead no more than
    `group_window_hours` older. A match is a run of shared rare title words
    (rare = in at most `rare_title_max` stored headlines), plus one when the
    headline names exactly one tracked model (title or brief) and the lead
    names it too.
    OR A RARE PAIR (2026-12-31). Common words can still name one event side by
    side: "gemini" and "code" are each in over 100 stored headlines and "gemini
    code" in 4, so two headlines on the Gemini code theft shared no rare word
    but "stolen" and stayed apart. A headline also joins when it shares a pair
    of neighbouring words in at most `pair_title_max` stored headlines
    (`df_pairs`) AND at least `pair_min_words` content words in all. The second
    condition is what keeps a name from grouping on its own.
    docs/measurements/news-story-grouping-2026-12-31.md.
    Matching the LEAD, never any member, is what stops A~B~C chains through a
    common word (measured: "Black Friday" joined a streaming deal to an AI
    shopping story). Two headlines from one source still join one story - a
    publisher's follow-up is part of the event."""
    stop = r["stop_words"]
    window = timedelta(hours=r["group_window_hours"])
    for it in items:
        it["_order"] = words(it["title"])
        it["_content"] = content_words(it["title"], stop)
        it["_rare"] = {w for w in it["_content"] if df_titles[w] <= r["rare_title_max"]}
        it["_rare_pairs"] = {p for p in pairs(it["_order"], stop)
                             if df_pairs[p] <= r["pair_title_max"]}
    stories: list[list[dict]] = []
    for it in items:
        best, best_score = None, 0
        for s in stories:
            lead = s[0]
            if it["at"] - lead["at"] > window:
                continue
            shared = lead["_rare"] & it["_rare"]
            score = min(runs(lead["_order"], shared), runs(it["_order"], shared)) if shared else 0
            if len(it["models"]) == 1 and it["models"] & lead["models"]:
                score += 1
            if (score < r["min_shared"] and lead["_rare_pairs"] & it["_rare_pairs"]
                    and len(lead["_content"] & it["_content"]) >= r["pair_min_words"]):
                score = r["min_shared"]
            if score >= r["min_shared"] and score > best_score:
                best, best_score = s, score
        if best is None:
            stories.append([it])
        else:
            best.append(it)
    return stories


def signature(story: list[dict], stop: frozenset[str], df_titles: Counter,
              df_title_pairs: Counter, r: dict) -> tuple[set[str], set[str]]:
    """(words, pairs) that identify a story: in a multi-headline story, those
    at least two of its headlines share; in a single one, the lead's own. A
    pair counts only when it is rare across every stored headline too
    (`df_title_pairs`), so "sam altman", in dozens of headlines, is no
    signature while "tidal ban", in three, is."""
    if len(story) > 1:
        w = Counter(x for it in story for x in it["_rare"])
        p = Counter(x for it in story for x in pairs(it["_order"], stop))
        sig_w = {x for x, n in w.items() if n >= 2}
        sig_p = {x for x, n in p.items() if n >= 2}
    else:
        sig_w = set(story[0]["_rare"])
        sig_p = pairs(story[0]["_order"], stop)
    sig_p = {x for x in sig_p if df_title_pairs[x] <= len(story) + 2}
    return sig_w, sig_p


# ── the community match ──────────────────────────────────────────────────────

def match_posts(story: list[dict], posts: list[dict], *, sig_words: set[str],
                sig_pairs: set[str], df_titles: Counter, df_posts: Counter,
                df_post_pairs: Counter, n_posts: int, r: dict,
                names_model=None) -> tuple[list[dict], list[dict], list[dict]]:
    """(strong, loose, naming): posts from `before_hours` before the lead to
    `after_days` after it, in three tiers that say different things. Word
    tiers only for a story two or more headlines carried (see the code).

    STRONG - shown and counted: two of the story's rare word pairs, or one
    pair and another rare word beside it. A pair here is one at least two of
    the story's headlines share ("claude ship", "tidal ban").

    LOOSE - counted only, never shown: one pair alone, or a very rare word and
    another. About two in three were right when shown, which is not enough to
    put an embed under a story, and enough to say "N more posts share some of
    its words" (rule 8: a weight, said as what it is).

    NAMING ITS MODEL - counted only: the lead names exactly one tracked model
    and the post names it. People talking about the model that week, not
    necessarily the event, so it is never added to the other two.

    A word common in posts ("daily", "limits", "signal") never counts, however
    rare in headlines: measured, those matched noise."""
    c = r["community"]
    lead = story[0]
    lo = lead["at"] - timedelta(hours=c["before_hours"])
    hi = lead["at"] + timedelta(days=c["after_days"])
    in_window = [p for p in posts if p["at"] is not None and lo <= p["at"] <= hi]
    title_models = lead.get("title_models", set())
    one_model = title_models if len(title_models) == 1 else set()
    the_model = next(iter(one_model), None)

    def names_it(p: dict) -> bool:
        # `names_model` checks one model's names on demand (judge/app.py's
        # view); a caller without it (the tests) passes posts with `models`.
        if names_model is not None:
            return names_model(p, the_model)
        return the_model in p.get("models", set())

    strong: list[dict] = []
    loose: list[dict] = []
    naming: list[dict] = []
    if len(story) < 2:
        # ONE HEADLINE: no word match. Its signature is every rare word it
        # has, and measured, no rule found its posts without finding noise
        # (a quantum-computing headline matched posts about AI agents; a
        # release note matched job ads on its date). Only "naming its model".
        if one_model:
            naming = [p for p in in_window if names_it(p)]
        return strong, loose, naming
    # RARE IN POSTS, scaled to how many were read: `post_rare_per_10k` is the
    # 40 of 13,411 posts it was measured at.
    rare_max = max(c["post_rare_min"], -(-c["post_rare_per_10k"] * n_posts // 10000))
    very_max = max(1, -(-c["very_rare_post_per_10k"] * n_posts // 10000))
    sig_words = {w for w in sig_words if df_posts[w] <= rare_max}
    sig_pairs = {x for x in sig_pairs if df_post_pairs[x] <= rare_max}
    for p in in_window:
        shared = sig_words & p["_words"]
        shared_p = sig_pairs & p["_pairs"]
        pair_words = {w for x in shared_p for w in x.split()}
        very = {w for w in shared if df_titles[w] <= c["very_rare_title_max"]
                and df_posts[w] <= very_max and not _NOT_A_NAME.fullmatch(w)}
        if len(shared_p) >= 2 or (shared_p and shared - pair_words):
            strong.append(p)
        elif (shared_p or (very and len(shared) >= 2)
              or (very and len(sig_words) == 1)):
            loose.append(p)
        elif one_model and names_it(p):
            naming.append(p)
    return strong, loose, naming


#: Words that are rare and name nothing: a date, an amount, a build number.
#: Measured: "2026-11-23" matched job ads to a llama.cpp release note, and
#: "$20m" a funding round to unrelated funding posts.
_NOT_A_NAME = re.compile(r"\d[\d\-/]*|\$?\d+(\.\d+)?[kmb]?|b\d{3,}|v?\d+(\.\d+)+")


#: A Reddit post's own address, the form Reddit's embed script draws: the
#: community is part of the path. A pointer is stored by id only (`pointer`
#: below; #705 point 1 for the Industry stories), so the address is added when a
#: page is SERVED, never stored - `reddit_address` from a post at hand,
#: `with_reddit_addresses` by lookup. An embed built from the short address
#: (`/comments/<id>/`) drew a blank box on the News page (anooj, 2026-12-08).
_REDDIT_POST = re.compile(r"^https://www\.reddit\.com/r/\w+/comments/([a-z0-9]+)/[\w%./-]*$", re.I)


def reddit_address(url: str | None, post_id: str) -> str | None:
    """`url` when it is the full address of exactly this Reddit post, else None."""
    m = _REDDIT_POST.match(url or "")
    return url if m and m.group(1).lower() == post_id.lower() else None


def with_reddit_addresses(conn, pointers: list[dict]) -> None:
    """Add `url`, the post's full address, to each Reddit embed pointer that
    lacks one, IN PLACE, from the AI Watch post it came from, else from the
    harvested document (an evidence-feed post). A post the database no longer
    holds keeps its id only, and the page falls back to the short address.
    Read-only; at most two lookups."""
    # One post is often cited more than once - in a report's body and again in
    # its sources, or by two reports - so every pointer to it is kept. Keyed by
    # id alone, only the last one got its address (19 of the 21 short addresses
    # in the 30 published reports, 2026-12-08).
    want: dict[str, list[dict]] = {}
    for p in pointers:
        if (p and p.get("kind") == "embed" and p.get("platform") == "reddit"
                and p.get("post_id") and not p.get("url")):
            want.setdefault(p["post_id"].lower(), []).append(p)
    if not want or not conn.execute("SELECT to_regclass('iai_item') IS NOT NULL").fetchone()[0]:
        return
    rows = conn.execute(
        "SELECT external_id, url FROM iai_item WHERE platform = 'reddit' AND external_id = ANY(%s)",
        ([f"t3_{p['post_id']}" for ps in want.values() for p in ps],),
    ).fetchall()
    _add_addresses(want, rows)
    # A post a report cites from the evidence feed is a harvested `document`,
    # not an Industry AI post (2 of 66 embeds in the 30 published reports,
    # 2026-12-08). Asked only for the posts still without an address.
    left = [p["post_id"] for ps in want.values() for p in ps if not p.get("url")]
    if left and conn.execute("SELECT to_regclass('document') IS NOT NULL").fetchone()[0]:
        _add_addresses(want, conn.execute(
            "SELECT external_id, url FROM document WHERE external_id = ANY(%s)",
            ([f"t3_{i}" for i in left],),
        ).fetchall())


def _add_addresses(want: dict[str, list[dict]], rows) -> None:
    for ext, url in rows:
        for p in want.get(ext[3:].lower(), []):
            if not p.get("url"):
                got = reddit_address(url, p["post_id"])
                if got:
                    p["url"] = got


def pointer(p: dict, terms: dict, *, may_show) -> dict | None:
    """How one community post may appear on this PUBLIC page, or None when it
    may not appear at all (it is still counted). Built from ids and the
    post's own title only - never its body, author or community.

        held / withheld publicly     None
        embed_only (reddit, x)       {"kind": "embed", ...ids}, a post only:
                                     a Reddit comment has no post id to embed
        any other source             {"kind": "link", title, url, platform}
    """
    platform = p["platform"]
    if platform in terms["held"]:
        return None
    if platform in terms["embed_only"]:
        ext = str(p["external_id"] or "")
        if platform == "reddit" and re.fullmatch(r"t3_[a-z0-9]+", ext, re.I):
            return {"kind": "embed", "platform": "reddit", "post_id": ext[3:]}
        if platform == "x" and ext.isdigit():
            return {"kind": "embed", "platform": "x", "status_id": ext}
        return None
    if not may_show(platform):
        return None
    url = p["url"] or ""
    title = (p["title"] or "").strip()
    if not url.startswith("https://") or not title:
        return None
    return {"kind": "link", "platform": PLATFORM_CREDIT.get(platform, platform),
            "title": title, "url": url}


#: The credit a linked post carries (the assistants page's "platform credit").
PLATFORM_CREDIT = {"hackernews": "Hacker News", "github": "GitHub", "devto": "DEV Community",
                   "feeds": "Blog", "bluesky": "Bluesky", "instagram": "Instagram"}


# ── the database ─────────────────────────────────────────────────────────────

_HEADLINES_SQL = """
SELECT id, source_key, title, url, coalesce(published_at, first_seen_at), published_at IS NULL,
       summary, slug, author, categories, image_url
FROM news_item
WHERE coalesce(published_at, first_seen_at) >= %s
ORDER BY coalesce(published_at, first_seen_at), id
"""

# AI WATCH POSTS ONLY (iai-20, Parvathi 2026-12-15): the old keyword search's posts
# are an archive no reader shows (judge/industry_ai/view.py WATCH_ARM;
# tests/test_ai_watch_population.py names every reader of iai_item). NOT A POST KEPT
# ONLY ON THE `no_ai_term` FLAG (iai-21; #766 review, points 2 and 5): it names no AI
# term, and until iai-21 it was dropped, so it is left out of the population here -
# neither shown nor counted in a story's figure, nor given to the writer.
_POSTS_SQL = f"""
SELECT id, platform, external_id, url, title, body, created_at, domains, flags
FROM iai_item
WHERE verdict = 'kept' AND text_cleared_at IS NULL AND created_at >= %s AND created_at <= %s
  AND {WATCH_ARM}
  AND NOT coalesce('no_ai_term' = ANY(flags), false)
ORDER BY created_at
LIMIT %s
"""

_SINCE_SQL = """
SELECT mv.canonical_id, be.polarity, count(DISTINCT d.id)
FROM board_entry be JOIN document d ON d.id = be.document_id
JOIN model_version mv ON mv.id = be.model_version_id
WHERE mv.canonical_id = ANY(%s) AND {counted} AND d.created_at >= %s {clause}
GROUP BY 1, 2
"""

_WINDOW_SQL = """
SELECT mv.canonical_id, be.polarity, count(DISTINCT d.id)
FROM board_entry be JOIN document d ON d.id = be.document_id
JOIN model_version mv ON mv.id = be.model_version_id
WHERE {counted} AND d.created_at >= %s {clause}
GROUP BY 1, 2
"""


def _sides(by: dict[str, int]) -> dict[str, int]:
    return {k: by.get(k, 0) for k in _SIDES}


def _reports_since(conn, ids: list[str], since: datetime) -> dict[str, dict[str, int]]:
    """{canonical id: {positive, negative, neutral}}: distinct posts dated since
    `since`, counted as the board counts (judge/verdict.py COUNTED), every
    source (publication.sql_counted_document)."""
    from judge import publication
    from judge.verdict import COUNTED, counted_sections

    if not ids:
        return {}
    clause, params = publication.sql_counted_document("be.document_id")
    out: dict[str, dict[str, int]] = {}
    sql = _SINCE_SQL.format(counted=COUNTED, clause=clause)
    for cid, pol, n in conn.execute(sql, (ids, counted_sections(), since, *params)).fetchall():
        out.setdefault(cid, {})[pol] = n
    return {cid: _sides(v) for cid, v in out.items()}


def _reports_in_window(conn, since: datetime) -> dict[str, dict[str, int]]:
    from judge import publication
    from judge.verdict import COUNTED, counted_sections

    clause, params = publication.sql_counted_document("be.document_id")
    out: dict[str, dict[str, int]] = {}
    sql = _WINDOW_SQL.format(counted=COUNTED, clause=clause)
    for cid, pol, n in conn.execute(sql, (counted_sections(), since, *params)).fetchall():
        out.setdefault(cid, {})[pol] = n
    return {cid: _sides(v) for cid, v in out.items()}


def _iso(t: datetime | None) -> str | None:
    return t.isoformat() if t else None


def headline_models(title: str, summary: str | None, names: dict[str, str],
                    pattern, max_models: int) -> tuple[list[str], list[str], list[str]]:
    """The models one headline names, three ways, each in order of first
    mention: in its title (capped at `max_models`), in its title and brief
    (capped: what a story shows and groups on), and in its title and brief
    UNCAPPED (#709 review: Blindspots reads "named by no headline" off this,
    so a roundup naming eight models counts all eight). len(names) as the
    limit is "no limit": a text can name no more models than there are."""
    text = f"{title}. {summary or ''}"
    named = news.mentioned_models(text, names, len(names), pattern)
    return (news.mentioned_models(title, names, max_models, pattern, trace=False),
            named[:max_models], named)


def named_anywhere(items: list[dict[str, Any]]) -> set[str]:
    """Every model any headline or its brief names, from each headline's
    UNCAPPED match (`named_models`), never the `max_models` a headline or a
    story shows (#709 review: a cap here put real mentions on the Blindspots
    list as "named by no headline")."""
    return {m for it in items for m in it["named_models"]}


def blindspots(window_reports: dict[str, dict[str, int]], named: set[str],
               readable: set[str], stories: list[dict[str, Any]],
               r: dict[str, Any]) -> dict[str, Any]:
    """WHAT ONE SIDE CARRIES AND THE OTHER DOES NOT (2026-12-02, anooj: the
    News page's sub-divisions, on the reference layout's idea). Two lists,
    both counts:

      engineers   models with at least `blindspot_min_reports` engineer reports
                  in the window that NO headline in the window names - most
                  reported first, an order by a count the page shows (rule 3).
                  "Named" is the headline name matcher's (news.mentioned_models),
                  so the page says "no headline names it", never "the press
                  ignored it": a story about "Claude" names no Claude model.
      labs_only   stories a lab or vendor posted that no news site and no writer
                  carried (its own release notes may sit beside it), newest
                  first. Release notes ALONE are not listed: a build number
                  nobody re-reported is not a blindspot.

    `readable` is every model the matcher holds at least one name for. A model
    it holds none for (its names carry no version number, e.g. Claude Code)
    can never be "named", so it is HELD OUT of the engineer list and listed
    apart as `unreadable`, never shown as a blindspot (#709 review: Claude Code
    was on the list while five headlines or briefs named it).

    Measured before it shipped (7 days to 2026-12-02, shared data): 14 of the 21
    models with 20+ reports were named by no headline; 31 of 232 stories were
    labs-only (43 counting release notes alone, which read as noise: llama.cpp
    build numbers). Hand-checked for the #709 review the same day: of the 14,
    1 was unreadable (Claude Code), 2 were named only in a shortened form
    (Gemini 4 "Carbon, Hydrogen" in a list), 5 had only another version named
    and 6 had no headline at all; of the 31, 3 had a news-site headline about
    the same event that did not group. Each list says its denominator (rule 7)."""
    totals = {cid: sum(s.get(k, 0) for k in _SIDES) for cid, s in window_reports.items()}
    hot = [cid for cid, n in totals.items() if n >= r["blindspot_min_reports"]]
    unreadable = sorted((cid for cid in hot if cid not in readable),
                        key=lambda c: (-totals[c], c))
    quiet = sorted((cid for cid in hot if cid in readable and cid not in named),
                   key=lambda c: (-totals[c], c))
    labs = [st for st in stories
            if "vendor" in st["coverage"] and set(st["coverage"]) <= {"vendor", "release"}]
    labs.sort(key=lambda st: st["first_at"] or "", reverse=True)
    return {
        "min_reports": r["blindspot_min_reports"],
        "models_reported": len(totals),
        "models_over_min": len(hot),
        "unreadable": [{"id": cid} for cid in unreadable],
        "engineers_total": len(quiet),
        "engineers": [{"id": cid, "reports": window_reports[cid]}
                      for cid in quiet[: r["blindspot_max"]]],
        "labs_only_total": len(labs),
        "stories_total": len(stories),
        "labs_only": [{"key": st["key"], "title": st["title"], "lead_source": st["lead_source"],
                       "lead_url": st["lead_url"], "first_at": st["first_at"],
                       "sources": st["sources"], "coverage": st["coverage"]}
                      for st in labs[: r["labs_only_max"]]],
    }


_SENTENCE = re.compile(r"(?<=[.!?])[\"'’”)]?\s+(?=[A-Z0-9\"'‘“(])")


def brief(story: list[dict], *, max_words: int, stop: frozenset[str],
          anchor: set[str] | None = None) -> list[dict]:
    """The story told from its sources, BY CODE (2026-11-30; anooj asked for a
    paragraph, not one or two sentences). Each headline's own brief - the
    source's words, already cut to whole sentences by collect/news/harvest.py -
    is split into sentences, lead first; a sentence that mostly repeats one
    already kept (half or more of its content words) is dropped; the rest are
    kept in order until `max_words`, and each run of sentences is credited to
    its source: [{"source", "url", "text"}].

    ON THE STORY'S SUBJECT. After the lead's first sentence, a sentence is kept
    only when it shares a word with `anchor` (the story's rare title words):
    measured 2026-11-30, a feed brief carried a sentence about another event
    (an FCC ruling in a story about state attorneys general), and a paragraph
    built from several sources puts such a sentence in plain sight.

    NOTHING IS REWORDED. Every sentence is a source's own, shown with its credit
    and link, and no source shows more here than its brief on /news/<id>. A
    model writing the paragraph is the editor agent's proposal
    (docs/proposals/news-editor-agent.md), not this."""
    kept: list[set[str]] = []
    out: list[dict] = []
    words_used = 0
    for it in story:
        text = (it.get("summary") or "").strip()
        if not text:
            continue
        for sentence in _SENTENCE.split(text):
            sentence = sentence.strip()
            cw = content_words(sentence, stop)
            if not sentence or not cw:
                continue
            if any(len(cw & k) >= 0.5 * len(cw) for k in kept):
                continue
            if kept and anchor is not None and not (cw & anchor):
                continue
            n = len(sentence.split())
            if words_used and words_used + n > max_words:
                return out
            kept.append(cw)
            words_used += n
            if out and out[-1]["url"] == it["url"]:
                out[-1]["text"] += " " + sentence
            else:
                out.append({"source": it["source_label"], "url": it["url"], "text": sentence})
    return out


def _side(conn, cid: str, polarity: str, cfg: dict, max_pages: int) -> dict | None:
    """The newest report on `cid` of one side that the evidence feed can show
    whole: a current paraphrase (written and checked by judge/feed/) and a
    source the public page may show - an embed by id or an https link. None
    when there is none in the first `max_pages` pages: one side missing is
    said on the page, never filled (rule 6)."""
    from judge.feed import items as feed_items

    for page in range(1, max_pages + 1):
        try:
            got = feed_items.feed(conn, cid, polarity=polarity, page=page,
                                  per_page=cfg["page"]["per_page"],
                                  prompt_version=cfg["paraphrase"]["prompt_version"])
        except (feed_items.UnknownModel, feed_items.NotSeated, ValueError):
            return None
        for it in got["items"]:
            if it["paraphrase"] and it["source"].get("kind") in ("embed", "link"):
                return {"paraphrase": it["paraphrase"], "posted_at": it["posted_at"],
                        "source": it["source"], "id": it["id"]}
        if page >= got["page"]["pages"]:
            return None
    return None


def two_sides(conn, cid: str, max_pages: int) -> dict | None:
    """One report of it working and one of problems, for the same model, from
    the evidence feed: our checked paraphrase of each, with its source. The
    extractor's polarity, never the paraphraser's (the feed's own rule). None
    unless BOTH sides exist - a "debate" with one side is not one."""
    from judge.config import evidence_feed_settings

    cfg = evidence_feed_settings()
    pro = _side(conn, cid, "positive", cfg, max_pages)
    con = _side(conn, cid, "negative", cfg, max_pages) if pro else None
    return {"working": pro, "problems": con} if pro and con else None


# ── the view ─────────────────────────────────────────────────────────────────

def stories_view(conn, *, days: int | None = None, now: datetime | None = None,
                 keep_candidates: bool = False) -> dict[str, Any]:
    """Every story in the window, most widely covered first, with split
    opinions beside them.

    `keep_candidates` (the editor's export only, judge/news_edition.py; NEVER a
    public read) keeps, per story, every post the match considered - strong,
    loose and naming - with its text, so the editor can attach or detach
    posts by id. Post text is restricted data: the export writes it to a local
    file and nowhere else."""
    from judge import publication

    contract = news._contract()
    r = rules(contract)
    c = r["community"]
    days = r["default_days"] if days is None else days
    if not 1 <= days <= r["max_days"]:
        raise StoriesRequestError(f"days must be between 1 and {r['max_days']}")
    now = now or datetime.now(UTC)
    since = now - timedelta(days=days)
    stop = r["stop_words"]

    sources = {s["key"]: s for s in contract.get("sources") or []}
    kinds = r["coverage_kinds"]

    all_titles = [t for (t,) in conn.execute("SELECT title FROM news_item").fetchall()]
    df_titles = Counter(w for t in all_titles for w in content_words(t, stop))
    df_title_pairs = Counter(p for t in all_titles for p in pairs(words(t), stop))

    names, labels = news.model_names(conn, min_chars=contract["story"]["min_name_chars"])
    pattern = news.name_pattern(names)
    # A source's one-picture-for-everything is not a story's picture
    # (judge/news.py `_generic_pictures`): withheld, as the News list does.
    generic = news._generic_pictures(conn, contract)

    items = []
    for row in conn.execute(_HEADLINES_SQL, (since,)).fetchall():
        title_models, all_models, named_models = headline_models(
            row[2], row[6], names, pattern, r["max_models"])
        src = sources.get(row[1], {})
        items.append({
            "id": row[0], "source_key": row[1], "title": row[2], "url": row[3],
            "at": row[4], "undated": row[5], "slug": row[7], "summary": row[6],
            "image_url": None if (row[1], row[10]) in generic else row[10],
            "sponsored": news.sponsored_labels(contract, row[8], row[9]),
            "source_label": src.get("label", row[1]),
            "kind": kinds.get(src.get("group")),
            # Grouping reads the title AND the brief (as measured); the
            # community's "naming its model" reads the lead's TITLE only.
            "models": set(all_models), "title_models": set(title_models),
            "all_models": all_models, "named_models": named_models,
        })
    news.log_refused(names, "story grouping")
    # An undated headline is placed by when we first saw it and grouped on
    # that - it says so on the page (rule 6), it is never treated as fresh.
    stories = group(items, df_titles=df_titles, df_pairs=df_title_pairs, r=r)
    # EACH STORY'S SIGNATURE, BEFORE ANY POST IS READ (2026-12-08). A signature is
    # worked out from headlines alone, and a post is only ever compared with
    # signatures: `match_posts` reads a post's words and pairs through
    # `sig_words & p["_words"]` and `sig_pairs & p["_pairs"]`, and the post counts
    # `df_posts` / `df_post_pairs` only for words and pairs in a signature. So a
    # post keeps just the words and pairs some signature holds, and every count and
    # match is the same as keeping all of them. What it saves: measured 2026-12-08
    # with tracemalloc on the 7-day view (17,212 posts, shared database), every
    # post's pairs held 1,546,620 strings (1,115,101 distinct) and its words
    # 1,606,037 - about 380 MB of a 615 MB peak, with the counters over them; the
    # 30-day view peaked at 1,042 MB. That peak is what the web app's memory kept.
    sigs = [signature(s, stop, df_titles, df_title_pairs, r) for s in stories]
    wanted_words = set().union(*(w for w, _ in sigs))
    wanted_pairs = set().union(*(p for _, p in sigs))

    # Community posts: kept, text still held, from the window's start (less the
    # lead allowance) to now. Read once; matched per story.
    terms = publication.assistants_page_terms()
    brands = getattr(names, "brands", None)
    posts_from = since - timedelta(hours=c["before_hours"])
    posts = []
    for row in conn.execute(_POSTS_SQL, (posts_from, now, c["max_posts_read"])).fetchall():
        text = f"{row[4]} {row[5]}"
        order = words(text)
        posts.append({
            "id": row[0], "platform": row[1], "external_id": row[2], "url": row[3],
            "title": row[4], "at": row[6], "domains": list(row[7] or []),
            "flags": list(row[8] or []),
            # Only what a signature can use (see `sigs` above).
            "_words": wanted_words.intersection(order),
            "_pairs": pairs(order, stop) & wanted_pairs,
            # NOT SCANNED FOR EVERY MODEL NAME HERE (2026-11-30): running the
            # whole name pattern over every post made a cold 30-day view take
            # ~150 s. A post is checked for ONE model, when a story needs it
            # (`names_model` below).
            "_lower": (low := text[:4000].lower()),
            # Where a maker's word had a capital, for `names_model`'s guard:
            # the lower-cased text cannot say (#783).
            "_capitals": news.brand_capitals(text[:4000], low, brands) if brands else None,
            **({"_text": text[:1500]} if keep_candidates else {}),
        })
    by_model: dict[str, list[str]] = {}
    for name, cid in names.items():
        by_model.setdefault(cid, []).append(name)
    model_patterns: dict[str, re.Pattern | None] = {}
    refused_seen: set[tuple[Any, str]] = set()
    post_refused: Counter = Counter()

    def names_model(p: dict, cid: str) -> bool:
        """Does this post name model `cid`, by the same whole-name rule as
        judge/news.py `mentioned_models`? A cheap substring test first; the
        whole-name pattern for that one model only when it passes."""
        if cid not in model_patterns:
            own = by_model.get(cid, [])
            model_patterns[cid] = news.name_pattern({n: cid for n in own}) if own else None
        pat = model_patterns[cid]
        if pat is None or not any(n in p["_lower"] for n in by_model[cid]):
            return False
        # The other-maker guard, as `mentioned_models` applies it (#783). A
        # refusal is counted once per post and model, however many stories ask.
        named, refused = news.named_in_lowered(p["_lower"], pat, cid, brands, p["_capitals"])
        if refused and (p["id"], cid) not in refused_seen:
            refused_seen.add((p["id"], cid))
            post_refused.update(refused)
        return named

    df_posts = Counter(w for p in posts for w in p["_words"])
    df_post_pairs = Counter(x for p in posts for x in p["_pairs"])
    posts_capped = len(posts) >= c["max_posts_read"]
    post_times = [p["at"] for p in posts]  # ordered by the query

    def near(lead_at: datetime) -> list[dict]:
        """The posts that can match a story led at `lead_at`: one slice of the
        time-ordered list, not a pass over every post per story."""
        lo = bisect.bisect_left(post_times, lead_at - timedelta(hours=c["before_hours"]))
        hi = bisect.bisect_right(post_times, lead_at + timedelta(days=c["after_days"]))
        return posts[lo:hi]

    named = sorted({m for it in items for m in it["all_models"]})
    in_catalog = {cid for (cid,) in conn.execute(
        "SELECT canonical_id FROM model_catalog WHERE canonical_id = ANY(%s)",
        (named,)).fetchall()} if named else set()

    out_stories = []
    for s, (sig_w, sig_p) in zip(stories, sigs, strict=True):
        lead = s[0]
        models = list(dict.fromkeys(m for it in s for m in it["all_models"]))[: r["max_models"]]
        broke = lead["at"] - timedelta(hours=c["before_hours"])
        reports = _reports_since(conn, models, broke)
        eng_total = {k: sum(reports.get(m, {}).get(k, 0) for m in models) for k in _SIDES}
        about, loose, naming = match_posts(s, near(lead["at"]), sig_words=sig_w, sig_pairs=sig_p,
                                    df_titles=df_titles, df_posts=df_posts,
                                    df_post_pairs=df_post_pairs, n_posts=len(posts), r=r,
                                    names_model=names_model)
        shown, hidden = [], 0
        for p in about:
            if (set(p["domains"]) & set(c["exclude_domains"])
                    or set(p["flags"]) & set(c["exclude_flags"])):
                hidden += 1
                continue
            ptr = pointer(p, terms, may_show=lambda src: not publication.withheld_publicly(src))
            if ptr is None:
                hidden += 1
            elif len(shown) < c["max_shown"]:
                ptr = ptr | {"at": _iso(p["at"])}
                # Served pages only: the exports (keep_candidates) stay id-only.
                if (not keep_candidates and ptr.get("platform") == "reddit"
                        and (u := reddit_address(p.get("url"), ptr["post_id"]))):
                    ptr["url"] = u
                shown.append(ptr)
        by_source: dict[str, dict] = {}
        for it in s:
            by_source.setdefault(it["source_key"], it)
        coverage = Counter(it["kind"] or "other" for it in by_source.values())
        story = {
            "key": lead["slug"] or lead["id"],
            "title": lead["title"],
            # The lead's own brief: the source's words, cut to whole sentences by
            # collect/news/harvest.py - never ours (judge/news.py's rule).
            "excerpt": lead["summary"],
            "lead_url": lead["url"],
            "lead_source": lead["source_label"],
            # The paragraph the page shows: every source's own brief, repeats
            # dropped, each part credited (`brief`).
            "brief": brief(s, max_words=r["brief_max_words"], stop=stop,
                           anchor=set().union(*(it["_rare"] for it in s))),
            # The first picture any of its headlines carries, lead first.
            "image": next(({"url": it["image_url"], "source": it["source_label"]}
                           for it in s if it["image_url"]), None),
            "first_at": _iso(lead["at"]),
            "last_at": _iso(max(it["at"] for it in s)),
            "lead_undated": lead["undated"],
            "headlines": [{
                "id": it["id"], "slug": it["slug"], "title": it["title"], "url": it["url"],
                "source_key": it["source_key"], "source_label": it["source_label"],
                "kind": it["kind"], "at": _iso(it["at"]), "undated": it["undated"],
                "sponsored": it["sponsored"], "summary": it["summary"],
                "image_url": it["image_url"],
            } for it in s],
            "sources": len(by_source),
            "coverage": dict(coverage),
            # The words the headlines were grouped on, so a wrong group is
            # visibly wrong (rule 8: a weight the reader can check).
            "grouped_on": sorted(sig_w | sig_p)[:8] if len(s) > 1 else [],
            "models": [{"id": m, "name": labels.get(m, m), "has_page": m in in_catalog,
                        "reports": reports.get(m, _sides({}))} for m in models],
            "engineers": ({"state": "no_tracked_model"} if not models else
                          {"state": "counted", "since": _iso(broke), **eng_total}),
            "community": {
                "about": len(about),
                "loose": len(loose),
                "naming_model": len(naming),
                "naming_model_id": (next(iter(lead["title_models"]))
                                    if len(lead["title_models"]) == 1 else None),
                "shown_count": len(shown),
                "not_shown": len(about) - len(shown),
                "from": _iso(lead["at"] - timedelta(hours=c["before_hours"])),
                "to": _iso(min(now, lead["at"] + timedelta(days=c["after_days"]))),
                "shown": shown,
            },
            # Filled below for the stories the page leads with (it costs a feed
            # read per model).
            "two_sides": None,
        }
        if keep_candidates:
            def brief_post(p, tier):
                return {"id": p["id"], "platform": p["platform"], "tier": tier,
                        "at": _iso(p["at"]), "text": p.get("_text", ""),
                        "domains": p["domains"], "flags": p["flags"],
                        "public": pointer(p, terms, may_show=lambda src: (
                            not publication.withheld_publicly(src)))}
            story["_candidates"] = ([brief_post(p, "strong") for p in about]
                                    + [brief_post(p, "loose") for p in loose]
                                    + [brief_post(p, "naming") for p in naming][:30])
            story["_headline_text"] = [{"id": it["id"], "source": it["source_label"],
                                        "title": it["title"], "summary": it["summary"]} for it in s]
        out_stories.append(story)

    # Most widely covered first, then newest (rule 3: an order by a count the
    # page shows, said in words on the page). Two stable sorts: newest, then
    # by sources.
    out_stories.sort(key=lambda st: st["first_at"] or "", reverse=True)
    out_stories.sort(key=lambda st: st["sources"], reverse=True)

    # TWO SIDES under a story: for the multi-source stories naming a model, one
    # report of it working and one of problems for the first model that has
    # both (the evidence feed's checked paraphrases).
    for st in out_stories:
        if st["sources"] < 2:
            continue
        for m in st["models"]:
            sides = two_sides(conn, m["id"], r["two_sides_max_pages"])
            if sides:
                st["two_sides"] = {"model": m["id"], "name": m["name"], **sides}
                break

    # SPLIT OPINIONS: models engineers reported on from both sides this window
    # - at least `split_min_side` reports each way - with one report from each
    # side. Ordered by how many reports took a side, said on the page (rule 3).
    window_reports = _reports_in_window(conn, since)
    split = []
    candidates = sorted(
        ((cid, s) for cid, s in window_reports.items()
         if s["positive"] >= r["split_min_side"] and s["negative"] >= r["split_min_side"]),
        key=lambda x: (-(x[1]["positive"] + x[1]["negative"]), x[0]))
    for cid, sides in candidates:
        if len(split) >= r["split_max"]:
            break
        pair = two_sides(conn, cid, r["two_sides_max_pages"])
        if pair:
            split.append({"id": cid, "name": labels.get(cid, cid), "reports": sides, **pair})
    split_ids = [m["id"] for m in split]
    split_pages = {cid for (cid,) in conn.execute(
        "SELECT canonical_id FROM model_catalog WHERE canonical_id = ANY(%s)",
        (split_ids,)).fetchall()} if split_ids else set()
    for m in split:
        m["has_page"] = m["id"] in split_pages

    # BLINDSPOTS (2026-12-02): engineers' side against the headlines' side,
    # and stories only the labs carried. "Named" is every model any headline
    # or brief in the window names, with no per-headline or per-story cap.
    spots = blindspots(window_reports, named_anywhere(items), set(names.values()),
                       out_stories, r)
    for m in spots["unreadable"]:
        m["name"] = labels.get(m["id"], m["id"])
    spot_ids = [m["id"] for m in spots["engineers"]]
    spot_pages = {cid for (cid,) in conn.execute(
        "SELECT canonical_id FROM model_catalog WHERE canonical_id = ANY(%s)",
        (spot_ids,)).fetchall()} if spot_ids else set()
    for m in spots["engineers"]:
        m["name"] = labels.get(m["id"], m["id"])
        m["has_page"] = m["id"] in spot_pages

    news.log_refused_pairs(post_refused, "posts attached to stories")
    return {
        "generated_at": now.isoformat(),
        # WHEN THE NEWS LAST CHANGED, not when this answer was built (2026-12-07):
        # the newest headline in the window, by its published time or, undated,
        # when we first saw it. `generated_at` is when the answer was worked out
        # and is kept for up to an hour (judge/industry_ai/cache.py), so it is not
        # a date to show as "Updated". None when the window holds no headline.
        # Read by web/src/routes/NewsHub.jsx (the masthead).
        "latest_at": _iso(max((it["at"] for it in items if it["at"]), default=None)),
        "days": days,
        "max_days": r["max_days"],
        "since": since.isoformat(),
        "kinds": r["kind_labels"],
        # Below this many stories with two or more sources, Most discussed is
        # filled with one-source stories in a group of their own. Read by
        # web/src/news/edition.js `oneSourceFill`, after the edition's merges.
        "discussed_min": r["discussed_min"],
        "stories": out_stories,
        "split": split,
        "split_min_side": r["split_min_side"],
        "split_candidates": len(candidates),
        "blindspots": spots,
        # Rule 7: what every count on the page is counted over.
        "population": {
            "headlines": len(items),
            "stories": len(out_stories),
            "multi_source_stories": sum(1 for st in out_stories if st["sources"] > 1),
            "sources_listed": len(sources),
            "sources_in_window": len({it["source_key"] for it in items}),
            "community_posts_read": len(posts),
            "community_capped_at": c["max_posts_read"] if posts_capped else None,
        },
    }


def full_view(conn, *, now: datetime | None = None) -> dict[str, Any]:
    """Every story in the widest window the contract allows, WITH the posts a
    story page shows. Built once and kept (judge/app.py), so a story link keeps
    working for `max_days` and opening one never regroups the headlines."""
    return stories_view(conn, days=rules()["max_days"], now=now)


def find_story(view: dict[str, Any], key: str) -> dict[str, Any]:
    """One story of `full_view`, by its key or any of its headlines' id or slug
    (a story's key is its first headline's slug, so a link to a headline that
    later joined a story still opens it)."""
    for st in view["stories"]:
        if st["key"] == key or any(h["id"] == key or h["slug"] == key for h in st["headlines"]):
            return {"story": st, "kinds": view["kinds"], "generated_at": view["generated_at"],
                    "days": view["days"]}
    raise StoryNotFound(key)
