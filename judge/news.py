"""The News page (/news, signed in): the headlines collect/news/harvest.py stored.

2026-10-28. Each story carries its code-written summary and the feed's own
picture when there is one; the page draws a card for the rest.

Read-only. Every source in contract/news_sources.yaml is listed with what its
last read did - ok, refused by robots.txt, or failed - so a quiet source and a
broken one never look the same (rule 4). Items come newest first by the
source's own date; an item without one is placed by when we first saw it, and
says so (rule 6).

AN UNDATED ITEM NEVER SORTS AS FRESH. Ordering by "first seen" would put every
undated item at the top on the day a source is first read - Google
Developers' 20 posts, which carry no date at all, led the list on 2026-10-28
and may be months old. So dated items come first, newest first, and undated
ones follow, each saying when we first saw it (rule 12: a stand-in date that
looks right is the wrong kind of fallback).

NOTHING IS FILTERED HERE. The LLM badge (`llm_keywords`) travels on every item
and the page lets a reader filter on it; the server never does, because nobody
has measured what the keyword list misses (rule 8). The sponsored badge
(`sponsored`, the publisher's own printed labels) is the same: shown, and
hidden only when a reader asks (#614).

The judge does not import collect/, so the contract is read here directly.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

CONTRACT = Path(__file__).resolve().parents[1] / "contract" / "news_sources.yaml"


class NewsRequestError(ValueError):
    """A request the page should not have sent (a window outside the contract's)."""


def _contract() -> dict[str, Any]:
    raw = yaml.safe_load(CONTRACT.read_text(encoding="utf-8")) or {}
    page = raw.get("page") or {}
    for key in ("default_days", "max_days", "max_items"):
        if not isinstance(page.get(key), int) or page[key] <= 0:
            raise ValueError(f"contract/news_sources.yaml: page.{key} must be a positive integer")
    generic = (raw.get("link_preview") or {}).get("generic_min_stories")
    if not isinstance(generic, int) or generic < 2:
        raise ValueError("contract/news_sources.yaml: link_preview.generic_min_stories must be "
                         "an integer of 2 or more")
    labels = raw.get("sponsored_labels")
    if not isinstance(labels, dict) or set(labels) != {"categories", "authors"} or not all(
            isinstance(v, list) and all(isinstance(w, str) and w.strip() for w in v)
            for v in labels.values()):
        raise ValueError("contract/news_sources.yaml: sponsored_labels must have exactly "
                         "`categories` and `authors`, each a list of labels ([] for none)")
    return raw


def sponsored_labels(contract: dict[str, Any], author: str | None,
                     categories: list[str] | None) -> list[str]:
    """The publisher's own sponsored labels this item carries, or [] (#614).

    A PRINTED LABEL ONLY, MATCHED WHOLE. A category or author is compared as a
    complete value, case-insensitively, against `sponsored_labels`; nothing is
    searched for inside a title or summary, so "insights" in a headline is not
    MIT Technology Review Insights. A badge the page shows and a filter a reader
    may turn on, never applied here (rule 8).

    [] MEANS "NO LABEL PRINTED", NOT "EDITORIAL". A publisher that sponsors
    without labelling it in the feed is not caught, and the page says so (rule 6).
    """
    want = contract["sponsored_labels"]
    cats = {c.strip().casefold() for c in want["categories"]}
    authors = {a.strip().casefold() for a in want["authors"]}
    hits = [c for c in (categories or []) if c.strip().casefold() in cats]
    if author and author.strip().casefold() in authors:
        hits.append(author.strip())
    return hits


_SPONSOR_LIKE = re.compile(r"sponsor|partner content|paid post|presented by|advertorial", re.I)


def unlisted_sponsor_like(contract: dict[str, Any], author: str | None,
                          categories: list[str] | None) -> list[str]:
    """Sponsor-looking categories or author on an item that carries NO badge (#615 review).

    A MEASUREMENT, NOT A MATCH. The badge stays a whole-value match on the listed
    labels; this only reports what the list may be missing - a publisher adding
    `sponsored-ebook` tomorrow - so it is seen rather than silently unbadged.
    Items already badged are skipped: The New Stack's `sponsor-<company>` tags
    always sit beside a listed label and would only be noise (rule 7).
    """
    if sponsored_labels(contract, author, categories):
        return []
    found = [c for c in (categories or []) if _SPONSOR_LIKE.search(c)]
    if author and _SPONSOR_LIKE.search(author):
        found.append(author.strip())
    return found


# A SOURCE'S ONE-PICTURE-FOR-EVERYTHING IS NOT A STORY'S PICTURE. AIWire's
# preview tag is its site banner on all 47 stories, TLDR AI's its logo
# (2026-10-28): shown, a grid of identical banners says nothing about any
# story. A picture used by `generic_min_stories` or more stories of one source
# is withheld here and the page draws a card, saying why.
_GENERIC_SQL = """
SELECT source_key, image_url FROM news_item WHERE image_url IS NOT NULL
GROUP BY source_key, image_url HAVING count(*) >= %s
"""


def _generic_pictures(conn, contract: dict[str, Any]) -> set[tuple[str, str]]:
    """{(source, picture)}: PER SOURCE (#583 review). A picture one source uses on
    every story is generic for that source only; another source's story that
    happens to use it once keeps it."""
    n = contract["link_preview"]["generic_min_stories"]
    return {(k, u) for k, u in conn.execute(_GENERIC_SQL, (n,)).fetchall()}


ITEMS_SQL = """
SELECT id, source_key, title, url, published_at, first_seen_at, summary, author,
       categories, llm_keywords, daily_count, image_url, image_source, slug
FROM news_item
WHERE coalesce(published_at, first_seen_at) >= %s
ORDER BY (published_at IS NULL), coalesce(published_at, first_seen_at) DESC, id
LIMIT %s
"""

# Each source's newest read, whatever it did.
LAST_READ_SQL = """
SELECT DISTINCT ON (source_key) source_key, fetched_at, outcome, http_status, detail,
       items_seen, items_new
FROM news_fetch
ORDER BY source_key, fetched_at DESC
"""

COUNTS_SQL = """
SELECT source_key,
       count(*),
       count(*) FILTER (WHERE coalesce(published_at, first_seen_at) >= %s),
       count(*) FILTER (WHERE coalesce(published_at, first_seen_at) >= %s AND published_at IS NULL)
FROM news_item GROUP BY source_key
"""


def news_view(conn, *, days: int | None = None, now: datetime | None = None) -> dict[str, Any]:
    contract = _contract()
    page = contract["page"]
    days = page["default_days"] if days is None else days
    if not 1 <= days <= page["max_days"]:
        raise NewsRequestError(f"days must be between 1 and {page['max_days']}")
    now = now or datetime.now(UTC)
    since = now - timedelta(days=days)

    rows = conn.execute(ITEMS_SQL, (since, page["max_items"] + 1)).fetchall()
    capped = len(rows) > page["max_items"]
    generic = _generic_pictures(conn, contract)
    items = [
        {
            "id": r[0], "source_key": r[1], "title": r[2], "url": r[3],
            "published_at": r[4].isoformat() if r[4] else None,
            "first_seen_at": r[5].isoformat(),
            "summary": r[6], "author": r[7], "categories": list(r[8] or []),
            "llm_keywords": list(r[9] or []), "daily_count": r[10],
            "sponsored": sponsored_labels(contract, r[7], r[8]),
            # The story's picture; None means the page draws a card - also for
            # a source's generic site image (`image_generic`).
            "image_url": None if (r[1], r[11]) in generic else r[11],
            "image_generic": (r[1], r[11]) in generic,
            # feed | link_preview: where the picture came from (the page says so).
            "image_source": r[12],
            # The story's address on this site, /news/<slug>.
            "slug": r[13],
        }
        for r in rows[: page["max_items"]]
    ]

    last = {r[0]: r for r in conn.execute(LAST_READ_SQL).fetchall()}
    counts = {r[0]: r[1:] for r in conn.execute(COUNTS_SQL, (since, since)).fetchall()}
    sources = []
    for s in contract.get("sources") or []:
        read = last.get(s["key"])
        total, in_window, undated = counts.get(s["key"], (0, 0, 0))
        sources.append({
            "key": s["key"], "label": s["label"], "group": s["group"], "terms": s.get("terms"),
            "one_entry_a_day": bool(s.get("daily")),
            # None: never read on this database - not the same as read and empty.
            "last_read": None if read is None else {
                "at": read[1].isoformat(), "outcome": read[2], "http_status": read[3],
                "detail": read[4], "items_seen": read[5], "items_new": read[6],
            },
            "items_total": total, "items_in_window": in_window, "undated_in_window": undated,
        })
    in_window = sum(s["items_in_window"] for s in sources)
    unlisted = Counter(label for r in rows[: page["max_items"]]
                       for label in unlisted_sponsor_like(contract, r[7], r[8]))
    return {
        "days": days,
        "max_days": page["max_days"],
        "generated_at": now.isoformat(),
        "items": items,
        "sources": sources,
        # Rule 7: what every count on the page is counted over.
        "population": {
            "items_in_window": in_window,
            "items_shown": len(items),
            "capped_at": page["max_items"] if capped else None,
            "items_stored": sum(s["items_total"] for s in sources),
            "sources_listed": len(sources),
            # Labels that look sponsored on unbadged stories among those listed,
            # with how many stories carry each: candidates for sponsored_labels,
            # never a badge. Read by web/src/routes/News.jsx's count line.
            "sponsor_like_unlisted": dict(unlisted.most_common()),
        },
    }


# ── one story's page (/news/<id>) ────────────────────────────────────────────

class NewsNotFound(LookupError):
    """No stored story has this id."""


_PROVIDER_PREFIX = re.compile(r"^[^:]{1,40}:\s+")
_FREE_SUFFIX = re.compile(r"\s*\(free\)\s*$", re.I)


def _clean_name(name: str) -> str:
    """'Anthropic: Claude Sonnet 5.5 (free)' -> 'Claude Sonnet 5.5'."""
    return _FREE_SUFFIX.sub("", _PROVIDER_PREFIX.sub("", name or "")).strip()


def _maker(cid: str) -> str:
    return cid.split("/", 1)[0]


class ModelNames(dict):
    """{lowercase name: canonical id}, with `brands`: {a maker's word: the
    makers that use it}. `mentioned_models` reads `brands` to refuse a name
    that is the tail of ANOTHER maker's product name.

    `refused` IS THE TRACE OF THAT (#780 review, point 2): {(the word before,
    the name): times refused} since these names were built. A refused match
    shows nowhere on a page, so without it a wrong refusal could not be
    noticed later (rule 6). `log_refused` writes it to the log."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.brands: dict[str, set[str]] = {}
        self.refused: Counter = Counter()


_WORD_BEFORE = re.compile(r"([^\W\d_][\w\-]*)(?:['’]s)?\s+$")


def _another_makers(text: str, start: int, cid: str,
                    brands: dict[str, set[str]]) -> str | None:
    """The other maker's word, when the name at `start` is the tail of another
    maker's product name; None when it is not.

    "Gemini Transcribe 1" is Google's; the catalogue's "Transcribe 1" is Fish
    Audio's, and three stories about the first carried the second's counts
    (found 2026-12-16; 3 of the 2,016 stories of the 45 days before). So: a
    name straight after a CAPITALISED word that belongs to some maker, and not
    to this model's, is not this model. "Cohere Transcribe 2" and "Google's
    Lyria 4" stay. A refusal costs a missing link; the wrong link put one
    model's counts under a story about another."""
    m = _WORD_BEFORE.search(text, max(0, start - 60), start)
    if not m or not m.group(1)[0].isupper():
        return None
    makers = brands.get(m.group(1).lower())
    return m.group(1).lower() if makers and _maker(cid) not in makers else None


_A_WORD = re.compile(r"[^\W\d_][\w\-]*")


def brand_capitals(text: str, low: str, brands: dict[str, set[str]]) -> frozenset[int] | None:
    """Where, in `low`, a maker's word stands that `text` wrote with a capital.

    For a caller that keeps only the lower-cased text of many posts (#783):
    `_another_makers` reads the capital, which lower-casing loses, so the
    places are noted while the original is still in hand. None when lower-
    casing changed the text's length, so a place in one is not the same place
    in the other: the guard then cannot run on that text, and the caller
    matches it unguarded, as before (rule 6: unknown, not "no capitals")."""
    if len(low) != len(text):
        return None
    return frozenset(m.start() for m in _A_WORD.finditer(text)
                     if m.group()[0].isupper() and m.group().lower() in brands)


def named_in_lowered(low: str, pattern: re.Pattern, cid: str, brands: dict[str, set[str]] | None,
                     capitals: frozenset[int] | None) -> tuple[bool, list[tuple[str, str]]]:
    """(does lower-cased text name model `cid`, the matches the guard refused).

    `pattern` holds that one model's names. The same test `mentioned_models`
    applies, on text whose capitals are known only as `capitals`
    (`brand_capitals`). A refused match is (the word before, the name)."""
    refused: list[tuple[str, str]] = []
    for m in pattern.finditer(low):
        before = _WORD_BEFORE.search(low, max(0, m.start(1) - 60), m.start(1))
        word = before.group(1) if before else None
        makers = brands.get(word) if brands and word else None
        if (makers and _maker(cid) not in makers and capitals is not None
                and before.start(1) in capitals):
            refused.append((word, " ".join(m.group(1).split())))
            continue
        return True, refused
    return False, refused


_log = logging.getLogger(__name__)


def log_refused(names: dict[str, str], where: str) -> None:
    """One log line naming every (word before, name) pair the guard refused
    while `where` ran, with its count. Nothing is logged when it refused
    nothing, or for a plain dict of names, which has no guard."""
    log_refused_pairs(getattr(names, "refused", None), where)


def log_refused_pairs(refused: Counter | None, where: str) -> None:
    """The same line, for a caller that kept its own count of refused pairs."""
    if refused:
        pairs = ", ".join(f"{word} + {name} x{n}" for (word, name), n in refused.most_common())
        _log.info("name guard, %s: refused %d match(es): %s", where, sum(refused.values()), pairs)


def model_names(conn, *, min_chars: int) -> tuple[dict[str, str], dict[str, str]]:
    """({lowercase name: canonical id}, {canonical id: display name}).

    From OpenRouter's catalogue, the registry and its aliases. A name is kept
    only when it carries a version digit, is at least `min_chars` long, and
    names ONE model - a `:free` listing counts as the model it is free of. A
    name naming two models is dropped, never guessed between (rule 12)."""
    catalog = {cid: _clean_name(name) for cid, name in
               conn.execute("SELECT canonical_id, name FROM model_catalog").fetchall()}
    registry = conn.execute("SELECT canonical_id, display_name FROM model_version").fetchall()

    def base(cid: str) -> str:
        return cid[:-5] if cid.endswith(":free") and cid[:-5] in catalog else cid

    found: dict[str, set[str]] = {}

    def add(name: str | None, cid: str | None) -> None:
        name = " ".join((name or "").split())
        if cid and len(name) >= min_chars and re.search(r"\d", name):
            found.setdefault(name.lower(), set()).add(base(cid))

    for cid, name in catalog.items():
        add(name, cid)
    for cid, display in registry:
        add(_clean_name(display), cid)
    # SNAPSHOT ALIASES ONLY. A 'version' alias is a shorthand - "GPT 6",
    # "opus 4.5" - and "GPT 6" points at GPT-6 Astra though GPT-6 is a family
    # (Astra, Sol, Luna): a story saying "with GPT-6" was linked to Astra
    # (2026-10-28). A shorthand left unmatched costs a missing link; a wrong one
    # puts a model's counts under a story that is not about it.
    for surface, variants, cid in conn.execute(
            "SELECT a.surface, a.variants, v.canonical_id FROM model_alias a "
            "JOIN model_version v ON v.id = a.model_version_id "
            "WHERE a.specificity = 'snapshot'").fetchall():
        for name in [surface, *(variants or [])]:
            if "/" not in (name or ""):  # an API id is not how a story names a model
                add(name, cid)
    names = ModelNames({n: next(iter(ids)) for n, ids in found.items() if len(ids) == 1})
    # Whose word is it? Every word of each maker's label and the first word of
    # each of its model names ("Google", "Gemini", "Nano") -> that maker.
    # EVERY word of the label, not its last: "ByteDance Seed Audio 1.5" was
    # refused as another maker's, because that maker's label is "ByteDance
    # Seed" and only "Seed" was its word (2 of 13 refusals over 19,854
    # community posts, 2026-12-16; #780 review, point 1).
    raw = conn.execute("SELECT canonical_id, name FROM model_catalog").fetchall()
    for cid, full in raw:
        prefix = _PROVIDER_PREFIX.match(full or "")
        words = [catalog[cid].split(" ")[0]] if catalog.get(cid) else []
        if prefix:
            words.extend(prefix.group(0).rstrip(": ").split(" "))
        for w in words:
            if len(w) >= 3 and w.isalpha():
                names.brands.setdefault(w.lower(), set()).add(_maker(cid))
    labels = dict(catalog)
    for cid, display in registry:
        labels.setdefault(cid, _clean_name(display))
    return names, labels


def name_pattern(names: dict[str, str]) -> re.Pattern:
    """One pattern for every name: whole names only, longest first. Built once
    per request. Matching 600 related stories, the most a story page asks, took
    395 ms with it rebuilt per story and 85 ms built once (#583 review, timed
    2026-10-29 on a local copy of the shared DB's size: 717 catalogue models,
    2,070 stories)."""
    alternation = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return re.compile(rf"(?<![\w.\-])({alternation})(?![\w]|[.\-]\w)", re.I)


def mentioned_models(text: str, names: dict[str, str], limit: int,
                     pattern: re.Pattern | None = None, *, trace: bool = True) -> list[str]:
    """Canonical ids the text names, in order of first mention.

    Whole names only, longest first: "Claude Opus 5" is never found inside
    "Claude Opus 5.5", nor "GPT-6" inside "GPT-6.1"."""
    if not text or not names:
        return []
    pattern = pattern or name_pattern(names)
    # A plain dict (a test's, or one model's own names) carries no brands and
    # is matched as before; `model_names` always returns them.
    brands = getattr(names, "brands", None)
    out: list[str] = []
    for m in pattern.finditer(text):
        name = " ".join(m.group(1).split()).lower()
        cid = names.get(name)
        word = _another_makers(text, m.start(1), cid, brands) if cid and brands else None
        if word:
            # `trace=False` for a second pass over text already read (a headline's
            # title, then its title and brief), so a refusal is counted once.
            if trace:
                names.refused[(word, name)] += 1
            continue
        if cid and cid not in out:
            out.append(cid)
            if len(out) >= limit:
                break
    return out


# By its address, or by its id - the first story links used ids, and a link
# somebody kept should still open.
_STORY_SQL = """
SELECT id, source_key, title, url, published_at, first_seen_at, summary, author,
       categories, llm_keywords, daily_count, image_url, image_source, slug, summary_source
FROM news_item WHERE slug = %s OR id = %s
ORDER BY (slug = %s) DESC LIMIT 1
"""

_RECENT_SQL = """
SELECT id, source_key, title, url, published_at, first_seen_at, summary, image_url, slug,
       author, categories
FROM news_item
WHERE id <> %s AND coalesce(published_at, first_seen_at) >= %s
ORDER BY coalesce(published_at, first_seen_at) DESC
LIMIT 600
"""


def _card(r, generic: set[tuple[str, str]], contract: dict[str, Any]) -> dict[str, Any]:
    # THE BADGE TRAVELS WITH THE STORY (#615 review): a sponsored story listed
    # under another one is badged as it is on the News page.
    return {"id": r[0], "source_key": r[1], "title": r[2], "url": r[3],
            "published_at": r[4].isoformat() if r[4] else None,
            "first_seen_at": r[5].isoformat(), "summary": r[6],
            "image_url": None if (r[1], r[7]) in generic else r[7], "slug": r[8],
            "sponsored": sponsored_labels(contract, r[9], r[10])}


def story_view(conn, item_id: str, *, now: datetime | None = None) -> dict[str, Any]:
    """One story: what its source gave, the models it names with their engineer
    counts, and related stories. Nothing here is written by a model."""
    from judge import catalog

    contract = _contract()
    rules = contract.get("story") or {}
    for key in ("min_name_chars", "max_models", "related_days", "related_max"):
        if not isinstance(rules.get(key), int) or rules[key] <= 0:
            raise ValueError(f"contract/news_sources.yaml: story.{key} must be a positive integer")
    row = conn.execute(_STORY_SQL, (item_id, item_id, item_id)).fetchone()
    if row is None:
        raise NewsNotFound(item_id)
    generic = _generic_pictures(conn, contract)
    now = now or datetime.now(UTC)
    sources = {s["key"]: s for s in contract.get("sources") or []}
    source = sources.get(row[1], {})

    names, labels = model_names(conn, min_chars=rules["min_name_chars"])
    pattern = name_pattern(names)
    ids = mentioned_models(f"{row[2]}. {row[6] or ''}", names, rules["max_models"], pattern)
    log_refused(names, f"story {row[0]}")
    # THE SITE'S OWN COUNTS, from the function the model pages use: distinct
    # voices and distinct reports over the public view (judge/catalog.py).
    voices, reports = catalog._engineer_voices(conn)
    in_catalog = {cid for (cid,) in conn.execute(
        "SELECT canonical_id FROM model_catalog WHERE canonical_id = ANY(%s)", (ids,)).fetchall()}
    models = [{"id": cid, "name": labels.get(cid, cid), "voices": voices.get(cid, 0),
               "reports": reports.get(cid, 0), "has_page": cid in in_catalog} for cid in ids]

    since = now - timedelta(days=rules["related_days"])
    wanted = set(ids)
    same_model: list[dict[str, Any]] = []
    same_source: list[dict[str, Any]] = []
    for r in conn.execute(_RECENT_SQL, (row[0], since)).fetchall():
        if wanted and len(same_model) < rules["related_max"]:
            shared = set(mentioned_models(f"{r[2]}. {r[6] or ''}", names, rules["max_models"],
                                          pattern, trace=False))
            if shared & wanted:
                shares = [labels.get(c, c) for c in shared & wanted]
                same_model.append(_card(r, generic, contract) | {"shares": shares})
                continue
        if r[1] == row[1] and len(same_source) < rules["related_max"]:
            same_source.append(_card(r, generic, contract))
    return {
        "story": {
            "id": row[0], "source_key": row[1], "title": row[2], "url": row[3],
            "published_at": row[4].isoformat() if row[4] else None,
            "first_seen_at": row[5].isoformat(), "summary": row[6], "author": row[7],
            "categories": list(row[8] or []), "llm_keywords": list(row[9] or []),
            "sponsored": sponsored_labels(contract, row[7], row[8]),
            "daily_count": row[10],
            "image_url": None if (row[1], row[11]) in generic else row[11],
            "image_generic": (row[1], row[11]) in generic, "image_source": row[12],
            "slug": row[13],
            # feed | feed_content | page_description: which of the source's own
            # texts the brief was cut from (the page says so under "In brief").
            "summary_source": row[14],
        },
        # No `terms`: our notes on the publisher's terms are for the team, this
        # page is public and reads none (#661 review).
        "source": {"key": row[1], "label": source.get("label", row[1]),
                   "group": source.get("group")},
        # Every name came from our registry or OpenRouter's catalogue by exact
        # whole-name match (`mentioned_models`); none is inferred.
        "models": models,
        "related": {"same_model": same_model, "same_source": same_source},
        "sources": {k: {"label": v.get("label", k), "group": v.get("group")}
                    for k, v in sources.items()},
    }
