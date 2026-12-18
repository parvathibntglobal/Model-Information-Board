"""The feed's read path: the reports behind a count, newest first.

THE POPULATION IS THE COUNT'S, OR THE FEED IS NOT EVIDENCE FOR IT. A reader
arrives from a number - "20 voices" on a model card, "3 negative" on Compare,
a bar on Most reported - and the list must be the reports that number counted,
under the same rules:

    model-wide          every non-declined `board_entry` about the model, either
                        id shape, every source: the population of the model
                        card's voices (judge/catalog.py `_engineer_voices`).
    section + slug      the same, narrowed to one job, capability or metric by
                        `spelling_key` on `COALESCE(ruling_target, slug)`, with
                        `metric_withholding` applied - exactly what
                        `board_sections` counts for that page.
    polarity            a REPORT is positive if any of its entries is, and can
                        be positive and negative at once; neutral means
                        neither. The board's split (judge/reports.py), in
                        reports, so "3 negative" opens 3 reports.

Counts are returned beside the items in BOTH units the site uses - entries
(Compare's head-to-head) and reports (everywhere else) - so a reader who came
from either number finds it on the page.

WHAT REACHES THE PAGE (contract/publication.yaml `evidence_feed`): the
paraphrase, the extractor's tags, the date, and the source - an official embed
for a source in `embed_only`, a link otherwise. NEVER a quote, from any source.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from typing import Any

from judge import publication
from judge.store.board_entries import metric_withholding, spelling_key

# AN EMBED TRAVELS AS IDS, NEVER AS A URL (2026-10-23, #558 second review). A
# Reddit permalink carries the subreddit and the post title's words in its slug
# (`/r/ClaudeCode/comments/1wdtrsa/im_done_with_opus_5/`), and an X URL carries
# the author's handle (`x.com/<handle>/status/<id>`). So the stored address is
# reduced to the ids here, the payload carries only those, and the browser
# builds the embed's address from them (web/src/evidence/parts.jsx).
#   Reddit   /comments/<post>/ ... and, for a comment, the id after the slug
#   X        /status/<id>, any handle or `i`
_REDDIT_IDS = re.compile(
    r"^https://(?:www\.)?reddit\.com/(?:r/\w+/)?comments/([a-z0-9]+)"
    r"(?:/[^/?#]+(?:/([a-z0-9]+))?)?/?(?:[?#].*)?$",
    re.I,
)
_X_IDS = re.compile(r"^https://(?:www\.)?(?:x|twitter)\.com/\w+/status/(\d+)(?:[/?#].*)?$", re.I)


def embed_ids(platform: str, url: str | None) -> dict | None:
    """The ids an embed needs, from any form of the post's address; None when
    the address is not one we recognise - never a guess."""
    if not isinstance(url, str):
        return None
    if platform == "reddit":
        m = _REDDIT_IDS.match(url)
        if not m:
            return None
        ids = {"post_id": m.group(1).lower()}
        if m.group(2):
            ids["comment_id"] = m.group(2).lower()
        return ids
    if platform == "x":
        m = _X_IDS.match(url)
        return {"status_id": m.group(1)} if m else None
    return None


def canonical_embed_url(platform: str, ids: dict) -> str:
    """The id-only address `feed_embed.url` stores: no subreddit, no slug, no handle."""
    if platform == "reddit":
        tail = f"_/{ids['comment_id']}/" if ids.get("comment_id") else ""
        return f"https://www.reddit.com/comments/{ids['post_id']}/{tail}"
    return f"https://x.com/i/status/{ids['status_id']}"

#: `document.source` -> the name a reader knows. An unknown source shows its
#: stored value rather than a guess.
PLATFORMS = {
    "devto": "dev.to",
    "hackernews": "Hacker News",
    "github": "GitHub",
    "blog": "Blog",
    "huggingface": "Hugging Face",
    "forum": "Developer forum",
    "bluesky": "Bluesky",
    "arxiv": "arXiv",
    "reddit": "Reddit",
    "x": "X",
}

SECTIONS = ("best_for", "capability", "metric")
POLARITIES = ("positive", "negative", "neutral")
#: `written`: the reports with a current paraphrase, or the rest.
WRITTEN = ("only", "rest")


class UnknownModel(LookupError):
    """No registry row carries this id in either shape."""


def resolve_model(conn, model_id: str) -> dict:
    row = conn.execute(
        "SELECT id, canonical_id, coalesce(display_name, canonical_id, id) "
        "FROM model_version WHERE id = %s OR canonical_id = %s "
        "ORDER BY (canonical_id = %s) DESC LIMIT 1",
        (model_id, model_id, model_id),
    ).fetchone()
    if row is None:
        raise UnknownModel(model_id)
    return {"key": row[0], "canonical": row[1], "label": row[2]}


# STORED FOR EVERY MODEL, SHOWN FOR THE SEATED ONES (2026-10-23). Paraphrases
# are written for every model with reports - 130 on the local copy that day, 26
# of them seated - but the public feed shows only the models the models page
# lists. "Seated" is that page's own rule (judge/tracked.py `all_tracked`), read
# here rather than copied, so seating a model in contract/tracked_models.yaml
# opens its feed with nothing else to change.
#
# ⚠ EITHER ID SHAPE. A tracked entry names a row by `id` OR `canonical_id`:
#   Fable 5.1 is `anthropic/claude-fable-5-1` in the file and
#   `anthropic/claude-fable-5.1` as its canonical id. Comparing one shape found
#   it unseated with 194 paraphrased reports.


class NotSeated(LookupError):
    """The model has a registry row but is not on the models page."""


def _seated_names(conn) -> list[str]:
    from judge.tracked import all_tracked

    return [t.registry for t in all_tracked(conn) if t.registry]


def seated_keys(conn) -> set[str]:
    """Every id, in both shapes, of a model the models page lists."""
    from judge.tracked import row_keys

    return row_keys(conn, _seated_names(conn))


def require_seated(conn, model: dict) -> None:
    if not {model["key"], model["canonical"]} & seated_keys(conn):
        raise NotSeated(model["label"])


def model_entries(conn, model: dict, doc_ids: list[str] | None = None) -> list[dict]:
    """Every non-declined entry about the model, with its document, less the
    sources a public TOTAL leaves out (`publication.hidden_from_counts()`) -
    the same rule the reports page and Compare count with (judge/reports.py),
    so the feed's numbers move with theirs if `totals_include_withheld` ever
    changes. Today it is true and nothing is left out.

    `doc_ids` narrows to those reports (the cross-model stream, `recent`): the
    same rows, read for one page rather than for the whole model."""
    hidden = set(publication.hidden_from_counts())
    narrow = " AND be.document_id = ANY(%s)" if doc_ids is not None else ""
    params = (model["key"], model["canonical"]) + ((list(doc_ids),) if doc_ids is not None else ())
    rows = conn.execute(
        "SELECT be.id, be.section, COALESCE(be.ruling_target, be.slug), be.name, "
        "       be.unit, be.value_verbatim, be.quote, be.polarity, be.document_id, "
        "       d.source, d.url, d.author_id, d.created_at, be.parent_proposed "
        "FROM board_entry be LEFT JOIN document d ON d.id = be.document_id "
        "WHERE (be.model_version_id = %s OR be.model_version_id = %s) "
        "  AND be.ruling IS DISTINCT FROM 'declined'" + narrow +
        # IN A FIXED ORDER (2026-11-30): an item keeps the FIRST tag of two
        # spellings filed under one name (`tool-use`, `tool_use`), so without
        # this the tag's link depended on the order Postgres returned rows in.
        " ORDER BY be.id",
        params,
    ).fetchall()
    return [
        {
            "id": r[0],
            "section": r[1],
            "slug": r[2],
            "name": r[3],
            "unit": r[4],
            "value_verbatim": r[5],
            "quote": r[6],
            "polarity": r[7],
            "document_id": r[8],
            "source": r[9],
            "url": r[10],
            "author_id": r[11],
            "posted_at": r[12],
            "parent_proposed": r[13],
        }
        for r in rows
        if r[9] not in hidden
    ]


def excerpts_digest(entries: list[dict]) -> str:
    """What a paraphrase was written from, as one hash. Order-free: the same
    excerpts in another order are the same report."""
    lines = sorted(
        f"{e['section']}\x1f{e['slug']}\x1f{e['polarity']}\x1f{e['quote']}" for e in entries
    )
    return hashlib.sha256("\x1e".join(lines).encode("utf-8")).hexdigest()


def by_report(entries: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for e in entries:
        out.setdefault(e["document_id"], []).append(e)
    return out


def report_polarity(entries: list[dict]) -> str:
    """positive | negative | both | neutral, counted the board's way."""
    pols = {e["polarity"] for e in entries}
    pos, neg = "positive" in pols, "negative" in pols
    return "both" if pos and neg else "positive" if pos else "negative" if neg else "neutral"


def _narrow(entries: list[dict], section: str | None, slug: str | None) -> list[dict]:
    if not section:
        return entries
    key = spelling_key(slug) if slug else None
    out = []
    for e in entries:
        if e["section"] != section or (key is not None and spelling_key(e["slug"]) != key):
            continue
        # THE SECTION PAGE'S RULE, applied only where a section page is the
        # count the reader came from. The model card counts every entry.
        if metric_withholding(
            {
                "section": e["section"],
                "slug": e["slug"],
                "unit": e["unit"],
                "value_verbatim": e["value_verbatim"],
                "quote": e["quote"],
            }
        ):
            continue
        out.append(e)
    return out


def _in_category(entries: list[dict], category: str) -> tuple[list[dict], str]:
    """Entries filed under one Compare category, with the polarity that
    category counts them with, and its name. The SAME functions the score
    uses (judge/category_scores.py `filer`, `counted_polarity`)."""
    from judge.category_scores import counted_polarity, filer
    from judge.config import category_scores, slug_parents

    cfg = category_scores()
    names = {c["key"]: c["name"] for c in cfg["categories"]}
    if category not in names:
        raise ValueError(f"category must be one of {', '.join(names)}")
    file = filer(cfg, slug_parents())
    out = [
        {**e, "polarity": counted_polarity(e["section"], e["polarity"], cfg)}
        for e in entries
        if file(e["section"], e["slug"], e.get("parent_proposed")) == category
    ]
    return out, names[category]


def _matches(polarity: str | None, report_pol: str) -> bool:
    if not polarity:
        return True
    if polarity == "neutral":
        return report_pol == "neutral"
    return report_pol in (polarity, "both")


def _counts(reports: dict[str, list[dict]]) -> dict[str, Any]:
    entries = [e for es in reports.values() for e in es]
    split = {"positive": 0, "negative": 0, "neutral": 0, "both": 0}
    for es in reports.values():
        pol = report_polarity(es)
        if pol == "both":
            split["both"] += 1
            split["positive"] += 1
            split["negative"] += 1
        else:
            split[pol] += 1
    return {
        "reports": len(reports),
        "voices": len({e["author_id"] for e in entries if e["author_id"]}),
        "entries": len(entries),
        "entries_by_polarity": {
            p: sum(1 for e in entries if e["polarity"] == p) for p in POLARITIES
        },
        "reports_by_polarity": split,
    }


def cite_source(entry: dict, embed: dict | None) -> dict:
    """How an item cites where it came from. Never the quote."""
    source = entry["source"]
    platform = PLATFORMS.get(source, source or "source not recorded")
    if source in publication.evidence_feed_terms()["embed_only"]:
        if embed is None:
            return {"kind": "pending", "platform": platform}
        if embed["outcome"] != "embeddable":
            return {"kind": "unavailable", "platform": platform, "reason": embed["outcome"]}
        # THE IDS ONLY (2026-10-23, #558 second review). Not even the URL: a
        # permalink names the community and carries the title's words, an X
        # URL the handle. The post's title, author and community are the
        # platform's to show, inside its own embed in the reader's browser.
        ids = embed_ids(source, embed["url"])
        if ids is None:
            return {"kind": "unavailable", "platform": platform, "reason": "no_post_address"}
        return {"kind": "embed", "platform": source, **ids}
    url = (
        entry["url"]
        if isinstance(entry["url"], str) and entry["url"].startswith("https://")
        else None
    )
    out = {"kind": "link" if url else "unavailable", "platform": platform}
    if url:
        out["url"] = url
    else:
        out["reason"] = "no_link"
    if source == "arxiv":
        out["acknowledgement"] = publication.arxiv_acknowledgement()
    return out


def _iso(at: datetime | None) -> str | None:
    return at.isoformat() if at else None


def _item(
    doc_id: str, es: list[dict], full_es: list[dict], paraphrases: dict, embeds: dict
) -> dict:
    """One report as the page shows it: our paraphrase, its tags, its date and
    how it cites its source - never the quote. `es` is what the reader narrowed
    to; `full_es` is every entry of the report about this model, which is what
    a paraphrase was written from. Shared by `feed` and `recent`."""
    first = es[0]
    # LISTED EVEN WHEN NOT SHOWN (rule 4). If the terms ever stop the feed
    # drawing on a withheld source, its reports stay in the list - they are
    # in the count - and say why they carry no text, never just vanish.
    hidden = publication.feed_hides(first["source"])
    found = None if hidden else paraphrases.get(doc_id)
    current = found is not None and found[1] == excerpts_digest(full_es)
    # ONE TAG PER NAME AS THE READER SEES IT. Two slugs, or two sections,
    # filed under one heading read as the same word twice on the item
    # (seen on the first live render, 2026-10-21). The first keeps its link.
    # (A per-tag polarity list was sent too, and nothing read it - removed
    # 2026-10-23 under rule 9; the item's own `polarity` is what shows.)
    tags = {}
    for e in es:
        name = e["name"] or e["slug"]
        tags.setdefault(name.strip().lower(),
                        {"section": e["section"], "slug": e["slug"], "name": name})
    return {
        "id": doc_id,
        "posted_at": _iso(first["posted_at"]),
        "polarity": report_polarity(es),
        "tags": list(tags.values()),
        # None when not written yet, or written from different excerpts:
        # the page says "not paraphrased yet" and the source is still there.
        "paraphrase": found[0] if current else None,
        "source": (
            {"kind": "withheld"} if hidden else cite_source(first, embeds.get(doc_id))
        ),
    }


def _sql_text(column: str) -> str:
    # Python's f-string writes a missing value as "None"; so does this.
    return f"coalesce({column}, 'None')"


# One line of `excerpts_digest`, in SQL: section, slug, polarity and quote,
# joined by chr(31). Lines are then sorted by code point (COLLATE "C", which is
# Python's order for strings) and joined by chr(30).
_DIGEST_LINE = (
    "(" + _sql_text("be.section") + " || chr(31) || "
    + _sql_text("COALESCE(be.ruling_target, be.slug)") + " || chr(31) || "
    + _sql_text("be.polarity") + " || chr(31) || " + _sql_text("be.quote") + ")"
)


def recent(conn, *, page: int = 1, per_page: int, prompt_version: str,
           written: str | None = None, polarity: str | None = None) -> dict:
    """THE NEWEST REPORTS ACROSS EVERY SEATED MODEL (feat/models-pages,
    2026-11-30, anooj: /evidence becomes one stream rather than a model grid).

    The same report, by the same rules as one model's feed: seated models only,
    declined entries and the sources a public total leaves out excluded, our
    paraphrase only while its digest is current, the source cited by
    `cite_source` - never a quote. One item is one report ABOUT ONE MODEL: a
    post about two models is two items, each with that model's own tags and
    paraphrase, as each model's feed lists it.

    NEWEST POSTED FIRST, AND A REPORT WITH NO DATE IS NOT IN THE STREAM - it
    has no place in an order by date. It is counted (`undated`) so the page
    says how many and where they are (each model's own feed lists them last),
    never silently missing (rule 6)."""
    if page < 1:
        raise ValueError("page starts at 1")
    if polarity is not None and polarity not in POLARITIES:
        raise ValueError(f"polarity must be one of {', '.join(POLARITIES)}")
    if written is not None and written not in WRITTEN:
        raise ValueError(f"written must be one of {', '.join(WRITTEN)}")
    seated = sorted(seated_keys(conn))
    hidden = list(publication.hidden_from_counts())
    pairs = (
        "FROM board_entry be "
        "JOIN document d ON d.id = be.document_id "
        "JOIN model_version mv ON be.model_version_id IN (mv.id, mv.canonical_id) "
        "WHERE be.model_version_id = ANY(%s::text[]) "
        "  AND be.ruling IS DISTINCT FROM 'declined' "
        "  AND (d.source IS NULL OR NOT (d.source = ANY(%s::text[])))"
    )
    dated, undated, models = conn.execute(
        "SELECT count(DISTINCT (mv.id, be.document_id)) FILTER (WHERE d.created_at IS NOT NULL), "
        "       count(DISTINCT (mv.id, be.document_id)) FILTER (WHERE d.created_at IS NULL), "
        "       count(DISTINCT mv.id) " + pairs,
        (seated, hidden),
    ).fetchone()
    # EVERY DATED ITEM'S SIDE AND STATE, so the stream can be narrowed by side
    # or by whether a report is written up (2026-12-16: the newest
    # reports are the ones not written up yet, so the top of the stream was
    # entries with no words). ONE query: reading each model's entries the way
    # `feed` does took 68.8 s
    # for 51 models and 37,820 entries from a laptop that day. The digest
    # is `excerpts_digest`, in SQL - tests/test_evidence_feed.py holds the
    # two equal - so "written up" means here what it means on a model's feed.
    every = conn.execute(
        "SELECT r.mid, r.doc, r.at, r.pos, r.neg, p.document_id IS NOT NULL FROM ("
        " SELECT mv.id AS mid, be.document_id AS doc, max(d.created_at) AS at,"
        "  bool_or(be.polarity = 'positive') AS pos, bool_or(be.polarity = 'negative') AS neg,"
        "  encode(sha256(convert_to(string_agg(" + _DIGEST_LINE + ", chr(30) "
        "   ORDER BY " + _DIGEST_LINE + " COLLATE \"C\"), 'UTF8')), 'hex') AS digest "
        + pairs + " AND d.created_at IS NOT NULL GROUP BY mv.id, be.document_id) r "
        "LEFT JOIN feed_paraphrase p ON p.model_version_id = r.mid AND p.document_id = r.doc "
        " AND p.prompt_version = %s AND p.excerpts_digest = r.digest",
        (seated, hidden, prompt_version),
    ).fetchall()

    def side(pos, neg) -> str:
        return "both" if pos and neg else "positive" if pos else "negative" if neg else "neutral"

    def state_ok(is_written: bool) -> bool:
        return written is None or is_written == (written == "only")

    # EACH FILTER'S COUNTS ARE TAKEN WITH THE OTHER FILTER ON, so a chip's
    # number is what choosing it would list; neither list is hidden (rule 4).
    in_side = [r for r in every if _matches(polarity, side(r[3], r[4]))]
    in_state = [r for r in every if state_ok(r[5])]
    narrowed = {
        "written": {"only": sum(1 for r in in_side if r[5]),
                    "rest": sum(1 for r in in_side if not r[5])},
        "by_polarity": {p: sum(1 for r in in_state if _matches(p, side(r[3], r[4])))
                        for p in POLARITIES},
    }
    kept = sorted((r for r in in_side if state_ok(r[5])),
                  key=lambda r: (-r[2].timestamp(), r[1], r[0]))
    matching = len(kept)
    rows = [(r[0], r[1], r[2]) for r in kept[(page - 1) * per_page: page * per_page]]

    by_model: dict[str, list[str]] = {}
    for key, doc_id, _ in rows:
        by_model.setdefault(key, []).append(doc_id)
    built: dict[tuple[str, str], dict] = {}
    for key, doc_ids in by_model.items():
        model = resolve_model(conn, key)
        reports = by_report(model_entries(conn, model, doc_ids))
        paraphrases = {
            d: (text, digest, at)
            for d, text, digest, at in conn.execute(
                "SELECT document_id, text, excerpts_digest, generated_at FROM feed_paraphrase "
                "WHERE model_version_id = %s AND prompt_version = %s AND document_id = ANY(%s)",
                (model["key"], prompt_version, doc_ids),
            ).fetchall()
        }
        embeds = {
            d: {"outcome": o, "url": u}
            for d, o, u in conn.execute(
                "SELECT document_id, outcome, url FROM feed_embed WHERE document_id = ANY(%s)",
                (doc_ids,),
            ).fetchall()
        }
        for d in doc_ids:
            es = reports.get(d)
            if es:
                built[(key, d)] = {**_item(d, es, es, paraphrases, embeds), "model": model}
    return {
        "items": [built[(k, d)] for k, d, _ in rows if (k, d) in built],
        # RULE 7: what the stream is drawn from, beside it.
        "dated": dated,
        "undated": undated,
        "models": models,
        # How many dated items the filters leave (all of them with no filter),
        # and each filter's counts.
        "filter": {"written": written, "polarity": polarity},
        "matching": matching,
        **narrowed,
        "page": {"page": page, "per_page": per_page, "pages": max(1, -(-matching // per_page))},
    }


def feed(
    conn,
    model_id: str,
    *,
    section: str | None = None,
    slug: str | None = None,
    category: str | None = None,
    polarity: str | None = None,
    written: str | None = None,
    page: int = 1,
    per_page: int,
    prompt_version: str,
) -> dict:
    """One page of the feed. Raises `UnknownModel` and `ValueError` on a bad filter.

    `category` is one of Compare's category scores (contract/category_scores.yaml):
    the reports filed under it by `category_scores.filer`, polarity counted
    as that score counts it - a metric entry is neutral there - so "Coding:
    3 negative" on Compare opens exactly those 3 reports.
    """
    if category is not None and (section or slug):
        raise ValueError("a category is its own filter; give it without a section or slug")
    if section is not None and section not in SECTIONS:
        raise ValueError(f"section must be one of {', '.join(SECTIONS)}")
    if slug and not section:
        raise ValueError("a slug needs its section")
    if polarity is not None and polarity not in POLARITIES:
        raise ValueError(f"polarity must be one of {', '.join(POLARITIES)}")
    if written is not None and written not in WRITTEN:
        raise ValueError(f"written must be one of {', '.join(WRITTEN)}")
    if page < 1:
        raise ValueError("page starts at 1")

    model = resolve_model(conn, model_id)
    require_seated(conn, model)
    category_name = None
    if category is not None:
        narrowed, category_name = _in_category(model_entries(conn, model), category)
    else:
        narrowed = _narrow(model_entries(conn, model), section, slug)
    reports = by_report(narrowed)
    counts = _counts(reports)

    # A PARAPHRASE IS CURRENT ONLY FOR THE EXCERPTS IT WAS WRITTEN FROM. It
    # describes the whole report (every entry of the document about this
    # model), not the narrowed slice, so its digest is over the full set.
    full = by_report(model_entries(conn, model)) if (section or category) else reports
    written_ids = _written(conn, model, prompt_version,
                           {d: full.get(d, es) for d, es in reports.items()})

    by_polarity = {d: es for d, es in reports.items() if _matches(polarity, report_polarity(es))}
    # WRITTEN UP FIRST (2026-12-01, anooj: "most of them not paraphrased and
    # it is scattered"): `written="only"` lists the reports with a current
    # paraphrase, `"rest"` the others. Neither hides anything: both counts
    # come back below, so the page says how many are in the other list (rule 4).
    matching = {d: es for d, es in by_polarity.items()
                if written is None or (d in written_ids) == (written == "only")}
    # NEWEST POSTED FIRST. A report with no recorded date sorts last and says
    # so on the page rather than taking a date it does not have (rule 6).
    ordered = sorted(
        matching.items(),
        key=lambda kv: (
            kv[1][0]["posted_at"] is None,
            -(kv[1][0]["posted_at"].timestamp() if kv[1][0]["posted_at"] else 0),
            kv[0],
        ),
    )
    start = (page - 1) * per_page
    shown = ordered[start : start + per_page]
    doc_ids = [d for d, _ in shown]

    paraphrases = {}
    embeds = {}
    if doc_ids:
        paraphrases = {
            d: (text, digest, at)
            for d, text, digest, at in conn.execute(
                "SELECT document_id, text, excerpts_digest, generated_at FROM feed_paraphrase "
                "WHERE model_version_id = %s AND prompt_version = %s AND document_id = ANY(%s)",
                (model["key"], prompt_version, doc_ids),
            ).fetchall()
        }
        embeds = {
            d: {"outcome": o, "url": u}
            for d, o, u in conn.execute(
                "SELECT document_id, outcome, url FROM feed_embed WHERE document_id = ANY(%s)",
                (doc_ids,),
            ).fetchall()
        }

    items = [_item(doc_id, es, full.get(doc_id, es), paraphrases, embeds) for doc_id, es in shown]

    name = (category_name if category else
            next((e["name"] for e in narrowed if e["name"]), slug) if section else None)
    return {
        "model": model,
        "filter": {"section": section, "slug": slug, "category": category, "name": name,
                   "polarity": polarity, "written": written},
        "counts": counts,
        # RULE 4: how many of these reports have no current paraphrase, so a
        # thin page reads as "not written yet", never as "not reported".
        "paraphrased": len(written_ids),
        # The two lists the polarity filter leaves, each counted, so a page
        # showing one says how many wait in the other.
        "written": {"only": sum(1 for d in by_polarity if d in written_ids),
                    "rest": sum(1 for d in by_polarity if d not in written_ids)},
        "matching": len(matching),
        "page": {
            "page": page,
            "per_page": per_page,
            "pages": max(1, -(-len(matching) // per_page)),
        },
        "items": items,
    }


def _written(conn, model: dict, prompt_version: str, reports: dict[str, list[dict]]) -> set[str]:
    """The reports in `reports` whose stored paraphrase is current: written
    for this prompt version from exactly the excerpts the report has now."""
    if not reports:
        return set()
    current = {d: excerpts_digest(es) for d, es in reports.items()}
    stored = conn.execute(
        "SELECT document_id, excerpts_digest FROM feed_paraphrase "
        "WHERE model_version_id = %s AND prompt_version = %s AND document_id = ANY(%s)",
        (model["key"], prompt_version, list(reports)),
    ).fetchall()
    return {d for d, digest in stored if current.get(d) == digest}


def _split(reports: dict[str, list[dict]]) -> dict[str, int]:
    """Reports by polarity, the board's way: `both` counts in positive AND
    negative, and is also given on its own so a reader can see the overlap."""
    out = {"positive": 0, "negative": 0, "neutral": 0, "both": 0}
    for es in reports.values():
        pol = report_polarity(es)
        if pol == "both":
            out["both"] += 1
            out["positive"] += 1
            out["negative"] += 1
        else:
            out[pol] += 1
    return out


def overview(conn, model_id: str, *, prompt_version: str, weeks: int, topics: int) -> dict:
    """ONE MODEL'S FEED AT A GLANCE (2026-12-01, anooj: a reader looking for
    coding reports "will face difficulty to see the specific reports"; the feed
    should be specific and trusted at a glance). Every figure is a count over
    the SAME population the feed lists (`model_entries`), so each one opens
    exactly the reports it counts:

        categories   Compare's eight (contract/category_scores.yaml), filed and
                     polarity-counted by the score's own functions, each with
                     its reports, split, paraphrased count and its `topics`
                     most-reported jobs and capabilities (section + slug, the
                     feed's own narrowing). Reports filed under no category are
                     counted as `unfiled`, never dropped (rule 4).
        platforms    reports per source, with how many the feed shows as text
                     and how many it lists without text (`feed_hides`).
        weeks        reports per ISO week for the last `weeks` weeks, by the
                     date posted; `earlier` reports (before those weeks) and
                     `undated` ones are counted, not placed.
        paraphrased  reports with a current paraphrase.

    A report about several jobs counts once in each it touches, so category
    and topic counts may sum past the total; the page says so.
    """
    from collections import Counter
    from datetime import timedelta

    from judge.category_scores import counted_polarity, filer
    from judge.config import category_scores, slug_parents

    model = resolve_model(conn, model_id)
    require_seated(conn, model)
    entries = model_entries(conn, model)
    reports = by_report(entries)
    written = _written(conn, model, prompt_version, reports)

    cfg = category_scores()
    file = filer(cfg, slug_parents())
    filed: dict[str, list[dict]] = {c["key"]: [] for c in cfg["categories"]}
    unfiled_docs: set[str] = set()
    for e in entries:
        key = file(e["section"], e["slug"], e.get("parent_proposed"))
        if key in filed:
            filed[key].append({**e, "polarity": counted_polarity(e["section"], e["polarity"], cfg)})
        else:
            unfiled_docs.add(e["document_id"])
    filed_docs = {e["document_id"] for es in filed.values() for e in es}

    categories = []
    for c in cfg["categories"]:
        cat_reports = by_report(filed[c["key"]])
        by_topic: dict[tuple[str, str], list[dict]] = {}
        for e in filed[c["key"]]:
            by_topic.setdefault((e["section"], e["slug"]), []).append(e)
        tops = sorted(
            ((sec, slug, es) for (sec, slug), es in by_topic.items()),
            key=lambda t: (-len({e["document_id"] for e in t[2]}), t[1]),
        )[:topics]
        categories.append({
            "key": c["key"],
            "name": c["name"],
            "reports": len(cat_reports),
            "split": _split(cat_reports),
            "paraphrased": sum(1 for d in cat_reports if d in written),
            "topics": [
                {"section": sec, "slug": slug,
                 "name": next((e["name"] for e in es if e["name"]), slug),
                 "reports": len(by_report(es)), "split": _split(by_report(es))}
                for sec, slug, es in tops
            ],
        })

    platforms: Counter = Counter()
    hidden: Counter = Counter()
    for es in reports.values():
        src = es[0]["source"]
        platforms[src] += 1
        if publication.feed_hides(src):
            hidden[src] += 1

    dated = [es[0]["posted_at"] for es in reports.values() if es[0]["posted_at"]]
    newest = max(dated) if dated else None
    week_counts: list[dict] = []
    earlier = 0

    def monday(at: datetime) -> datetime:
        return (at - timedelta(days=at.weekday())).replace(hour=0, minute=0, second=0,
                                                           microsecond=0)

    if newest:
        start = monday(newest)
        starts = [start - timedelta(weeks=i) for i in range(weeks - 1, -1, -1)]
        per = Counter(monday(at) for at in dated)
        week_counts = [{"week": s.date().isoformat(), "reports": per.get(s, 0)} for s in starts]
        # BEFORE THE WEEKS SHOWN (#704 review, point 2): counted, so the bars,
        # these and `undated` add up to every report (rules 4 and 6).
        earlier = sum(1 for at in dated if at < starts[0])

    return {
        "model": model,
        "reports": len(reports),
        "voices": len({e["author_id"] for e in entries if e["author_id"]}),
        "split": _split(reports),
        "paraphrased": len(written),
        "categories": categories,
        # Reports with no entry filed under any of the eight; never dropped.
        "unfiled": len(unfiled_docs - filed_docs),
        "platforms": [
            {"source": s, "name": PLATFORMS.get(s, s or "source not recorded"),
             "reports": n, "listed_without_text": hidden.get(s, 0)}
            for s, n in platforms.most_common()
        ],
        "weeks": week_counts,
        "earlier": earlier,
        "first_posted": _iso(min(dated)) if dated else None,
        "last_posted": _iso(newest),
        "undated": len(reports) - len(dated),
    }
